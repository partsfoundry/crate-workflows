#!/usr/bin/env python3
"""Every Rust file git tracks under a root sits in a module tree (nife's orphan-file rule).

    python3 orphan_modules.py [--root DIR] [--exemptions FILE] [--selftest]

The judged set is the list git gives: `--root DIR` (default `.`) names the directory whose tracked
`.rs` files are judged, and it is the directory git is read from, so `git ls-files` there lists that
subtree and no other. Each file is judged against the nearest `Cargo.toml` above it that declares a
`[package]`, at any depth, so a fuzz target under `fuzz/` is judged on `fuzz/Cargo.toml` and a tool
crate under `tools/widget/` on `tools/widget/Cargo.toml`. A file under no such manifest is out of
scope: it is not a failure, and the run prints one notice for it and says the count in its success
line. A manifest with no `[package]` is a virtual workspace manifest, so it scopes nothing and roots
nothing.

Roots keep the form #247 established: `src/lib.rs`, `src/main.rs`, `build.rs`, `src/bin/*.rs`,
`src/bin/*/main.rs`, `*.rs` and `*/main.rs` under `tests/`, `benches/` and `examples/`, the `path`
of `[lib]`, `[[bin]]`, `[[test]]`, `[[example]]` and `[[bench]]`, `#[path = "..."]` a module
declaration names, and `include!`, `include_str!` or `include_bytes!` of a `.rs` file. `mod foo;`
resolves the way rustc resolves it: to `foo.rs` or `foo/mod.rs` beside a crate root or a `mod.rs`,
and inside a directory named for the declaring file otherwise (`a.rs` declares `a/b.rs`). Roots and
every edge target are held to the tracked set, so an untracked file is never judged and never makes
another file live. Roots are gathered from every package manifest in scope, so an outer `[[test]]`
path or `#[path]` that names a file inside a nested package still roots it, and a file is named once
however many roots reach it.

A repository that carries code another project owns, such as a vendored allocator, keeps that code
as written so its fixes go upstream, and lists each orphan in `--exemptions FILE`, one
`<path> <reason>` per line (`exemptions_file.py` reads it). The path is written from the working
directory, which is also the base the run writes every finding and every out-of-scope notice from,
so the two ends of the comparison agree: an entry for a crate in a subdirectory reads
`first_crate/src/x.rs`, and an entry for a repository-root crate keeps `src/x.rs`. An entry that
answers no finding fails, so the list can only shrink; a missing file exempts nothing, and a broken
entry exits 2. Code the repository owns has no such way out.

The parser reads declarations and literal include arguments only, so it has blind spots. A `mod` a
macro expansion declares reaches nothing here, and a file that only such a declaration names reads
as an orphan. A file outside the tracked set is never judged: an untracked file, a generated file
and a file on disk that git does not track all sit outside the verdict. An `include!`,
`include_str!` or `include_bytes!` whose argument is built at compile time rather than written as a
string literal names no target, so a file it reaches reads as an orphan. A tracked file that is
missing from disk is skipped, as nife's helper skips it. When `git ls-files` fails, because the
index cannot be read, the run refuses with exit 2 and names git's first line of standard error: a
gate that judged no file would report every file declared.
"""

import contextlib
import io
import os
import posixpath
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import exemptions_file  # noqa: E402
import rust_names  # noqa: E402

USAGE = "pass --root <the directory holding the crate's Cargo.toml>"


class ManifestError(Exception):
    """A tracked `Cargo.toml` that does not parse; a fault, not a finding."""

    def __init__(self, path):
        super().__init__(path)
        self.path = path


class GitError(Exception):
    """`git ls-files` refused to list the index; a fault, not an empty file set."""

    def __init__(self, line):
        super().__init__(line)
        self.line = line


def norm(path):
    """A path as the run compares it: posix separators, `./` and doubled slashes dropped."""
    return exemptions_file.normal_path(posixpath.normpath(str(path)))


def report_path(path):
    """`path` as the run writes it: relative to the working directory, normalized."""
    return exemptions_file.normal_path(os.path.relpath(os.path.abspath(str(path))))


def git(*args):
    return subprocess.run(('git',) + args, capture_output=True, text=True)


