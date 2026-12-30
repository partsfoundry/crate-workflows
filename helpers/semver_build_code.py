#!/usr/bin/env python3
"""Route a pull request that changes build code to a person.

    python3 helpers/semver_build_code.py <base>
    python3 helpers/semver_build_code.py --selftest

Exit 0 with no output when the diff from <base> to HEAD changes no build code; exit 1 with one
or more `semver_build_code: <reason>` lines on stdout when it does; exit 2 with
`semver_build_code: <error>` on stderr when git or a manifest cannot be read.

The repository is read at both revisions (`<base>` and HEAD) with `git ls-tree -r -z` and
`git show`, from the top level that `git rev-parse --show-toplevel` names, and every tracked file
named `Cargo.toml` is parsed with `tomllib`. Every resolved path passes through
`posixpath.normpath`; a result of `.` is the repository root, and a directory rule for the root
matches every path. A `[project]` table is read as `[package]` is.

Per revision, two sets are built, script files and build directories:
- Build script: `build` of the package table when it is a string (resolved from the package
  directory), none when it is `false`, else `<package dir>/build.rs` when that file is in the tree.
  The path is a script file. When its directory is not the package directory, that directory is a
  build directory.
- Procedural macro package: its library table has `proc-macro = true`, `proc_macro = true`, or a
  `crate-type` or `crate_type` list holding `proc-macro`. The whole package directory is a build
  directory; when `path` of that table is a string that resolves outside the package directory,
  that file's directory is too.
- Path packages: every `path` entry of every `[build-dependencies]` and `[build_dependencies]`
  table, `[target.<...>]` ones included, and every dependency table of a procedural macro package,
  names a package whose directory is a build directory. From each package so added, the `path`
  entries of all its dependency tables are followed transitively. A `workspace = true` entry
  resolves against `[workspace.dependencies]` of the manifest named by a string `workspace` in the
  package table (resolved from the package directory), or else of the nearest manifest at or above
  the package that has a `[workspace]` table, with its path relative to that manifest's directory.
  A path outside the repository is skipped.
- Patches: the directory of every `path` entry in a `[patch.<...>]` or `[replace]` table of any
  tracked manifest is a build directory.

The diff (`git diff -z --name-only --no-renames <base> HEAD`) changes build code when any of
these holds; a reason is printed for each:
1. A changed path is a script file of either revision, or is under a build directory of either
   revision.
2. A changed path matches `(^|/)\\.cargo(/(?!mutants\\.toml$)|$)`: Cargo reads its configuration from
   that directory, including files that a configuration file includes. `mutants.toml` there is the
   settings file of cargo-mutants and is excepted.
3. A build script of either revision contains `mod `, `#[path` or `include!`, and a changed `.rs`
   file is under that script's package directory.
4. The script files or the build directories differ between the two revisions (a manifest added,
   moved or removed one). This reason prints only when 1 to 3 gave none.
5. Either revision tracks a symbolic link (mode `120000`): a link can make any changed file build
   code.

Name: provisional, from the trusted-author lane (2026-12-30).
"""

import os
import posixpath
import re
import subprocess
import sys
import tempfile
import tomllib

DEP_KEYS = ('dependencies', 'dev-dependencies', 'dev_dependencies',
            'build-dependencies', 'build_dependencies')
BUILD_DEP_KEYS = ('build-dependencies', 'build_dependencies')
CARGO_CONFIG = re.compile(r'(^|/)\.cargo(/(?!mutants\.toml$)|$)')
SCRIPT_MARKERS = (b'mod ', b'#[path', b'include!')


class ReadError(Exception):
    """Git or a manifest could not be read."""