def inside_work_tree(root):
    """Whether `root` sits inside a git work tree; a bare repository answers false."""
    done = git('-C', str(root), 'rev-parse', '--is-inside-work-tree')
    return done.returncode == 0 and done.stdout.strip() == 'true'


def tracked(root):
    """`(names, None)` for the paths git tracks under `root`, relative to it, or `(None, line)` with
    git's first line of standard error when it refuses to list the index. The index is enough, so a
    shallow checkout is enough and no history is read. An empty list is a real answer and a failure
    is not: a run that read a broken index as no file would report every file declared."""
    done = git('-C', str(root), 'ls-files', '-z')
    if done.returncode != 0:
        return None, (done.stderr.strip().splitlines() or ['git ls-files failed'])[0]
    return [name for name in done.stdout.split('\0') if name], None


def module_declarations(text):
    """`(name, path_attribute, inline_dirs)` for every `mod name;` in `text`, read from the tokens
    so a comment, a string or a raw string never names a module. `inline_dirs` lists the inline
    modules around the declaration, whose names are directories on the way to the file."""
    toks = [t for t in rust_names.tokens(text) if t.kind != 'doc']
    found, inline, depth = [], [], 0
    path, i, n = None, 0, len(toks)
    while i < n:
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < n else None
        if t.text == '#' and t.kind == 'punct' and nxt is not None and nxt.text == '[':
            end = rust_names._match(toks, i + 1)
            body = toks[i + 2:end - 1]
            if len(body) >= 3 and body[0].text == 'path' and body[1].text == '=' \
                    and body[2].kind == 'str':
                path = body[2].text
            i = end
            continue
        if t.kind == 'ident' and t.text == 'pub':
            i += 1
            if i < n and toks[i].text == '(' and toks[i].kind == 'punct':
                i = rust_names._match(toks, i)
            continue
        if t.kind == 'ident' and t.text == 'mod' and nxt is not None and nxt.kind == 'ident':
            after = toks[i + 2] if i + 2 < n else None
            if after is not None and after.kind == 'punct' and after.text == ';':
                found.append((nxt.text, path, tuple(name for name, _ in inline)))
            elif after is not None and after.kind == 'punct' and after.text == '{':
                inline.append((nxt.text, depth))
                depth += 1
                i += 3
                path = None
                continue
            path = None
            i += 2
            continue
        if t.kind == 'punct' and t.text == '{':
            depth += 1
        elif t.kind == 'punct' and t.text == '}':
            depth -= 1
            if inline and inline[-1][1] == depth:
                inline.pop()
        path = None
        i += 1
    return found


def include_targets(text):
    """The path string of every `include!`, `include_str!` and `include_bytes!` in `text` that names
    a `.rs` file, read from the tokens so a comment or an unrelated string names none. The rule
    matches nife's helpers/orphan_rust.py, which this check ports (#216)."""
    toks = [t for t in rust_names.tokens(text) if t.kind != 'doc']
    found, i, n = [], 0, len(toks)
    while i + 3 < n:
        if toks[i].kind == 'ident' and toks[i].text in ('include', 'include_str', 'include_bytes') \
                and toks[i + 1].text == '!' and toks[i + 2].text == '(' \
                and toks[i + 3].kind == 'str':
            if toks[i + 3].text.endswith('.rs'):
                found.append(toks[i + 3].text)
            i += 4
            continue
        i += 1
    return found


def children_dir(f, is_root):
    """Where `mod x;` inside `f` looks for `x`: beside a crate root or a `mod.rs`, and inside a
    directory named for the file otherwise (`a.rs` declares `a/b.rs`)."""
    if is_root or f.name == 'mod.rs':
        return f.parent
    return f.parent / f.stem


def survey(root):
    """`({manifest directory: manifest data}, {tracked .rs path: its Path})` for the files git
    tracks under `root`. A manifest is every tracked path whose basename is `Cargo.toml`, at any
    depth; one that declares no `[package]` is a virtual workspace manifest and scopes nothing. A
    manifest that does not parse raises `ManifestError`. Every key is written from the working
    directory, which is the one base the finding line, the out-of-scope notice and the exemption
    key share. A `git ls-files` that fails raises `GitError`."""
    manifests, files = {}, {}
    names, failure = tracked(root)
    if names is None:
        raise GitError(failure)
    for name in names:
        source = Path(root) / name
        if PurePosixPath(name).name == 'Cargo.toml':
            try:
                data = tomllib.loads(source.read_text(encoding='utf-8'))
            except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                raise ManifestError(report_path(source))
            if isinstance(data.get('package'), dict):
                manifests[report_path(source.parent)] = data
        elif name.endswith('.rs'):
            files[report_path(source)] = source
    return manifests, files


def nearest(path, manifest_dirs):
    """The manifest directory that encloses `path` with the longest prefix, or None when no
    manifest does. The nearest manifest is the one a file is judged against, so a nested package
    keeps its own verdict."""
    parts = PurePosixPath(path).parts
    best = None
    for directory in manifest_dirs:
        dparts = PurePosixPath(directory).parts
        if parts[:len(dparts)] == dparts and (best is None or len(dparts) > len(best[1])):
            best = (directory, dparts)
    return best[0] if best else None


def roots(directory, manifest, files):
    """The roots of one package, held to the tracked set: `src/lib.rs`, `src/main.rs`, `build.rs`,
    `src/bin/*.rs`, `src/bin/*/main.rs`, `*.rs` and `*/main.rs` under tests/, benches/ and
    examples/, and the `path` of every Cargo target in the manifest. A target path is kept even
    when it names a file inside a nested package: it is a root of the manifest that names it, and
    the file is judged once in this run either way."""
    base = PurePosixPath(directory)
    found = [norm(base / name) for name in ('src/lib.rs', 'src/main.rs', 'build.rs')]
    for path in files:
        p = PurePosixPath(path)
        for name in ('src/bin', 'tests', 'benches', 'examples'):
            sub = base / name
            if p.parent == sub:
                found.append(path)
            elif p.parent.parent == sub and p.name == 'main.rs':
                found.append(path)
    targets = [manifest.get('lib') or {}]
    for kind in ('bin', 'test', 'example', 'bench'):
        targets.extend(manifest.get(kind) or [])
    for item in targets:
        if isinstance(item, dict) and item.get('path'):
            found.append(norm(base / item['path']))
    return [path for path in found if path in files]


def declared(root, files, rootset):
    """The tracked `.rs` files the roots reach: every root, every `mod` declaration and every
    include of a `.rs` file, resolved the way rustc resolves them. An edge to a path outside the
    tracked set reaches nothing, so an untracked file cannot root anything and cannot make another
    file live."""
    seen = set()
    queue = list(rootset)
    crate_roots = set(rootset)
    while queue:
        name = queue.pop()
        # A tracked path the working tree no longer holds is skipped, as nife's helper skips it:
        # `rm` before `git add -A` leaves one, and reading it would crash the run.
        if name in seen or name not in files or not files[name].is_file():
            continue
        seen.add(name)
        f = PurePosixPath(name)
        text = files[name].read_text(encoding='utf-8', errors='replace')
        for target in include_targets(text):
            included = norm(f.parent / target)
            crate_roots.add(included)
            queue.append(included)
        base = children_dir(f, name in crate_roots)
        for mod_name, path, inline in module_declarations(text):
            if path:
                queue.append(norm(f.parent.joinpath(*inline, path)))
                continue
            here = base.joinpath(*inline)
            plain = norm(here / (mod_name + '.rs'))
            queue.append(plain if plain in files else norm(here / mod_name / 'mod.rs'))
    return seen


def refusal(token):
    """The refusal of an argument that is not `--root` or `--exemptions`. `--src` judges whatever
    is on disk, which is the rule this check replaced, so it names its replacement rather than
    keeping two file-set rules alive."""
    if token == '--src':
        return f'orphan_modules: --src is gone; {USAGE} (#249)'
    return f'orphan_modules: {token} is not an argument; {USAGE} (#249)'