def git(top, *args):
    """The standard output of a git call, with no GIT_ variable or user config."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    command = ['git'] + (['-C', top] if top else []) + list(args)
    run = subprocess.run(command, capture_output=True, env=env)
    if run.returncode:
        message = run.stderr.decode('utf-8', 'replace').strip()
        raise ReadError(message or f'git {args[0]} failed')
    return run.stdout


def decode(data):
    return data.decode('utf-8', 'surrogateescape')


def norm(path):
    return posixpath.normpath(path)


def join_norm(base, value):
    return norm(posixpath.join(base, value))


def dir_of(path):
    return norm(posixpath.dirname(path))


def inside(path):
    return not (path.startswith('/') or path == '..' or path.startswith('../'))


def under(path, directory):
    return directory == '.' or path == directory or path.startswith(directory + '/')


def package_table(manifest):
    """The `[package]` table, with `[project]` read as `[package]` is."""
    table = {}
    project = manifest.get('project')
    if isinstance(project, dict):
        table.update(project)
    package = manifest.get('package')
    if isinstance(package, dict):
        table.update(package)
    return table


def dep_tables(manifest, build_only=False):
    """Every dependency table of a manifest, target-specific ones included."""
    keys = BUILD_DEP_KEYS if build_only else DEP_KEYS
    tables = []
    for key in keys:
        table = manifest.get(key)
        if isinstance(table, dict):
            tables.append((key, table))
    target = manifest.get('target')
    if isinstance(target, dict):
        for cfg, body in target.items():
            if not isinstance(body, dict):
                continue
            for key in keys:
                table = body.get(key)
                if isinstance(table, dict):
                    tables.append((f'target.{cfg}.{key}', table))
    return tables


def nearest_workspace(manifest_path, manifests):
    """The workspace manifest of the package: `package.workspace`, else the nearest above."""
    directory = dir_of(manifest_path)
    manifest = manifests.get(manifest_path)
    package = package_table(manifest) if isinstance(manifest, dict) else {}
    explicit = package.get('workspace')
    if isinstance(explicit, str):
        candidate = join_norm(join_norm(directory, explicit), 'Cargo.toml')
        data = manifests.get(candidate)
        if isinstance(data, dict):
            return candidate, data
        return None
    while True:
        candidate = join_norm(directory, 'Cargo.toml')
        data = manifests.get(candidate)
        if isinstance(data, dict) and isinstance(data.get('workspace'), dict):
            return candidate, data
        if directory == '.':
            return None
        parent = posixpath.dirname(directory)
        directory = norm(parent) if parent else '.'


def resolve_dep(manifest_path, manifests, name, spec):
    """The path entry of a dependency, or None; `workspace = true` reads the workspace table."""
    if not isinstance(spec, dict):
        return None
    if spec.get('workspace') is True:
        found = nearest_workspace(manifest_path, manifests)
        if not found:
            return None
        workspace_path, workspace = found
        deps = workspace.get('workspace', {}).get('dependencies')
        if not isinstance(deps, dict):
            return None
        entry = deps.get(name)
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str):
            return None
        return join_norm(dir_of(workspace_path), entry['path'])
    value = spec.get('path')
    if isinstance(value, str):
        return join_norm(dir_of(manifest_path), value)
    return None


def add_build_dir(build_dirs, directory, kind):
    directory = norm(directory)
    if directory not in build_dirs or kind == 'procedural macro':
        build_dirs[directory] = kind


def ls_tree(top, rev):
    out = git(top, 'ls-tree', '-r', '-z', rev)
    tree = {}
    for entry in out.split(b'\0'):
        if not entry:
            continue
        meta, _, raw_path = entry.partition(b'\t')
        if not raw_path:
            raise ReadError(f'cannot read the tree entry of {rev}')
        mode = meta.split(b' ', 1)[0].decode('ascii')
        tree[decode(raw_path)] = mode
    return tree


def read_manifest(top, rev, path):
    data = git(top, 'show', f'{rev}:{path}')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ReadError(f'cannot read {path} at {rev}: {error}') from error
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ReadError(f'cannot parse {path} at {rev}: {error}') from error


def build_revision(top, rev):
    tree = ls_tree(top, rev)
    manifests = {}
    for path in tree:
        if posixpath.basename(path) == 'Cargo.toml':
            manifests[path] = read_manifest(top, rev, path)
    script_files = {}
    build_dirs = {}
    proc_macro_packages = set()

    for path, manifest in manifests.items():
        pkg_dir = dir_of(path)
        package = package_table(manifest)
        build = package.get('build')
        if isinstance(build, str):
            script = join_norm(pkg_dir, build)
            script_files[script] = pkg_dir
            script_dir = dir_of(script)
            if script_dir != pkg_dir:
                add_build_dir(build_dirs, script_dir, 'build code')
        elif build is False:
            pass
        else:
            script = join_norm(pkg_dir, 'build.rs')
            if script in tree:
                script_files[script] = pkg_dir
                script_dir = dir_of(script)
                if script_dir != pkg_dir:
                    add_build_dir(build_dirs, script_dir, 'build code')
        library = manifest.get('lib')
        procedural = False
        if isinstance(library, dict):
            if library.get('proc-macro') is True or library.get('proc_macro') is True:
                procedural = True
            for key in ('crate-type', 'crate_type'):
                value = library.get(key)
                if isinstance(value, list) and 'proc-macro' in value:
                    procedural = True
        if procedural:
            proc_macro_packages.add(path)
            add_build_dir(build_dirs, pkg_dir, 'procedural macro')
            lib_path = library.get('path')
            if isinstance(lib_path, str):
                lib_dir = dir_of(join_norm(pkg_dir, lib_path))
                if not under(lib_dir, pkg_dir):
                    add_build_dir(build_dirs, lib_dir, 'procedural macro')

    for path, manifest in manifests.items():
        manifest_dir = dir_of(path)
        patch = manifest.get('patch')
        if isinstance(patch, dict):
            for section in patch.values():
                if not isinstance(section, dict):
                    continue
                for spec in section.values():
                    if isinstance(spec, dict) and isinstance(spec.get('path'), str):
                        add_build_dir(build_dirs, join_norm(manifest_dir, spec['path']),
                                      'build code')
        replace = manifest.get('replace')
        if isinstance(replace, dict):
            for spec in replace.values():
                if isinstance(spec, dict) and isinstance(spec.get('path'), str):
                    add_build_dir(build_dirs, join_norm(manifest_dir, spec['path']), 'build code')

    queue = []
    for path, manifest in manifests.items():
        build_only = path not in proc_macro_packages
        for _, table in dep_tables(manifest, build_only=build_only):
            for name, spec in table.items():
                resolved = resolve_dep(path, manifests, name, spec)
                if resolved is not None:
                    queue.append(resolved)
    visited = set()
    while queue:
        directory = queue.pop()
        if not inside(directory):
            continue
        directory = norm(directory)
        add_build_dir(build_dirs, directory, 'build code')
        if directory in visited:
            continue
        visited.add(directory)
        manifest_path = join_norm(directory, 'Cargo.toml')
        manifest = manifests.get(manifest_path)
        if not isinstance(manifest, dict):
            continue
        for _, table in dep_tables(manifest):
            for name, spec in table.items():
                resolved = resolve_dep(manifest_path, manifests, name, spec)
                if resolved is not None:
                    queue.append(resolved)

    symlinks = sorted(path for path, mode in tree.items() if mode == '120000')
    return {
        'tree': tree,
        'manifests': manifests,
        'script_files': script_files,
        'build_dirs': build_dirs,
        'symlinks': symlinks,
    }


def find_reasons(top, base):
    base_info = build_revision(top, base)
    head_info = build_revision(top, 'HEAD')
    raw = git(top, 'diff', '-z', '--name-only', '--no-renames', base, 'HEAD')
    changed = [decode(path) for path in raw.split(b'\0') if path]
    if not changed:
        return []
    reasons = []
    seen = set()

    def add(reason):
        if reason not in seen:
            seen.add(reason)
            reasons.append(reason)

    for raw_path in changed:
        path = norm(raw_path)
        if path in base_info['script_files'] or path in head_info['script_files']:
            add(f'{raw_path} is a build script')
        matched = []
        for info in (base_info, head_info):
            for directory, kind in info['build_dirs'].items():
                if under(path, directory):
                    matched.append((directory, kind))
        if matched:
            procedural = [item for item in matched if item[1] == 'procedural macro']
            if procedural:
                directory = max((item[0] for item in procedural), key=len)
                add(f'{raw_path} is under the procedural macro package {directory}')
            else:
                directory = max((item[0] for item in matched), key=len)
                add(f'{raw_path} is under the build directory {directory}')
        if CARGO_CONFIG.search(raw_path):
            add(f'{raw_path} is a Cargo configuration file')

    changed_rs = [path for path in changed if path.endswith('.rs')]
    if changed_rs:
        for rev, info in ((base, base_info), ('HEAD', head_info)):
            for script_path, pkg_dir in info['script_files'].items():
                if script_path not in info['tree']:
                    continue
                content = git(top, 'show', f'{rev}:{script_path}')
                if not any(marker in content for marker in SCRIPT_MARKERS):
                    continue
                for raw_path in changed_rs:
                    if under(norm(raw_path), pkg_dir):
                        add(f'{raw_path} is a Rust source under {pkg_dir}, whose build script '
                            f'{script_path} contains mod, #[path or include!')

    if not reasons:
        if (set(base_info['script_files']) != set(head_info['script_files'])
                or set(base_info['build_dirs']) != set(head_info['build_dirs'])):
            add('the script files or the build directories differ between the base and HEAD')
    links = sorted(set(base_info['symlinks']) | set(head_info['symlinks']))
    if links:
        add(f'the repository tracks a symbolic link ({links[0]})')
    return reasons


def selftest():
    ok = True
    root_ctx = tempfile.TemporaryDirectory()
    root = root_ctx.name

    def fail(label, detail=''):
        nonlocal ok
        ok = False
        print(f'FAIL {label}' + (f': {detail}' if detail else ''))

    def git_in(repo, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        run = subprocess.run(['git', '-C', repo, *args], capture_output=True, env=env)
        if run.returncode:
            raise RuntimeError(run.stderr.decode('utf-8', 'replace').strip())
        return run.stdout

    def write_tree(repo, files):
        for path, content in files.items():
            full = os.path.join(repo, path)
            os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
            with open(full, 'w', encoding='utf-8') as handle:
                handle.write(content)

    def make_repo(files, symlinks=None):
        repo = tempfile.mkdtemp(dir=root)
        git_in(repo, 'init', '-q')
        git_in(repo, 'config', 'user.name', 'selftest')
        git_in(repo, 'config', 'user.email', 'selftest@example.invalid')
        git_in(repo, 'config', 'commit.gpgsign', 'false')
        git_in(repo, 'config', 'tag.gpgsign', 'false')
        write_tree(repo, files)
        for link, target in (symlinks or {}).items():
            os.symlink(target, os.path.join(repo, link))
        git_in(repo, 'add', '-A')
        git_in(repo, 'commit', '-q', '-m', 'base')
        return repo, git_in(repo, 'rev-parse', 'HEAD').decode().strip()

    def change(repo, files=None, deletes=(), symlinks=None):
        for path in deletes:
            os.unlink(os.path.join(repo, path))
        write_tree(repo, files or {})
        for link, target in (symlinks or {}).items():
            full = os.path.join(repo, link)
            if os.path.lexists(full):
                os.unlink(full)
            os.symlink(target, full)
        git_in(repo, 'add', '-A')
        git_in(repo, 'commit', '-q', '-m', 'change')

    def run_helper(repo, base):
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        return subprocess.run([sys.executable, os.path.abspath(__file__), base], cwd=repo,
                              capture_output=True, text=True, env=env)

    def quiet(label, repo, base):
        run = run_helper(repo, base)
        if run.returncode != 0 or run.stdout.strip() or run.stderr.strip():
            fail(label, f'exit {run.returncode}, stdout {run.stdout!r}, stderr {run.stderr!r}')

    def reason(label, repo, base, needle=None):
        run = run_helper(repo, base)
        lines = [line for line in run.stdout.splitlines() if line]
        if run.returncode != 1 or not lines or any(
                not line.startswith('semver_build_code: ') for line in lines):
            fail(label, f'exit {run.returncode}, stdout {run.stdout!r}, stderr {run.stderr!r}')
            return
        if needle and needle not in run.stdout:
            fail(label, f'the reason does not name {needle}: {run.stdout!r}')

    def error(label, repo, base):
        run = run_helper(repo, base)
        if run.returncode != 2 or 'semver_build_code: ' not in run.stderr:
            fail(label, f'exit {run.returncode}, stdout {run.stdout!r}, stderr {run.stderr!r}')

    package = '[package]\nname = "fixture"\nversion = "0.1.0"\nedition = "2021"\npublish = false\n'
    library = 'pub fn kept() {}\n'
    proc_package = ('[package]\nname = "mac"\nversion = "0.1.0"\nedition = "2021"\n\n'
                    '[lib]\nproc-macro = true\n')

    repo, base = make_repo({'Cargo.toml': package, 'build.rs': 'fn main() {}\n',
                            'src/lib.rs': library})
    change(repo, {'src/lib.rs': library + 'pub fn added() {}\n'})
    quiet('a source-only change beside a self-contained build.rs', repo, base)

    repo, base = make_repo({'mac/Cargo.toml': proc_package, 'mac/src/lib.rs': library,
                            'app/Cargo.toml': package.replace('fixture', 'app'),
                            'app/src/lib.rs': library})
    change(repo, {'app/src/lib.rs': library + 'pub fn added() {}\n'})
    quiet('a change to another package while a procedural macro package is unchanged', repo, base)

    repo, base = make_repo({'Cargo.toml': package + 'build = false\n',
                            'build.rs': 'fn main() {}\n', 'src/lib.rs': library})
    change(repo, {'build.rs': 'fn main() { println!("cargo:rerun-if-changed=src/lib.rs"); }\n'})
    quiet('a change to build.rs in a package with build = false', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'build.rs': 'fn main() {}\n',
                            'src/lib.rs': library})
    change(repo, {'build.rs': 'fn main() { println!("x"); }\n'})
    reason('a changed build script', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library})
    change(repo, {'build.rs': 'fn main() {}\n'})
    reason('an added build.rs', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'build.rs': 'fn main() {}\n',
                            'src/lib.rs': library})
    change(repo, deletes=('build.rs',))
    reason('a deleted build.rs', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'custom.rs': 'fn main() {}\n',
                            'src/lib.rs': library})
    change(repo, {'Cargo.toml': package + 'build = "./custom.rs"\n'})
    reason('a manifest adding build = "./custom.rs" for an existing file', repo, base)

    repo, base = make_repo({'mac/Cargo.toml': proc_package, 'mac/src/lib.rs': library})
    change(repo, {'mac/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a change under a procedural macro package', repo, base, 'procedural macro')

    proc_underscore = ('[package]\nname = "mac"\nversion = "0.1.0"\nedition = "2021"\n\n'
                       '[lib]\nproc_macro = true\n')
    repo, base = make_repo({'mac/Cargo.toml': proc_underscore, 'mac/src/lib.rs': library})
    change(repo, {'mac/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('the proc_macro = true spelling', repo, base, 'procedural macro')

    proc_crate_type = ('[package]\nname = "mac"\nversion = "0.1.0"\nedition = "2021"\n\n'
                       '[lib]\ncrate-type = ["proc-macro"]\n')
    repo, base = make_repo({'mac/Cargo.toml': proc_crate_type, 'mac/src/lib.rs': library})
    change(repo, {'mac/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('the crate-type = ["proc-macro"] spelling', repo, base, 'procedural macro')

    repo, base = make_repo({'mac/Cargo.toml': '[package]\nname = "mac"\nversion = "0.1.0"\n'
                            'edition = "2021"\n', 'mac/src/lib.rs': library})
    change(repo, {'mac/Cargo.toml': '[package]\nname = "mac"\nversion = "0.1.0"\n'
                  'edition = "2021"\n\n[lib]\nproc-macro = true\n'})
    reason('a manifest adding proc-macro = true with no source change', repo, base,
           'procedural macro')

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library,
                            '.cargo/config.toml': '[net]\noffline = true\n'})
    change(repo, {'.cargo/config.toml': '[net]\noffline = false\n'})
    reason('a changed .cargo/config.toml', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library,
                            '.cargo/extra.toml': 'x = 1\n'})
    change(repo, {'.cargo/extra.toml': 'x = 2\n'})
    reason('a changed .cargo/extra.toml', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library,
                            '.cargo/mutants.toml': 'exclude_globs = []\n'})
    change(repo, {'.cargo/mutants.toml': 'exclude_globs = ["src/lib.rs"]\n'})
    quiet('a changed .cargo/mutants.toml', repo, base)

    repo, base = make_repo({
        'Cargo.toml': package + '\n[build-dependencies]\nhelper = { path = "helper" }\n',
        'src/lib.rs': library,
        'helper/Cargo.toml': '[package]\nname = "helper"\nversion = "0.1.0"\n'
                             'edition = "2021"\n',
        'helper/src/lib.rs': library})
    change(repo, {'helper/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a source change in a path [build-dependencies] package', repo, base)

    repo, base = make_repo({
        'Cargo.toml': '[workspace]\nmembers = ["app"]\n\n'
                      '[workspace.dependencies]\nhelper = { path = "helper" }\n',
        'app/Cargo.toml': package.replace('fixture', 'app')
                          + '\n[build-dependencies]\nhelper = { workspace = true }\n',
        'app/src/lib.rs': library,
        'helper/Cargo.toml': '[package]\nname = "helper"\nversion = "0.1.0"\n'
                             'edition = "2021"\n',
        'helper/src/lib.rs': library})
    change(repo, {'helper/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a source change in a path package reached through workspace = true', repo, base)

    repo, base = make_repo({
        'app/Cargo.toml': package.replace('fixture', 'app')
                          + 'workspace = "../ws"\n'
                          + '\n[build-dependencies]\nhelper = { workspace = true }\n',
        'app/src/lib.rs': library,
        'ws/Cargo.toml': '[workspace]\nmembers = []\n\n'
                         '[workspace.dependencies]\nhelper = { path = "../helper" }\n',
        'helper/Cargo.toml': '[package]\nname = "helper"\nversion = "0.1.0"\n'
                             'edition = "2021"\n',
        'helper/src/lib.rs': library})
    change(repo, {'helper/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a source change in a path package reached through package.workspace', repo, base)

    proc_outside = ('[package]\nname = "mac"\nversion = "0.1.0"\nedition = "2021"\n\n'
                    '[lib]\nproc-macro = true\npath = "../shared/lib.rs"\n')
    repo, base = make_repo({'mac/Cargo.toml': proc_outside,
                            'shared/lib.rs': library})
    change(repo, {'shared/lib.rs': library + 'pub fn added() {}\n'})
    reason('a change to a procedural macro source outside its package directory', repo, base,
           'procedural macro')

    repo, base = make_repo({
        'Cargo.toml': package + '\n[patch.crates-io]\n'
                      'patchcrate = { path = "vendor/patchcrate" }\n',
        'src/lib.rs': library,
        'vendor/patchcrate/Cargo.toml': '[package]\nname = "patchcrate"\n'
                                        'version = "0.1.0"\nedition = "2021"\n',
        'vendor/patchcrate/src/lib.rs': library})
    change(repo, {'vendor/patchcrate/src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a source change in a [patch.crates-io] path directory', repo, base)

    repo, base = make_repo({
        'Cargo.toml': package,
        'build.rs': 'mod extra;\nfn main() {}\n',
        'src/lib.rs': library,
        'src/extra.rs': 'pub fn helper() {}\n'})
    change(repo, {'src/extra.rs': 'pub fn helper() {}\npub fn added() {}\n'})
    reason('a changed .rs file in a package whose build script holds mod', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library},
                           symlinks={'link': 'src/lib.rs'})
    change(repo, {'src/lib.rs': library + 'pub fn added() {}\n'})
    reason('a tracked symbolic link', repo, base)

    repo, base = make_repo({'Cargo.toml': package, 'src/lib.rs': library})
    change(repo, {'Cargo.toml': '[package\nname = "fixture"\n'})
    error('an unparsable manifest', repo, base)

    root_ctx.cleanup()
    print('semver_build_code selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        top = decode(git(None, 'rev-parse', '--show-toplevel')).strip()
        reasons = find_reasons(top, argv[1])
    except ReadError as error:
        print(f'semver_build_code: {error}', file=sys.stderr)
        return 2
    for reason in reasons:
        print(f'semver_build_code: {reason}')
    return 1 if reasons else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