def main(argv):
    root = Path('.')
    exemptions = None
    args = argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == '--selftest':
            return selftest()
        if arg in ('--root', '--exemptions'):
            if i + 1 >= len(args):
                print(f'orphan_modules: {arg} wants a value; {USAGE} (#249)', file=sys.stderr)
                return 2
            if arg == '--root':
                root = Path(args[i + 1])
            else:
                exemptions = args[i + 1]
            i += 2
            continue
        print(refusal(arg), file=sys.stderr)
        return 2

    if not inside_work_tree(root):
        print(f'orphan_modules: {root} is not inside a git work tree; this check judges the files '
              'git tracks (#249)', file=sys.stderr)
        return 2
    try:
        manifests, files = survey(root)
    except ManifestError as bad:
        print(f'orphan_modules: {bad.path} does not parse as a manifest; a repository whose '
              'Cargo.toml does not parse is a fault (#249)', file=sys.stderr)
        return 2
    except GitError as bad:
        print(f'orphan_modules: {root} has an index git cannot read; this check judges the files '
              f'git tracks, and git said {bad.line} (#249)', file=sys.stderr)
        return 2

    entries, errors = exemptions_file.load(exemptions, ('path',))
    for error in errors:
        print(f'orphan_modules: {error}', file=sys.stderr)
    if errors:
        return 2

    name = Path(exemptions).name if exemptions else 'orphan-modules-exemptions'
    dirs = sorted(manifests)
    outside = [path for path in sorted(files) if nearest(path, dirs) is None]
    present = {path for path, source in files.items() if source.is_file()}
    judged = [path for path in sorted(present) if nearest(path, dirs) is not None]
    rootset = set()
    for directory, manifest in manifests.items():
        rootset |= set(roots(directory, manifest, files))
    reach = declared(root, files, rootset)

    bad = False
    for path in outside:
        print(f'==> orphan modules: {path} is under no Cargo.toml that declares a package '
              '(out of scope)')
    used = set()
    for path in judged:
        if path in reach:
            continue
        key = (path,)
        if key in entries:
            used.add(key)
            print(f'==> orphan modules: {path} is exempt ({name}:{entries[key]["line"]})')
        else:
            print(f'orphan_modules: {path} is in no module tree', file=sys.stderr)
            bad = True
    for key, entry in entries.items():
        if key in used:
            continue
        # Say why the entry found nothing: a file a root reaches is in a module tree, a file under
        # no package manifest is outside the verdict by the ruling, a file git tracks that the
        # working tree no longer holds is not judged in this run, and any other path is not in the
        # set git gave this run.
        if key[0] in reach:
            why = 'is in a module tree'
        elif key[0] in outside:
            why = 'is under no Cargo.toml that declares a package, so this run does not judge it'
        elif key[0] in files and key[0] not in present:
            why = 'is tracked but is not in the working tree, so this run does not judge it'
        else:
            why = f'is not among the files git tracks under {norm(root)}'
        print(f'orphan_modules: {name}:{entry["line"]}: {key[0]} {why}; drop the entry',
              file=sys.stderr)
        bad = True
    if not bad:
        print(f'==> orphan modules: every Rust file is declared ({len(files)} tracked .rs files '
              f'in {len(manifests)} package manifests; {len(outside)} out of scope)')
    return 1 if bad else 0


def selftest():
    """The cases that hold the rule: the tracked set, the nearest manifest at any depth, the
    out-of-scope notice, the refusal of `--src`, and the one base the exemptions file shares with
    the finding. Each fixture is a git repository of its own (`git init -q`, then `git add -f .`),
    and each case is driven through `main()`."""
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def repo(root, tree):
        """Write `tree` ({path: text}) into `root`, then track all of it."""
        for name, body in tree.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        subprocess.run(['git', 'init', '-q'], cwd=str(root), check=True, capture_output=True)
        stage(root)
        return root

    def stage(root):
        subprocess.run(['git', 'add', '-f', '.'], cwd=str(root), check=True, capture_output=True)

    def run(root, *args, where=None):
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(str(where or root))
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(['orphan_modules.py', *args])
        finally:
            os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def success(files, manifests, outside):
        return (f'==> orphan modules: every Rust file is declared ({files} tracked .rs files in '
                f'{manifests} package manifests; {outside} out of scope)\n')

    def notice(path):
        return f'==> orphan modules: {path} is under no Cargo.toml that declares a package (out of scope)\n'

    def finding(path):
        return f'orphan_modules: {path} is in no module tree\n'

    package = '[package]\nname = "x"\n'

    # 1. An untracked file is not judged: the file list is git's, never a walk of the filesystem.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {'Cargo.toml': package, 'src/lib.rs': ''})
        (root / 'src' / 'untracked.rs').write_text('//! written after git add\n')
        expect('an untracked file is not judged', run(root, '--root', '.'),
               (0, success(1, 1, 0), ''))

    # 2. A tool crate is judged on its own manifest, and its orphan is named once.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'tools/widget/Cargo.toml':
                '[package]\nname = "widget"\n[[bin]]\nname = "widget"\npath = "src/main.rs"\n',
            'tools/widget/src/main.rs': 'mod helper;\n',
            'tools/widget/src/helper.rs': '',
        })
        expect('a tool crate is judged', run(root, '--root', '.'),
               (0, success(3, 2, 0), ''))
        (root / 'tools' / 'widget' / 'src' / 'main.rs').write_text('')
        expect('a tool crate orphan is named once', run(root, '--root', '.'),
               (1, '', finding('tools/widget/src/helper.rs')))

    # 3. A fuzz package is judged on the `[[bin]]` path its own manifest gives it.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'fuzz/Cargo.toml':
                '[package]\nname = "t"\n[[bin]]\nname = "t"\npath = "fuzz_targets/t.rs"\n',
            'fuzz/fuzz_targets/t.rs': '',
        })
        expect('a fuzz package is judged', run(root, '--root', '.'),
               (0, success(2, 2, 0), ''))
        (root / 'fuzz' / 'fuzz_targets' / 'u.rs').write_text('//! no [[bin]] entry\n')
        stage(root)
        expect('a fuzz target with no target entry fails', run(root, '--root', '.'),
               (1, '', finding('fuzz/fuzz_targets/u.rs')))

    # 4. A file under no manifest is out of scope: one notice, then the counts, and no finding.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {'crates/a/Cargo.toml': package, 'scripts/generate.rs': ''})
        expect('a file under no manifest is out of scope', run(root, '--root', '.'),
               (0, notice('scripts/generate.rs') + success(1, 1, 1), ''))

    # 5. A virtual workspace manifest scopes nothing and roots nothing.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': '[workspace]\nmembers = ["a"]\n',
            'a/Cargo.toml': package,
            'a/src/lib.rs': '',
            'loose.rs': '//! no package encloses me\n',
        })
        expect('a virtual workspace manifest scopes nothing', run(root, '--root', '.'),
               (0, notice('loose.rs') + success(2, 1, 1), ''))

    # 6. The walk judges the union of every package manifest's roots: roots are gathered from every
    # package manifest in scope and one walk judges them, so a file no root reaches is named once
    # however many manifests enclose it. Which enclosing manifest is nearest never enters that
    # verdict, so no selector can change it; cases 7, 11 and 12 guard the gathering itself.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': 'mod helper;\n',
            'tools/t/Cargo.toml': package,
            'tools/t/src/helper.rs': '',
        })
        expect('a file no root reaches is named once', run(root, '--root', '.'),
               (1, '', finding('tools/t/src/helper.rs')))

    # 7. A nearer package's tests/ roots its own files, with no `mod` anywhere.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'tools/t/Cargo.toml': package,
            'tools/t/tests/it.rs': '',
        })
        expect("a nearer package's tests roots its own files", run(root, '--root', '.'),
               (0, success(2, 2, 0), ''))

    # 8. `--src` and a positional path are refused, and the refusal names `--root`.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {'Cargo.toml': package, 'src/lib.rs': ''})
        expect('--src is refused',
               run(root, '--src', '.'),
               (2, '', 'orphan_modules: --src is gone; pass --root <the directory holding the '
                       "crate's Cargo.toml> (#249)\n"))
        expect('a positional path is refused', run(root, '.'),
               (2, '', "orphan_modules: . is not an argument; pass --root <the directory holding "
                       "the crate's Cargo.toml> (#249)\n"))

    # 9. A directory outside git is refused: the check reads git, so it needs a work tree.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'src').mkdir()
        (root / 'Cargo.toml').write_text(package)
        expect('a directory outside git is refused', run(root, '--root', str(root)),
               (2, '', f'orphan_modules: {root} is not inside a git work tree; this check judges '
                       'the files git tracks (#249)\n'))

    # 10. A tracked manifest that does not parse is a fault, and the refusal names it.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {'Cargo.toml': '[package\n', 'src/lib.rs': ''})
        expect('a manifest that does not parse is refused', run(root, '--root', '.'),
               (2, '', 'orphan_modules: Cargo.toml does not parse as a manifest; a repository '
                       'whose Cargo.toml does not parse is a fault (#249)\n'))

    def nested(root):
        """The case 11 fixture: a package under tests/, and a deeper one under its tests/."""
        return repo(root, {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'tests/nested/Cargo.toml': package,
            'tests/nested/src/main.rs': 'mod declared;\n',
            'tests/nested/src/declared.rs': '',
            'tests/nested/src/undeclared.rs': '//! nobody declares me\n',
            'tests/nested/tests/deeper/Cargo.toml': package,
            'tests/nested/tests/deeper/src/lib.rs': '',
            'tests/nested/tests/deeper/src/lost.rs': '//! nobody declares me either\n',
        })

    # 11. A nested package is judged at any depth, and each orphan is named once.
    with tempfile.TemporaryDirectory() as tmp:
        root = nested(Path(tmp))
        expect('a nested package is judged at any depth, each orphan named once',
               run(root, '--root', '.'),
               (1, '', finding('tests/nested/src/undeclared.rs')
                       + finding('tests/nested/tests/deeper/src/lost.rs')))

    # 12. A file inside a nested package that an outer `[[test]]` path names is a root: it is
    # gathered from the manifest that names it, so no third line appears.
    with tempfile.TemporaryDirectory() as tmp:
        root = nested(Path(tmp))
        (root / 'Cargo.toml').write_text(
            package + '[[test]]\nname = "deep"\npath = "tests/nested/harness.rs"\n')
        (root / 'tests' / 'nested' / 'harness.rs').write_text('//! named by the outer [[test]]\n')
        stage(root)
        expect('a file an outer [[test]] path names is a root', run(root, '--root', '.'),
               (1, '', finding('tests/nested/src/undeclared.rs')
                       + finding('tests/nested/tests/deeper/src/lost.rs')))

    # 13. An entry that names a file inside a nested package exempts it, and the run states its
    # counts.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'tests/nested/Cargo.toml': package,
            'tests/nested/src/main.rs': '',
            'tests/nested/src/vendored.rs': '',
            'orphan-modules-exemptions': 'tests/nested/src/vendored.rs owned by another project\n',
        })
        expect('an entry for a file in a nested package exempts it',
               run(root, '--root', '.', '--exemptions', str(root / 'orphan-modules-exemptions')),
               (0, '==> orphan modules: tests/nested/src/vendored.rs is exempt '
                   '(orphan-modules-exemptions:1)\n' + success(3, 2, 0), ''))

    # 14. The exemption file keeps its rules: an orphan passes, a declared file and a broken entry
    # are refused, and a file with no entry leaves the finding.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': 'mod a;\n',
            'src/a.rs': '',
            'src/vendored.rs': '',
        })
        ex = root / 'orphan-modules-exemptions'

        def exempted(text):
            ex.write_text(text)
            return run(root, '--root', '.', '--exemptions', str(ex))

        here = 'src/vendored.rs'
        expect('an exempted orphan passes',
               exempted(f'{here} owned by another project\n'),
               (0, f'==> orphan modules: {here} is exempt (orphan-modules-exemptions:1)\n'
                   + success(3, 1, 0), ''))
        expect('an entry for a declared file fails',
               exempted(f'{here} owned by another project\nsrc/a.rs wrong\n'),
               (1, f'==> orphan modules: {here} is exempt (orphan-modules-exemptions:1)\n',
                'orphan_modules: orphan-modules-exemptions:2: src/a.rs is in a module tree; '
                'drop the entry\n'))
        expect('an entry with no reason exits 2', exempted(f'{here}\n')[0], 2)
        expect('no entry leaves the orphan', exempted('# nothing\n'),
               (1, '', finding(here)))

    # 15. An entry and a finding share one base, the working directory, and an absolute root is
    # rewritten from it too.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'crates/a/Cargo.toml': package,
            'crates/a/src/lib.rs': '',
            'crates/a/src/vendored.rs': '',
        })
        ex = root / 'orphan-modules-exemptions'
        counted = success(2, 1, 0)
        ex.write_text('crates/a/src/vendored.rs owned by another project\n')
        expect('an entry and a finding share one base, the working directory',
               run(root, '--root', 'crates/a', '--exemptions', str(ex)),
               (0, '==> orphan modules: crates/a/src/vendored.rs is exempt '
                   '(orphan-modules-exemptions:1)\n' + counted, ''))
        ex.write_text('src/vendored.rs owned by another project\n')
        # The body states both lines: this orphan is also unexempted, so the finding line comes
        # first, and the stale-entry line follows because the key was written from the root.
        expect('the key is written from the working directory, not from the root',
               run(root, '--root', 'crates/a', '--exemptions', str(ex)),
               (1, '', finding('crates/a/src/vendored.rs')
                       + 'orphan_modules: orphan-modules-exemptions:1: src/vendored.rs is not '
                         'among the files git tracks under crates/a; drop the entry\n'))
        ex.write_text('crates/a/src/vendored.rs owned by another project\n')
        expect('an absolute root is rewritten from the working directory',
               run(root, '--root', str(root / 'crates' / 'a'), '--exemptions', str(ex)),
               (0, '==> orphan modules: crates/a/src/vendored.rs is exempt '
                   '(orphan-modules-exemptions:1)\n' + counted, ''))

    # 16. A tracked file the working tree no longer holds is skipped, not read: `rm` before
    # `git add -A` leaves one, and it appears in no line of either stream.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'src/bin/gone.rs': '//! deleted from disk before the run\n',
        })
        (root / 'src' / 'bin' / 'gone.rs').unlink()
        expect('a tracked root gone from disk is skipped', run(root, '--root', '.'),
               (0, success(2, 1, 0), ''))
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': 'mod gone;\n',
            'src/gone.rs': '//! deleted from disk before the run\n',
        })
        (root / 'src' / 'gone.rs').unlink()
        expect('a tracked edge target gone from disk is skipped', run(root, '--root', '.'),
               (0, success(2, 1, 0), ''))

    # 17. A git index that cannot be read is refused, not read as an empty file set: the run that
    # judged no file would report every file declared.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'src/orphan.rs': '//! nobody declares me\n',
        })
        expect('the index reads before it breaks', run(root, '--root', '.'),
               (1, '', finding('src/orphan.rs')))
        (root / '.git' / 'index').write_bytes(b'junk\n')
        done = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'],
                              capture_output=True, text=True)
        expect('a junk index makes git ls-files fail', done.returncode != 0, True)
        line = (done.stderr.strip().splitlines() or ['git ls-files failed'])[0]
        expect('an index git cannot read is refused', run(root, '--root', '.'),
               (2, '', 'orphan_modules: . has an index git cannot read; this check judges the '
                       f'files git tracks, and git said {line} (#249)\n'))

    # 18. An entry for a file git tracks that the working tree no longer holds gets a reason that
    # is true for that path, not the one for a file git does not track.
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(Path(tmp), {
            'Cargo.toml': package,
            'src/lib.rs': '',
            'src/vendored.rs': '//! deleted from disk before the run\n',
        })
        (root / 'src' / 'vendored.rs').unlink()
        ex = root / 'orphan-modules-exemptions'
        ex.write_text('src/vendored.rs owned by another project\n')
        expect('an entry for a file gone from disk says so',
               run(root, '--root', '.', '--exemptions', str(ex)),
               (1, '', 'orphan_modules: orphan-modules-exemptions:1: src/vendored.rs is tracked '
                       'but is not in the working tree, so this run does not judge it; drop the '
                       'entry\n'))

    print('orphan_modules selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
