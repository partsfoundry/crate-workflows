#!/usr/bin/env python3
"""The architect rules a crate repository keeps: the dependency rule and the repository settings file rule.

    git diff --text --no-renames --unified=1000000 <base> HEAD -- '*.toml' | python3 architect-label-rules.py --base-rev <base> [--owner OWNER] [--repo OWNER/NAME] [--settings PATH]

Exit 0 means a rule fired and the caller adds `needs-architect`; 1 means nothing fired; 2 usage, or a
missing or malformed organization variable; 3 a crash, or a tree this cannot judge, such as one with
a submodule. The caller routes 2 and 3 to a person. `--ask` reads findings back and prints the
question each one asks, for the finding comment.

This file holds two of the three rules a standalone crate keeps: the dependency rule and the
repository settings file rule. `helpers/semver-rule.sh` holds the other. The dropped rules (the
ABI surface, the spawn protocol, the syscall errors, the decisions tree) watch files only nife
has. `unified=1000000` turns each changed file's hunk into that file's whole content, so the diff
on stdin is enough to say WHICH manifests changed; the graphs themselves are read from the
worktree (head) and from `git show <base>:<path>` (base), because a dependency "new to the graph"
means new against every manifest at the base, not just the ones this diff touches: adding a
dependency to one crate is new even when another crate already had it. `Cargo.lock` is not a
manifest and is skipped.

Every dependency table counts: `[dependencies]`, `[dev-dependencies]` and `[build-dependencies]`
(with the underscore spellings cargo reads before edition 2024), the same three under each
`[target.'cfg(...)']` or `[target.<triple>]`, and `[workspace.dependencies]`.

The rule reads the shapes that `SHAPES` lists and no other. In a manifest that the diff changes, a
table, a key or an entry that it does not list is a finding named `shape`, and so is a manifest that
does not parse: the rest of the manifest is still judged, and a person looks at what was not read.
At the base, such an entry counts as absent. To accept one more shape, add it to `SHAPES` with a
test.
A `git` source is read with a `rev` or a `tag`, with or without a `version`; a `branch`, an
entry naming both `rev` and `tag`, or an entry naming neither is a shape finding.
So is a `tag` that is not a release tag (`v<version>` or `<package>-v<version>`), or one on a
repository outside the organization's `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` fact and outside the
repositories `organization.owns` counts (the judging owner, `template.repository` and
`repositories_elsewhere`). In an organization the legacy settings do not name, a missing
variable exits 2, except on a fork pull request, which is judged with empty own organizations.

A dependency is new when the base's graph does not take its package from the same source. The
package is the name cargo resolves: the `package =` of a renamed dependency, else its key. The
source is crates.io, a `path`, or the repository of a `git` entry; a `git` or `path` entry with a
`version` has a second one, because the published crate takes the package from crates.io, unless the
crate is an unpublished fuzz crate. So a package that moves to another source is new, and so is one
that gains a `version` beside its `git` or `path`. A change of version requirement, git rev, tag or
branch is not new, and neither is a new key that renames a package already there. A path dependency
on another member of the same workspace is how one crate of a repository of several uses another, so
it is not a dependency new to the graph (the member is read as a manifest of its own). With a
`version`, crates.io answers for it in the published crate, so it is a dependency like the rest
unless the run-time own-crate check approves it. The same holds for a git dependency on one of our
own repositories. Any other path, a vendored third-party crate included, is a dependency like the
rest.

Two standing approvals are skipped, and only in a fuzz crate: a manifest at `<dir>/fuzz/Cargo.toml`
whose package has `publish = false` (or `publish = []`) and `[package.metadata] cargo-fuzz = true`.
In its `[dependencies]` table, `libfuzzer-sys` from crates.io with a requirement inside 0.4 (`0.4`,
`0.4.N`, with an optional `^`, `~` or `=`) is approved, and so is a path dependency on `<dir>`
itself, the crate under test, when its name matches the package `<dir>/Cargo.toml` declares. Any
other dependency of a fuzz crate fires, as does `libfuzzer-sys` anywhere else. A third standing
approval covers the organizations' own crates, in any manifest and any table. `helpers/own_crates.py`
decides at run time whether a dependency is our own. Its repository's `full_name`, read from
GitHub, must have an owner in `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` or counted by `organization.owns`
(the judging owner, `template.repository` and the exact `repositories_elsewhere` names in
`settings/repository-settings.json`); a named owner that is not ours is refused at once, a failed
read holds the dependency, and a move between our organizations still passes. Its own
`.github/repository-settings.toml` on its default branch must parse and give a crate profile,
`published-crate` or `unpublished-crate`. A plain
crates.io requirement (only `version`, `features`, `default-features` and `optional` keys) also
needs crates.io to have the package, its `repository` field to name a GitHub repository satisfying
those two conditions, and crates.io to list at least one owner with every owner in
`CRATE_WORKFLOWS_CRATES_IO_OWNERS` (compared without case). A git dependency without a `version`
needs the first two conditions; a git dependency with a `version` is approved when its repository
passes them and crates.io has no package of that name or its crates.io package passes the plain
crates.io conditions. A path dependency on a workspace member with a `version` is approved the same
way, since the member is in the repository being judged. A failed or missing answer holds the
dependency, and the labeler prints one notice for each new dependency held for a reason other than
`not one of our organizations`: `architect-label-rules: own crate <package>: <reason>`. Any other
key naming where cargo fetches code (`registry`, `path`, a foreign `git`) takes a dependency out of
the approval. A third-party crate fires, and so does one whose name only resembles ours:
`example-fork/x`, a repository of nifeos named `moho_abi_fork` or `moho_abi2`. The judging owner is
`--owner`, else the owner in `GITHUB_REPOSITORY`, else `template.organization` with a notice. A
judging owner that differs from `template.organization` prints one notice and is still judged as
itself.

The first rule is the dependency rule above. The second rule (a semver break new against the last
release) is not here: it needs `cargo-semver-checks` run against the crate twice, which
helpers/semver-rule.sh does as the calling workflow's own step, merged into the same findings list.
The third rule is the repository settings file rule: it holds a change to
`.github/repository-settings.toml` that deletes the file, adds a file for the first time, changes
the profile other than `unpublished-crate` to `published-crate`, or adds an `actions_allowed`
pattern. The base and head texts are read with git. The names `settings_findings`, `settings_text`
and `--repo` are provisional until calef's naming pass.
"""

import argparse
import collections
import json
import os
import re
import subprocess
import sys
import tomllib

import organization
import own_crates
import repository_settings

# The keys that name a dependency table, at the top level of a manifest or under one
# `[target.<...>]`. Cargo still reads the underscore spellings before edition 2024, so they count
# too.
DEPENDENCY_KEYS = ('dependencies', 'dev-dependencies', 'build-dependencies',
                   'dev_dependencies', 'build_dependencies')

# What the rule reads, the one list. A manifest that says anything else is a finding of its own, so a
# person looks: `manifest`, `workspace` and `target` are the keys of the manifest, of `[workspace]`
# and of each `[target.<...>]`; `source` is each set of keys that may name an entry's source, all
# strings; `option` is what may stand beside them, with its type. An entry that is a string is read.
SHAPES = {
    'manifest': {'package', 'dependencies', 'dev-dependencies', 'build-dependencies', 'target',
                 'workspace', 'lints', 'features', 'profile', 'lib', 'bin', 'test', 'bench', 'example'},
    'workspace': {'members', 'exclude', 'default-members', 'resolver', 'package', 'metadata', 'lints',
                  'dependencies'},
    'target': {'dependencies', 'dev-dependencies', 'build-dependencies'},
    'source': ({'version'}, {'path'}, {'path', 'version'}, {'git', 'rev'}, {'git', 'rev', 'version'},
               {'git', 'tag'}, {'git', 'tag', 'version'}, {'package', 'version'}),
    'option': {'features': list, 'default-features': bool, 'optional': bool},
}

# One dependency as a manifest declares it: its key, its version requirement, and the package cargo
# resolves it to (the `package =` of a renamed dependency, else the key), and where its code comes from
# (`dependency_sources`).
Dependency = collections.namedtuple('Dependency', 'name req package sources')


def workspace_member_dirs(path):
    """The real directories of the workspace's members, for the manifest at `path`; empty when
    cargo cannot say (no such manifest, no cargo), which exempts nothing."""
    try:
        import crate_info
        return {os.path.dirname(os.path.realpath(m['manifest'])) for m in crate_info.members(path)}
    except (ImportError, RuntimeError, OSError):
        return set()


GITHUB_GIT_URL = own_crates.GITHUB_GIT_URL
PLAIN_REQUIREMENT_KEYS = own_crates.PLAIN_REQUIREMENT_KEYS
# A release tag as the release workflow names it (`tag_prefix` in helpers/crate_info.py),
# without the package prefix, which `unread_entry` strips.
RELEASE_TAG = re.compile(r'v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?')


LIBFUZZER_REQUIREMENT = re.compile(r'[\^~=]?0\.4(\.\d+)?')


def package_name(path):
    """The package name the manifest at `path` declares in the worktree, or None."""
    try:
        with open(path, 'rb') as f:
            name = tomllib.load(f).get('package', {}).get('name')
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return None
    return name if isinstance(name, str) else None


def unpublished_fuzz_crate(data, path):
    """True when `path` is a cargo-fuzz crate's `fuzz/Cargo.toml` whose package is never published."""
    if os.path.basename(path) != 'Cargo.toml' or os.path.basename(os.path.dirname(path)) != 'fuzz':
        return False
    package = data.get('package')
    if not isinstance(package, dict) or package.get('publish') not in (False, []):
        return False
    metadata = package.get('metadata')
    return isinstance(metadata, dict) and metadata.get('cargo-fuzz') is True


def fuzz_approved(table, name, spec, path, crate_name):
    """True when a standing approval covers this dependency of an unpublished fuzz crate."""
    if table != 'dependencies':
        return False
    if name == 'libfuzzer-sys':
        if isinstance(spec, dict):
            if set(spec) - {'version', 'features', 'default-features'}:
                return False  # git, path, registry or a renamed package: not the approved crate
            spec = spec.get('version')
        return isinstance(spec, str) and LIBFUZZER_REQUIREMENT.fullmatch(spec.strip()) is not None
    if not isinstance(spec, dict) or not isinstance(spec.get('path'), str):
        return False
    if set(spec) - {'path', 'version', 'features', 'default-features', 'package'}:
        return False
    crate_dir = os.path.dirname(os.path.dirname(path))
    target = os.path.join(os.path.dirname(path), spec['path'])
    return (os.path.normpath(target) == os.path.normpath(crate_dir or '.')
            and crate_name is not None and spec.get('package', name) == crate_name)


def dependency_tables(data, keys=DEPENDENCY_KEYS):
    """[(table, entries)] for every dependency table of a parsed manifest: the package's own, each
    under `[target.'cfg(...)']` or `[target.<triple>]`, and `[workspace.dependencies]`. `table` is
    the dotted name, `target.<cfg>.dependencies` for a target's. `keys` are the names looked for."""
    out = [(key, data.get(key)) for key in keys]
    workspace = data.get('workspace')
    if isinstance(workspace, dict):
        out.append(('workspace.dependencies', workspace.get('dependencies')))
    targets = data.get('target')
    if isinstance(targets, dict):
        for cfg, table in targets.items():
            if isinstance(table, dict):
                out += [(f'target.{cfg}.{key}', table.get(key)) for key in keys]
    return [(table, node) for table, node in out if isinstance(node, dict)]


def unread_entry(name, spec, own_organizations=(), judging=None, template=None):
    """What `SHAPES` does not list in the dependency entry `name`, in words; '' when the rule reads it."""
    if isinstance(spec, str):
        return ''
    if not isinstance(spec, dict):
        return f'the value is of type {type(spec).__name__}'
    source = set(spec) - set(SHAPES['option'])
    if source not in SHAPES['source']:
        return f'the source keys are {json.dumps(sorted(source))}'
    wrong = [key for key in sorted(spec) if not isinstance(spec[key], SHAPES['option'].get(key, str))]
    if wrong:
        return f'the wrong type is given for {json.dumps(wrong)}'
    if 'tag' in spec:
        repository = GITHUB_GIT_URL.fullmatch(spec['git'])
        allowed = repository is not None and (
            repository.group(1).lower() in {str(o).lower() for o in own_organizations}
            or (judging is not None and template is not None
                and organization.owns(repository.group(1), repository.group(2), judging, template)))
        if not allowed:
            return 'a tag on a repository outside our organizations'
        if not RELEASE_TAG.fullmatch(spec['tag'].removeprefix(f'{name}-')):
            return f'the tag {json.dumps(spec["tag"])} is not a release tag'
    return ''


def unread_shapes(data, path, own_organizations=(), judging=None, template=None):
    """One finding for each table, key or entry of a parsed manifest that `SHAPES` does not list."""
    out = []

    def table(where, node, known):
        if not isinstance(node, dict):
            out.append(f'shape: {path}: {where}: not a table')
            return {}
        out.extend(f'shape: {path}: {where}: the key {json.dumps(key)}'
                   for key in sorted(set(node) - known) if known)
        return node

    def entries(where, node):
        for name, spec in table(where, node, set()).items():
            unread = unread_entry(name, spec, own_organizations, judging, template)
            if unread:
                out.append(f'shape: {path}: {where}, entry {json.dumps(name)}: {unread}')

    table('the manifest', data, SHAPES['manifest'])
    parents = [('', data)]
    parents.append(('workspace.', table('[workspace]', data.get('workspace', {}), SHAPES['workspace'])))
    for cfg, node in table('[target]', data.get('target', {}), set()).items():
        where = f'target.{json.dumps(cfg)}'
        parents.append((f'{where}.', table(f'[{where}]', node, SHAPES['target'])))
    for prefix, node in parents:
        for key in sorted(SHAPES['target'] & set(node)):
            entries(f'[{prefix}{key}]', node[key])
    return out


def dependency_sources(spec, unpublished):
    """Where the code of one entry comes from: what a build here fetches, and, for a `git` or `path`
    entry with a `version`, `published`, because the published crate takes it from crates.io. An
    unpublished fuzz crate (`unpublished`) has no such second source."""
    if not isinstance(spec, dict) or not {'git', 'path'} & set(spec):
        return frozenset({'crates.io'})
    build = 'path'
    if 'git' in spec:
        build = 'git ' + str(spec['git']).rstrip('/').removesuffix('.git')
    return frozenset({build} | ({'published'} if 'version' in spec and not unpublished else set()))


def manifest_deps(text, path, member_dirs=frozenset(), crate_name=None, own=None, judging=None,
                  template=None, only_read=False, own_organizations=()):
    """{Dependency} from one manifest's dependency tables, or () when it parses to nothing.

    A path dependency that resolves to a directory in `member_dirs` is left out, and so is one a
    standing approval covers in an unpublished fuzz crate, whose crate under test is `crate_name`.
    With `own` an `OwnCrates`, a dependency on one of our own crates is left out too, as
    `own.approves` decides; a workspace member's path entry with a version is left out when
    `own.versioned_package` approves it. With `own` None nothing is approved, which is how the base
    graph is read: a package in the base counts as present from each source it is taken from. With
    `only_read`, an entry or a table that `SHAPES` does not list is left out, so nothing at the base
    rests on one."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        print(f'architect-label-rules: {path} does not parse: {e}', file=sys.stderr)
        return set()
    fuzz = unpublished_fuzz_crate(data, path)
    out = set()
    for table, node in dependency_tables(data, SHAPES['target'] if only_read else DEPENDENCY_KEYS):
        for name, spec in node.items():
            if only_read and unread_entry(name, spec, own_organizations, judging, template):
                continue
            package = spec.get('package') if isinstance(spec, dict) else None
            package = package if isinstance(package, str) else name
            if (isinstance(spec, dict) and isinstance(spec.get('path'), str) and 'git' not in spec
                    and ('version' not in spec or own is None
                         or (own.versioned_package(package)[0]
                             and not {'registry', 'registry-index'} & set(spec)))
                    and os.path.realpath(os.path.join(os.path.dirname(path), spec['path'])) in member_dirs):
                continue
            if fuzz and fuzz_approved(table, name, spec, path, crate_name):
                continue
            if isinstance(spec, str):
                req = spec
            else:
                req = str(spec.get('version', '*')) if isinstance(spec, dict) else '*'
            if own is not None and own.approves(spec, package):
                continue
            out.add(Dependency(name, req, package, dependency_sources(spec, fuzz)))
    return out


def new_dependencies(base, head):
    """The members of `head` with a source that `base` does not take their package from, sorted.

    Packages and sources are compared, not (key, requirement) pairs: a moved requirement or rev on a
    package the base already takes from there adds nothing to the graph."""
    present = {}
    for d in base:
        present.setdefault(d.package, set()).update(d.sources)
    return sorted((d for d in head if not d.sources <= present.get(d.package, set())), key=lambda d: d[:3])


def finding(path, dep):
    """One report line; a renamed dependency also names its package."""
    renamed = f' (package {dep.package})' if dep.package != dep.name else ''
    return f'dependency: {path}: {dep.name}{renamed} {dep.req}'


def changed_tomls(diff_text):
    """The b/ paths of *.toml files in a full-content diff, excluding Cargo.lock and the repository
    settings file."""
    out = []
    for line in diff_text.splitlines():
        if re.match(r'^\+\+\+ "b/.*\.toml"\t?$', line):
            raise ValueError(f'a manifest path git quotes, which this cannot read: {line!r}')
        m = re.match(r'^\+\+\+ b/(.+?)\t?$', line)
        if (m and m.group(1).endswith('.toml')
                and m.group(1) != repository_settings.SETTINGS_PATH
                and not m.group(1).endswith('Cargo.lock')):
            out.append(m.group(1))
    return sorted(set(out))


def settings_text(rev):
    """The text of the repository settings file at `rev`, or None when it is absent. A link or
    submodule at that path is refused, as the manifest check refuses one."""
    line = git('ls-tree', rev, '--', repository_settings.SETTINGS_PATH).rstrip('\n')
    if not line:
        return None
    mode, _, path = line.partition('\t')
    if mode.startswith('120000 '):
        raise ValueError(f'a settings file that is a link: {path!r}')
    if mode.startswith('160000 '):
        raise ValueError(f'a settings file that is a submodule: {path!r}')
    return git('show', f'{rev}:{repository_settings.SETTINGS_PATH}')


def settings_findings(base_text, head_text, settings, repo):
    """The findings for a change to `.github/repository-settings.toml`, from its base and head
    texts, the parsed template settings and the repository's full name."""
    prefix = f'settings: {repository_settings.SETTINGS_PATH}: '
    if base_text is None and head_text is None:
        return []
    if base_text is not None and head_text is None:
        return [prefix + 'the file is deleted']
    if base_text is None and head_text is not None:
        try:
            repository_settings.from_text(settings, repo, head_text)
        except repository_settings.Invalid as e:
            return [prefix + str(e)]
        return [prefix + 'the file is added for the first time']
    if base_text == head_text:
        return []
    try:
        base_data = repository_settings.parse(base_text)
        base = repository_settings.resolve(settings, repo, base_data)
    except repository_settings.Invalid as e:
        return [prefix + f'the base file is invalid, so the change cannot be compared: {e}']
    try:
        head_data = repository_settings.parse(head_text)
        head = repository_settings.resolve(settings, repo, head_data)
    except repository_settings.Invalid as e:
        return [prefix + str(e)]
    findings = []
    base_patterns = {entry['pattern'] for entry in base_data.get('actions_allowed', [])}
    head_patterns = {entry['pattern'] for entry in head_data.get('actions_allowed', [])}
    added = sorted(head_patterns - base_patterns)
    if added:
        shown = [json.dumps(p) if any(ord(c) < 32 or ord(c) == 127 for c in p) else p
                 for p in added]
        findings.append(prefix + f'actions_allowed adds {", ".join(shown)}')
    if base[0] != head[0] and not (base[0] == 'unpublished-crate'
                                   and head[0] == 'published-crate'):
        findings.append(prefix + f'profile changes from {base[0]} to {head[0]}')
    return findings


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout


def base_manifests(base_rev):
    out = {}
    files = git('ls-tree', '-r', '--name-only', base_rev).splitlines()
    for f in files:
        if os.path.basename(f) == 'Cargo.toml':
            out[f] = git('show', f'{base_rev}:{f}')
    return out


def run(base_rev, diff_text, judging, template, settings, repo, own_organizations,
        crates_io_owners=None, crates_io_owners_error=None, own_factory=None):
    notice = organization.mismatch_notice('architect-label-rules', judging, template)
    if notice:
        print(notice, file=sys.stderr)
    for entry in git('ls-tree', '-r', '-z', 'HEAD').split('\0'):
        mode, _, path = entry.partition('\t')
        if mode.startswith('120000 ') and os.path.basename(path) == 'Cargo.toml':
            raise ValueError(f'a manifest that is a link: {path!r}')
        if mode.startswith('160000 '):
            raise ValueError(f'a submodule, whose manifests this cannot read: {path!r}')
        if path.split('/')[0] == '.crate-workflows':
            raise ValueError(f'a path the checkout of the helpers replaces: {path!r}')
        if os.path.basename(path) == 'Cargo.toml' and open(path).read() != git('show', f'HEAD:{path}'):
            raise ValueError(f'a manifest whose working copy is not the committed text: {path!r}')
    base_text = settings_text(base_rev)
    head_text = settings_text('HEAD')
    if (base_text is not None or head_text is not None) and not (
            isinstance(repo, str) and repo.count('/') == 1 and all(repo.split('/'))):
        raise ValueError('a repository settings file is present and no repository name is known; '
                         'pass --repo OWNER/NAME or set GITHUB_REPOSITORY')
    found = settings_findings(base_text, head_text, settings, repo)
    changed = changed_tomls(diff_text)
    if not changed:
        return found
    own = (own_factory() if own_factory
           else own_crates.OwnCrates(judging, template, own_organizations, crates_io_owners,
                                     crates_io_owners_error))
    base = set()
    for path, text in base_manifests(base_rev).items():
        base |= manifest_deps(text, path, only_read=True, judging=judging, template=template,
                              own_organizations=own_organizations)
    reported = set()
    for path in changed:
        try:
            head = open(path).read()
        except FileNotFoundError:
            continue  # deleted in this diff; a deletion adds nothing to the graph
        if os.path.basename(path) == 'Cargo.toml':
            try:
                found.extend(unread_shapes(tomllib.loads(head), path, own_organizations,
                                           judging, template))
            except tomllib.TOMLDecodeError as e:
                found.append(f'shape: {path}: does not parse: {e}')
                continue
        crate_name = package_name(os.path.join(os.path.dirname(os.path.dirname(path)), 'Cargo.toml'))
        head_deps = manifest_deps(head, path, workspace_member_dirs(path), crate_name, own,
                                  judging, template, own_organizations=own_organizations)
        new = new_dependencies(base, head_deps)
        reported.update(d.package for d in new)
        found.extend(finding(path, d) for d in new)
    for package in sorted(reported & set(own.notes)):
        print(f'architect-label-rules: own crate {package}: {own.notes[package]}', file=sys.stderr)
    return found


QUESTIONS = {
    'dependency': 'A dependency is a decision, not a convenience. What does this one buy, what '
                  'does it cost the proof story, and is there prior art we should have taken '
                  'instead?',
    'shape': 'The dependency rule does not read this, so it judges nothing about it. What does it '
             'change about where a package comes from, and should `SHAPES` list it?',
    'settings': 'A repository settings file change is a decision about how this repository is '
                'configured. Why does the profile change, and what does the allowlist entry buy?',
}


def asks(report):
    out = []
    for line in report.splitlines():
        rule = line.split(':', 1)[0]
        out.append(f'- {QUESTIONS.get(rule, rule)} ({line})')
    return '\n'.join(out)


def selftest():
    ok = True
    settings = organization.read_settings()
    template = organization.template_from(settings)
    owner = 'example'

    def expect(label, got, want):
        nonlocal ok
        if isinstance(got, set) and all(isinstance(d, Dependency) for d in got):
            got = {(d.name, d.req) for d in got}  # the fixtures below name (key, requirement)
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    diff = '+++ b/Cargo.toml\n(some whole file)\n+++ b/Cargo.lock\n'
    expect('changed tomls', changed_tomls(diff), ['Cargo.toml'])
    expect('a path with a space is found', changed_tomls('+++ b/a dir/Cargo.toml\t\n'),
           ['a dir/Cargo.toml'])
    for label, header in (('a quoted path raises', '+++ "b/d\\303\\251/Cargo.toml"\n'),
                          ('a quoted path with a space raises',
                           '+++ "b/a d\\303\\251/Cargo.toml"\t\n')):
        try:
            got = changed_tomls(header)
        except ValueError:
            got = 'raised'
        expect(label, got, 'raised')
    deps = manifest_deps("""
[dependencies]
log = "0.4"
thing = { version = "1.2", features = ["x"] }

[dev-dependencies]
trybuild = "1"
""", 'Cargo.toml')
    expect('three deps, one per table', len(deps), 3)
    sibling = os.path.realpath('sibling')
    text = ('[dependencies]\nsibling = { path = "../sibling", version = "0.1" }\n'
            'vendored = { path = "../vendor/thing", version = "2" }\n')
    expect('a path dependency on a workspace member is not a new dependency',
           manifest_deps(text, 'c/Cargo.toml', {sibling}), {('vendored', '2')})
    expect('with no member known, a path dependency counts',
           manifest_deps(text, 'c/Cargo.toml'), {('sibling', '0.1'), ('vendored', '2')})
    expect('workspace table', len(manifest_deps('[workspace.dependencies]\nlog = "0.4"\n', 'w')), 1)
    expect('bad toml is empty, not a crash', manifest_deps('not [ toml', 'x'), set())

    fuzz_head = ('[package]\nname = "c-fuzz"\nversion = "0.0.0"\npublish = false\n\n'
                 '[package.metadata]\ncargo-fuzz = true\n\n')
    fuzz_deps = ('[dependencies]\nlibfuzzer-sys = "0.4"\n\n'
                 '[dependencies.c]\npath = ".."\n')
    expect('an unpublished fuzz crate: libfuzzer-sys 0.4 and the crate itself are approved',
           manifest_deps(fuzz_head + fuzz_deps, 'fuzz/Cargo.toml', crate_name='c'), set())
    expect('the approvals hold in a fuzz crate below the root',
           manifest_deps(fuzz_head + fuzz_deps, 'crates/c/fuzz/Cargo.toml', crate_name='c'), set())
    for req in ('0.4.7', '^0.4', '~0.4.1', '=0.4.9'):
        expect(f'libfuzzer-sys {req} is inside 0.4', manifest_deps(
            fuzz_head + f'[dependencies]\nlibfuzzer-sys = {{ version = "{req}" }}\n',
            'fuzz/Cargo.toml', crate_name='c'), set())
    for req in ('0.5', '*', '>=0.4', '0.4, <0.4.9', '0.40'):
        expect(f'libfuzzer-sys {req} fires', manifest_deps(
            fuzz_head + f'[dependencies]\nlibfuzzer-sys = "{req}"\n',
            'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', req)})
    expect('libfuzzer-sys from git fires', manifest_deps(
        fuzz_head + '[dependencies]\nlibfuzzer-sys = { git = "https://example.org/x", version = "0.4" }\n',
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4')})
    expect('a renamed libfuzzer-sys fires', manifest_deps(
        fuzz_head + '[dependencies]\nlibfuzzer-sys = { package = "other", version = "0.4" }\n',
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4')})
    expect('libfuzzer-sys as a dev-dependency fires', manifest_deps(
        fuzz_head + '[dev-dependencies]\nlibfuzzer-sys = "0.4"\n',
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4')})
    expect('any other dependency of a fuzz crate fires', manifest_deps(
        fuzz_head + fuzz_deps.replace('\n\n', '\narbitrary = "1"\n\n'), 'fuzz/Cargo.toml',
        crate_name='c'),
        {('arbitrary', '1')})
    expect('a path dependency to another directory fires', manifest_deps(
        fuzz_head + '[dependencies]\nc = { path = "../vendor/c" }\n',
        'fuzz/Cargo.toml', crate_name='c'), {('c', '*')})
    expect('a path dependency to .. under another name fires', manifest_deps(
        fuzz_head + fuzz_deps, 'fuzz/Cargo.toml', crate_name='d'),
        {('c', '*')})
    expect('a path dependency to .. with no crate known fires', manifest_deps(
        fuzz_head + fuzz_deps, 'fuzz/Cargo.toml'), {('c', '*')})
    expect('a path dependency to .. that also names git fires', manifest_deps(
        fuzz_head + '[dependencies]\nc = { path = "..", git = "https://example.org/c" }\n',
        'fuzz/Cargo.toml', crate_name='c'), {('c', '*')})
    published = fuzz_head.replace('publish = false', 'publish = true')
    expect('a published fuzz crate gets no approval',
           manifest_deps(published + fuzz_deps, 'fuzz/Cargo.toml', crate_name='c'),
           {('libfuzzer-sys', '0.4'), ('c', '*')})
    unset = fuzz_head.replace('publish = false\n', '')
    expect('a fuzz crate that does not set publish gets no approval',
           manifest_deps(unset + fuzz_deps, 'fuzz/Cargo.toml', crate_name='c'),
           {('libfuzzer-sys', '0.4'), ('c', '*')})
    expect('publish = [] is unpublished', manifest_deps(
        fuzz_head.replace('publish = false', 'publish = []') + fuzz_deps,
        'fuzz/Cargo.toml', crate_name='c'), set())
    expect('a fuzz/ crate without cargo-fuzz metadata gets no approval', manifest_deps(
        fuzz_head.replace('cargo-fuzz = true', 'other = true') + fuzz_deps,
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4'), ('c', '*')})
    expect('libfuzzer-sys in the crate\'s own manifest fires', manifest_deps(
        fuzz_head + fuzz_deps, 'Cargo.toml', crate_name='c'),
        {('libfuzzer-sys', '0.4'), ('c', '*')})
    expect('an unpublished crate outside fuzz/ gets no approval', manifest_deps(
        fuzz_head + fuzz_deps, 'tools/Cargo.toml', crate_name='c'),
        {('libfuzzer-sys', '0.4'), ('c', '*')})

    def new(base_text, head_text, path='Cargo.toml'):
        """The findings of `head_text` against a base graph of `base_text`, at one path."""
        head = manifest_deps(head_text, path)
        return [finding(path, d) for d in new_dependencies(manifest_deps(base_text, path), head)]

    # An existing git dependency moves to its pre-release tag, with a new rev and a new
    # requirement. The package was already in the graph, so nothing joins it.
    url = 'https://github.com/example/byte_glob'
    expect('a moved git rev and requirement on a present package is not new', new(
        f'[dependencies]\nbyte_glob = {{ version = "0.1.0", git = "{url}", '
        'rev = "a095cd860ae8b6aa678913bdd7b2b32db24cc596" }\n',
        f'[dependencies]\nbyte_glob = {{ version = "0.1.0-pre.1", git = "{url}", '
        'rev = "0df47609df2715101925de7d14537960e5fe1965" }\n'), [])
    expect('a moved version requirement on a present package is not new',
           new('[dependencies]\nlog = "0.4"\n', '[dependencies]\nlog = "0.4.22"\n'), [])

    unit_team = 'github:partsfoundry:crate-maintainers'
    unit_settings = {
        'example/byte_glob': 'profile = "unpublished-crate"\n',
        'example/page_tables': 'profile = "unpublished-crate"\n',
        'example/static_elf': 'profile = "published-crate"\n',
        'example/log': 'profile = "unpublished-crate"\n',
        'example/m': 'profile = "unpublished-crate"\n',
        'nifeos/moho_abi': 'profile = "unpublished-crate"\n',
        'partsfoundry/crate-workflows': 'profile = "not-rust"\n',
        'other/foreign': 'profile = "program"\n',
    }
    unit_crates = {
        'static_elf': (True, 'https://github.com/example/static_elf'),
        'log': (True, 'https://github.com/rust-lang/log'),
        'cfg-if': (True, 'https://github.com/rust-lang/cfg-if'),
    }
    unit_owners = {'static_elf': ['calef', unit_team]}

    def unit_own(judging=owner, own_organizations=('partsfoundry', 'nifeos'),
                 owners=('calef', unit_team), owners_error=None, settings=None,
                 crates=None, crate_owners=None):
        settings = unit_settings if settings is None else settings
        crates = unit_crates if crates is None else crates
        crate_owners = unit_owners if crate_owners is None else crate_owners

        def fetch_settings(repo):
            value = settings.get(repo)
            if value is None:
                raise repository_settings.Missing(f'{repo} has no settings file')
            if isinstance(value, Exception):
                raise value
            return value

        def fetch_crate(name):
            value = crates.get(name, (False, None))
            if isinstance(value, Exception):
                raise value
            return value

        def fetch_owners(name):
            value = crate_owners.get(name, [])
            if isinstance(value, Exception):
                raise value
            return value

        def fetch_repository(owner, name):
            return f'{owner}/{name}'

        return own_crates.OwnCrates(judging, template, own_organizations, owners, owners_error,
                                    fetch_settings=fetch_settings, fetch_crate=fetch_crate,
                                    fetch_owners=fetch_owners, fetch_repository=fetch_repository)

    # Every move of one package between two sources, at a base and a head that differ in nothing else.
    # `unmarked` and `marked` are names of ours; only a marked one is approved from crates.io.
    unmarked, marked = 'page_tables', 'static_elf'
    for name in ('log', unmarked, marked):
        ours = f'git = "https://github.com/example/{name}", rev = "a"'
        entries = {'plain': '"0.4"', 'table': '{ version = "0.4" }', 'path': '{ path = "v" }',
                   'path, version': '{ path = "v", version = "0.4" }',
                   'git': '{ git = "https://example.org/g", rev = "a" }',
                   'git, version': '{ git = "https://example.org/g", rev = "a", version = "0.4" }',
                   'ours': f'{{ {ours} }}', 'ours, version': f'{{ {ours}, version = "0.4" }}'}
        sources = {'plain': 'c', 'table': 'c', 'path': 'v', 'path, version': 'vp', 'git': 'g',
                   'git, version': 'gp', 'ours': 'o', 'ours, version': 'op'}
        approved = {'log': {'ours'}, unmarked: {'ours', 'ours, version'},
                    marked: {'ours', 'ours, version', 'plain', 'table'}}[name]
        for before, old in entries.items():
            for after, text in entries.items():
                want = after not in approved and not set(sources[after]) <= set(sources[before])
                expect(f'{name}: {before}, then {after}', bool(new_dependencies(
                    manifest_deps(f'[dependencies]\n{name} = {old}\n', 'Cargo.toml'),
                    manifest_deps(f'[dependencies]\n{name} = {text}\n', 'Cargo.toml', own=unit_own(),
                                  judging='example', template=template))), want)
    # A git entry with a version on a package crates.io has from another repository, or with a
    # stranger owner, is held; a path entry outside the workspace is held, with or without a version.
    expect('a git entry with a version on a third-party package is held', manifest_deps(
        '[dependencies]\nlog = { git = "https://github.com/example/log", rev = "a", '
        'version = "0.4" }\n', 'Cargo.toml', own=unit_own(), judging=owner,
        template=template), {('log', '0.4')})
    expect('a git entry with a version on a package with a stranger owner is held', manifest_deps(
        '[dependencies]\nstatic_elf = { git = "https://github.com/example/static_elf", '
        'rev = "a", version = "0.1" }\n', 'Cargo.toml',
        own=unit_own(crate_owners={'static_elf': ['calef', unit_team, 'someone']}),
        judging=owner, template=template), {('static_elf', '0.1')})
    expect('m by our git repository with a version is approved while crates.io has no m',
           manifest_deps('[dependencies]\nm = { git = "https://github.com/example/m", '
                         'rev = "a", version = "0.4" }\n', 'Cargo.toml', own=unit_own(),
                         judging=owner, template=template), set())
    expect('m by a path outside the workspace is held without a version', manifest_deps(
        '[dependencies]\nm = { path = "../vendor/m" }\n', 'Cargo.toml', own=unit_own(),
        judging=owner, template=template), {('m', '*')})
    expect('m by a path outside the workspace is held with a version', manifest_deps(
        '[dependencies]\nm = { path = "../vendor/m", version = "0.4" }\n', 'Cargo.toml',
        own=unit_own(), judging=owner, template=template), {('m', '0.4')})
    # The crates.io version beside a `path` in a fuzz crate answers for nothing, as the crate is never
    # published: it is no source there, and it makes none present for a crate that is published.
    plain, both = ('[dependencies]\nlog = { path = "v"%s }\n' % v for v in ('', ', version = "0.4"'))
    for label, base_text, head_text, path, want in (
            ('a fuzz crate that adds a version', fuzz_head + plain, fuzz_head + both, 'fuzz/Cargo.toml', False),
            ('a version that only the fuzz crate had', fuzz_head + both, both, 'Cargo.toml', True)):
        expect(label, bool(new_dependencies(manifest_deps(base_text, 'fuzz/Cargo.toml'),
                                            manifest_deps(head_text, path, own=unit_own(),
                                                          judging='example', template=template))), want)
    expect('a repository spelled with .git is the same source',
           new('[dependencies]\nlog = { git = "https://example.org/g", rev = "a" }\n',
               '[dependencies]\nlog = { git = "https://example.org/g.git/", rev = "b" }\n'), [])
    expect('a present package moving between tables is not new',
           new('[dev-dependencies]\nlog = "0.4"\n', '[dependencies]\nlog = "0.4"\n'), [])
    expect('a new key renaming a present package is not new',
           new('[dependencies]\nbyte_glob = "0.1"\n',
               '[dependencies]\nglob = { package = "byte_glob", version = "0.1.1" }\n'), [])
    expect('a package the base reaches under a renamed key is present',
           new('[dependencies]\nglob = { package = "byte_glob", version = "0.1" }\n',
               '[dependencies]\nbyte_glob = "0.1"\n'), [])
    expect('a package absent from the base is new',
           new('[dependencies]\nlog = "0.4"\n', '[dependencies]\nlog = "0.4"\nbyte_glob = "0.1"\n'),
           ['dependency: Cargo.toml: byte_glob 0.1'])
    expect('a present key renamed to an absent package is new',
           new('[dependencies]\nglob = "0.3"\n',
               '[dependencies]\nglob = { package = "byte_glob", version = "0.1" }\n'),
           ['dependency: Cargo.toml: glob (package byte_glob) 0.1'])
    expect('a package present only in another manifest of the base is not new',
           new_dependencies(manifest_deps('[dependencies]\nlog = "0.4"\n', 'a/Cargo.toml'),
                            manifest_deps('[dependencies]\nlog = "0.4.1"\n', 'b/Cargo.toml')), [])

    import organization_variables
    legacy_own_organizations = organization_variables.resolve(
        'partsfoundry', keys=('own_organizations',), environ={}).facts['own_organizations']

    def unread(text):
        return unread_shapes(tomllib.loads(text), 'Cargo.toml', legacy_own_organizations,
                             judging=owner, template=template)

    for spec in ('"0.4"', '{ version = "0.4" }', '{ path = "a" }', '{ path = "a", version = "0.4" }',
                 '{ git = "u", rev = "a" }', '{ git = "u", rev = "a", version = "0.4" }',
                 '{ git = "https://github.com/example/byte_glob", tag = "v1.0.0" }',
                 '{ git = "https://github.com/example/byte_glob", tag = "log-v1.0.0" }',
                 '{ git = "https://github.com/example/byte_glob", tag = "v0.1.0-pre.4", version = "0.4" }',
                 '{ package = "b", version = "0.4" }',
                 '{ version = "0.4", features = ["x"], default-features = false, optional = true }'):
        for table in ('dependencies', 'dev-dependencies', 'build-dependencies', 'workspace.dependencies',
                      "target.'cfg(unix)'.dependencies"):
            expect(f'[{table}] {spec} is read', unread(f'[{table}]\nlog = {spec}\n'), [])
    for spec, want in (
            ('true', 'the value is of type bool'),
            ('["0.4"]', 'the value is of type list'),
            ('{}', 'the source keys are []'),
            ('{ optional = true }', 'the source keys are []'),
            ('{ workspace = true }', 'the source keys are ["workspace"]'),
            ('{ workspace = true, version = "0.4" }', 'the source keys are ["version", "workspace"]'),
            ('{ git = "u" }', 'the source keys are ["git"]'),
            ('{ git = "u", rev = "a", tag = "v1.0.0" }', 'the source keys are ["git", "rev", "tag"]'),
            ('{ git = "u", rev = "a", tag = "v1.0.0", version = "0.4" }',
             'the source keys are ["git", "rev", "tag", "version"]'),
            ('{ git = "https://github.com/example/byte_glob", tag = "main" }', 'the tag "main" is not a release tag'),
            ('{ git = "https://github.com/example/byte_glob", tag = "wip-v1.0.0" }',
             'the tag "wip-v1.0.0" is not a release tag'),
            ('{ git = "https://github.com/other/log", tag = "v1.0.0" }',
             'a tag on a repository outside our organizations'),
            ('{ git = "u", branch = "a" }', 'the source keys are ["branch", "git"]'),
            ('{ git = "u", rev = "a", path = "a" }', 'the source keys are ["git", "path", "rev"]'),
            ('{ git = "u", rev = "a", package = "b" }', 'the source keys are ["git", "package", "rev"]'),
            ('{ path = "a", package = "b" }', 'the source keys are ["package", "path"]'),
            ('{ version = "0.4", registry = "r" }', 'the source keys are ["registry", "version"]'),
            ('{ version = "0.4", registry-index = "r" }',
             'the source keys are ["registry-index", "version"]'),
            ('{ version = "0.4", default_features = false }',
             'the source keys are ["default_features", "version"]'),
            ('{ version = "0.4", public = true }', 'the source keys are ["public", "version"]'),
            ('{ version = 4 }', 'the wrong type is given for ["version"]'),
            ('{ version = "0.4", features = "x", optional = "y" }',
             'the wrong type is given for ["features", "optional"]')):
        for table in ('dependencies', 'workspace.dependencies'):
            expect(f'[{table}] {spec} is not read', unread(f'[{table}]\nlog = {spec}\n'),
                   [f'shape: Cargo.toml: [{table}], entry "log": {want}'])
    expect('an entry under a target is named with it', unread("[target.'cfg(a)'.dependencies]\nlog = 1\n"),
           ['shape: Cargo.toml: [target."cfg(a)".dependencies], entry "log": the value is of type int'])
    example_tag = ('[dependencies]\nbyte_glob = { git = "https://github.com/example/byte_glob", '
                   'tag = "v0.1.0" }\n')
    expect('a tag pin on an own organization is read',
           unread_shapes(tomllib.loads(example_tag), 'Cargo.toml', ('example',), 'example', template),
           [])
    expect('a tag pin outside own organizations and the judging owner is a shape finding',
           unread_shapes(tomllib.loads(
               '[dependencies]\nbyte_glob = { git = "https://github.com/other/byte_glob", '
               'tag = "v0.1.0" }\n'), 'Cargo.toml', ('example',), 'example', template),
           ['shape: Cargo.toml: [dependencies], entry "byte_glob": a tag on a repository outside '
            'our organizations'])
    expect('a tag pin on a judging-organization repository is read through organization.owns',
           unread_shapes(tomllib.loads(
               '[dependencies]\nbyte_glob = { git = "https://github.com/example/byte_glob", '
               'tag = "v0.1.0" }\n'), 'Cargo.toml', (), 'example', template), [])
    for key in ('patch', 'replace', 'dev_dependencies', 'build_dependencies', 'project', 'badges', 'x'):
        expect(f'[{key}] is not read', unread(f'[{key}]\n'),
               [f'shape: Cargo.toml: the manifest: the key "{key}"'])
    for text, want in (
            ('[workspace.x]\n', '[workspace]: the key "x"'),
            ('[target.a.dev_dependencies]\n', '[target."a"]: the key "dev_dependencies"'),
            ('workspace = 1\n', '[workspace]: not a table'),
            ('target = 1\n', '[target]: not a table'),
            ('[target]\na = 1\n', '[target."a"]: not a table'),
            ('dependencies = 1\n', '[dependencies]: not a table'),
            ('[workspace]\ndependencies = 1\n', '[workspace.dependencies]: not a table')):
        expect(f'{text!r} is not read', unread(text), [f'shape: Cargo.toml: {want}'])
    expect('a finding stays on one line', unread('[dependencies]\n"a\\nb" = 1\n'),
           ['shape: Cargo.toml: [dependencies], entry "a\\nb": the value is of type int'])

    unix = "target.'cfg(unix)'"
    for table in (f'{unix}.dependencies', f'{unix}.dev-dependencies', f'{unix}.build-dependencies',
                  f'{unix}.dev_dependencies', f'{unix}.build_dependencies',
                  'target.x86_64-unknown-none.dependencies',
                  'target.x86_64-unknown-none.dev-dependencies',
                  'dev_dependencies', 'build_dependencies'):
        expect(f'a dependency in [{table}] is read', new('', f'[{table}]\nlog = "0.4"\n'),
               ['dependency: Cargo.toml: log 0.4'])
    expect('a package the base has only under a target is present',
           new(f'[{unix}.dependencies]\nlog = "0.4"\n', '[dependencies]\nlog = "0.4"\n'), [])
    for odd in ('target = "x"\n', '[target]\nfoo = 3\n', f'[{unix}]\ndependencies = "x"\n',
                'workspace = 1\n', '[workspace]\ndependencies = 2\n'):
        expect(f'an odd shape reads as no table: {odd!r}', manifest_deps(odd, 'Cargo.toml'), set())
    expect('a dependency that is neither a string nor a table still counts',
           new('', '[dependencies]\nlog = true\n'), ['dependency: Cargo.toml: log *'])
    expect('the crate under test under a target of a fuzz crate fires', manifest_deps(
        fuzz_head + f'[{unix}.dependencies]\nc = {{ path = ".." }}\n',
        'fuzz/Cargo.toml', crate_name='c'), {('c', '*')})
    expect('libfuzzer-sys in [dev_dependencies] of a fuzz crate fires', manifest_deps(
        fuzz_head + '[dev_dependencies]\nlibfuzzer-sys = "0.4"\n',
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4')})
    expect('libfuzzer-sys under a target of a fuzz crate fires', manifest_deps(
        fuzz_head + "[target.'cfg(unix)'.dependencies]\nlibfuzzer-sys = \"0.4\"\n",
        'fuzz/Cargo.toml', crate_name='c'), {('libfuzzer-sys', '0.4')})

    # The organizations' own crates (partsfoundry/subtree_scope#12 was held for moho_abi).
    own = unit_own()
    git_own = 'https://github.com/example/byte_glob'
    for label, text in (
            ('a git dependency on an example repository', f'byte_glob = {{ git = "{git_own}", rev = "a" }}'),
            ('the same with a .git suffix and a tag', f'byte_glob = {{ git = "{git_own}.git", tag = "v1" }}'),
            ('a tag pin on an example repository',
             f'byte_glob = {{ git = "{git_own}", tag = "v0.1.0" }}'),
            ('a tag pin with a version on an example repository',
             f'byte_glob = {{ git = "{git_own}", tag = "v0.1.0", version = "0.1" }}'),
            ('a git dependency under another key', f'b = {{ git = "{git_own}", branch = "main" }}'),
            ('a git dependency on nifeos/moho_abi',
             'moho_abi = { git = "https://github.com/nifeos/moho_abi", version = "0.1.0-pre.1" }'),
            ('a crates.io requirement for an own published crate', 'static_elf = "0.1.0-pre.1"'),
            ('an own published crate with features', 'static_elf = { version = "0.1", features = ["x"] }'),
            ('an own published crate renamed from a key', 'm = { package = "static_elf", version = "0.1" }')):
        expect(f'{label} passes', manifest_deps(f'[dependencies]\n{text}\n', 'Cargo.toml', own=own, judging=owner, template=template), set())
    expect('a plain crates.io requirement on an unpublished own crate is held', manifest_deps(
        '[dependencies]\nmoho_abi = "0.1.0-pre.1"\n', 'Cargo.toml', own=unit_own(),
        judging=owner, template=template), {('moho_abi', '0.1.0-pre.1')})
    expect('an own crate in a dev-dependency table passes', manifest_deps(
        '[dev-dependencies]\nstatic_elf = "0.1"\n', 'Cargo.toml', own=own, judging=owner, template=template), set())
    expect('an own crate in the workspace table passes', manifest_deps(
        '[workspace.dependencies]\nstatic_elf = "0.1"\n', 'Cargo.toml', own=own, judging=owner, template=template), set())
    # A published crate of ours is approved from crates.io and from our repository, so a move between
    # the two is not new.
    git_static_elf = 'https://github.com/example/static_elf'
    expect('an own crate moving from git to crates.io is not new', [
        finding('Cargo.toml', d) for d in new_dependencies(
            manifest_deps(f'[dependencies]\nstatic_elf = {{ git = "{git_static_elf}", rev = "a" }}\n', 'Cargo.toml'),
            manifest_deps('[dependencies]\nstatic_elf = "0.1"\n', 'Cargo.toml', own=own, judging=owner, template=template))], [])
    expect('an own crate moving from crates.io to git is not new', [
        finding('Cargo.toml', d) for d in new_dependencies(
            manifest_deps('[dependencies]\nstatic_elf = "0.1"\n', 'Cargo.toml'),
            manifest_deps(f'[dependencies]\nstatic_elf = {{ git = "{git_static_elf}", rev = "a" }}\n', 'Cargo.toml', own=own, judging=owner, template=template))], [])
    held = {('byte_glob', '0.1')}
    for label, text, want in (
            ('a third-party crate still holds', 'log = "0.4"', {('log', '0.4')}),
            ('a third-party git dependency still holds',
             'log = { git = "https://github.com/example/log", version = "0.4" }', {('log', '0.4')}),
            ('a third-party git dependency on a tag still holds',
             'log = { git = "https://github.com/example/log", tag = "v0.4.0", version = "0.4" }',
             {('log', '0.4')}),
            ('a crates.io crate that only resembles an own name holds', 'moho_abi2 = "0.1"', {('moho_abi2', '0.1')}),
            ('a crate named like an own one with a hyphen holds', 'moho-abi = "0.1"', {('moho-abi', '0.1')}),
            ('a look-alike organization holds',
             'byte_glob = { git = "https://github.com/example-fork/byte_glob", version = "0.1" }', held),
            ('a look-alike organization prefix holds',
             'byte_glob = { git = "https://github.com/examplex/byte_glob", version = "0.1" }', held),
            ('another nifeos repository holds',
             'byte_glob = { git = "https://github.com/nifeos/nife", version = "0.1" }', held),
            ('a look-alike moho_abi repository holds',
             'byte_glob = { git = "https://github.com/nifeos/' 'moho_abi_fork", version = "0.1" }', held),
            ('a host that only ends like github holds',
             'byte_glob = { git = "https://evil.example/https://github.com/example/byte_glob", version = "0.1" }', held),
            ('an own name from another registry holds',
             'byte_glob = { version = "0.1", registry = "other" }', held),
            ('an own name by path holds', 'byte_glob = { version = "0.1", path = "../vendor/byte_glob" }', held),
            ('a third-party package renamed to an own key holds',
             'byte_glob = { package = "log", version = "0.4" }', {('byte_glob', '0.4')})):
        expect(label, manifest_deps(f'[dependencies]\n{text}\n', 'Cargo.toml', own=own, judging=owner, template=template), want)
    missing_own = unit_own(settings={})
    expect('a dependency whose settings file is missing holds', manifest_deps(
        f'[dependencies]\nbyte_glob = {{ git = "{git_own}", rev = "a" }}\n', 'Cargo.toml',
        own=missing_own, judging=owner, template=template), {('byte_glob', '*')})
    expect('and the missing answer leaves a note',
           missing_own.notes.get('byte_glob', '').startswith('cannot read its settings file:'), True)
    expect('without the check an own name from crates.io holds', manifest_deps(
        '[dependencies]\nmoho_abi = "0.1"\n', 'Cargo.toml'), {('moho_abi', '0.1')})
    # A repository in another organization judges its own git dependencies as ours, and the
    # template organization's as third-party, without changing a helper.
    adopter = unit_own(judging='example', own_organizations=('example',))
    expect('the adopter approves its own organization repository',
           manifest_deps('[dependencies]\nbyte_glob = { git = "https://github.com/example/byte_glob", '
                         'version = "0.1" }\n', 'Cargo.toml', own=adopter, judging='example',
                         template=template), set())
    expect('the adopter treats the template organization as third-party',
           manifest_deps('[dependencies]\nbyte_glob = { git = "https://github.com/partsfoundry/crate-workflows-test", '
                         'version = "0.1" }\n', 'Cargo.toml', own=adopter, judging='example',
                         template=template), {('byte_glob', '0.1')})
    # A workspace member's path entry with a version asks crates.io; a failed lookup holds it.
    import settings_homepage
    member = os.path.realpath('member')
    broken_own = unit_own(crates={'m': settings_homepage.LookupUnavailable('HTTP 500')})
    expect('a path member whose crates.io lookup fails is held', manifest_deps(
        '[dependencies]\nm = { path = "../member", version = "0.4" }\n', 'c/Cargo.toml',
        {member}, own=broken_own, judging=owner, template=template), {('m', '0.4')})
    expect('and the member is named in the notes', broken_own.notes.get('m', ''),
           'crates.io could not answer about m: HTTP 500')

    report = 'dependency: Cargo.toml: log 0.4'
    expect('ask names the rule', asks(report).startswith('- A dependency is a decision'), True)
    expect('ask names the settings rule',
           asks('settings: .github/repository-settings.toml: the file is deleted').startswith(
               '- A repository settings file change'), True)

    expect('changed tomls excludes the repository settings file', changed_tomls(
        '+++ b/.github/repository-settings.toml\n+++ b/Cargo.toml\n+++ b/other/other.toml\n'),
        ['Cargo.toml', 'other/other.toml'])

    settings_fixture = {
        'metadata': {'topics': ['rust']},
        'actions': {'patterns_allowed': ['shared/.github/workflows/*@*']},
        'environment': {'name': 'crates-io', 'reviewers': ['someone']},
        'profiles': {
            'published-crate': {},
            'unpublished-crate': {'environment': None},
            'program': {'environment': None, 'declined': {'rulesets': 'own'}},
            'not-rust': {'declined': {'rulesets': 'own'}},
        },
    }
    prefix = f'settings: {repository_settings.SETTINGS_PATH}: '
    published_text = 'profile = "published-crate"\n'
    expect('no settings file is no finding',
           settings_findings(None, None, settings_fixture, 'example/crate'), [])
    expect('a deleted settings file is a finding',
           settings_findings(published_text, None, settings_fixture, 'example/crate'),
           [prefix + 'the file is deleted'])
    expect('a first settings file is a finding',
           settings_findings(None, published_text, settings_fixture, 'example/crate'),
           [prefix + 'the file is added for the first time'])
    expect('an invalid first settings file names the refusal',
           settings_findings(None, 'profile = "mystery"\n', settings_fixture, 'example/crate'),
           [prefix + "the file names profile 'mystery', which `profiles` does not hold; it holds "
                     'not-rust, program, published-crate, unpublished-crate'])
    expect('unpublished-crate to published-crate is no finding',
           settings_findings('profile = "unpublished-crate"\n', published_text, settings_fixture,
                             'example/unpublished'), [])
    expect('unpublished-crate to not-rust is a finding',
           settings_findings('profile = "unpublished-crate"\n', 'profile = "not-rust"\n',
                             settings_fixture, 'example/unpublished'),
           [prefix + 'profile changes from unpublished-crate to not-rust'])
    expect('program to published-crate is a finding',
           settings_findings('profile = "program"\n', 'profile = "published-crate"\n',
                             settings_fixture, 'example/program'),
           [prefix + 'profile changes from program to published-crate'])
    for head_profile in ('unpublished-crate', 'not-rust', 'program'):
        expect(f'published-crate to {head_profile} is a finding',
               settings_findings(published_text, f'profile = "{head_profile}"\n', settings_fixture,
                                 'example/crate'),
               [prefix + f'profile changes from published-crate to {head_profile}'])
    actions_base = ('profile = "published-crate"\n[[actions_allowed]]\n'
                    'pattern = "owner/existing@*"\nreason = "existing"\n')
    actions_head = actions_base + (
        '[[actions_allowed]]\npattern = "z/action@*"\nreason = "z"\n'
        '[[actions_allowed]]\npattern = "a/action@*"\nreason = "a"\n')
    expect('an added actions_allowed pattern is a finding, sorted',
           settings_findings(actions_base, actions_head, settings_fixture, 'example/crate'),
           [prefix + 'actions_allowed adds a/action@*, z/action@*'])
    control_head = (published_text + '[[actions_allowed]]\n'
                    'pattern = "bad\\n\\nany text"\nreason = "x"\n')
    expect('an added pattern with a control character is quoted',
           settings_findings(published_text, control_head, settings_fixture, 'example/crate'),
           [prefix + 'actions_allowed adds ' + json.dumps('bad\n\nany text')])
    two_patterns = ('profile = "published-crate"\n[[actions_allowed]]\n'
                    'pattern = "one/action@*"\nreason = "one"\n[[actions_allowed]]\n'
                    'pattern = "two/action@*"\nreason = "two"\n')
    removed_reason = ('profile = "published-crate"\n[[actions_allowed]]\n'
                      'pattern = "one/action@*"\nreason = "changed"\n')
    expect('a removed pattern and a changed reason are no finding',
           settings_findings(two_patterns, removed_reason, settings_fixture, 'example/crate'), [])
    changed_fields = (published_text + 'description = "A crate with its own words"\n'
                      'topics = ["embedded", "usb"]\nsite = "https://crate.example"\n')
    expect('changed description, topics and site are no finding',
           settings_findings(published_text, changed_fields, settings_fixture, 'example/crate'), [])
    got = settings_findings(published_text, 'profile = [', settings_fixture, 'example/crate')
    expect('a malformed head file is a finding',
           (len(got), got[0].startswith(prefix + 'invalid TOML:') if got else False), (1, True))
    got = settings_findings(None, 'profile = [', settings_fixture, 'example/crate')
    expect('a malformed first file is a finding',
           (len(got), got[0].startswith(prefix + 'invalid TOML:') if got else False), (1, True))
    expect('an unchanged invalid file is no finding',
           settings_findings('profile = [', 'profile = [', settings_fixture, 'example/crate'), [])
    got = settings_findings('profile = [', published_text, settings_fixture, 'example/crate')
    expect('a repaired invalid file is a finding',
           (len(got), got[0].startswith(prefix + 'the base file is invalid, so the change cannot '
                                                  'be compared: invalid TOML:') if got else False),
           (1, True))

    # Owner precedence and the mismatch notice through the command line over a scratch repository.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        def git(*args):
            subprocess.run(['git', '-C', d, *args], check=True, capture_output=True, text=True)
        git('init', '-q')
        git('config', 'user.email', 'selftest@example.invalid')
        git('config', 'user.name', 'selftest')
        # The command-line cases stay offline: a gh stub answers the dependency repositories'
        # settings files, and a sitecustomize stub answers crates.io.
        stub = os.path.join(d, '.stub')
        os.mkdir(stub)
        gh_stub = os.path.join(stub, 'gh')
        with open(gh_stub, 'w') as f:
            f.write('''#!/bin/sh
case "$2" in
  -H)
    case "$4" in
      repos/example/byte_glob/contents/.github/repository-settings.toml) printf 'profile = "unpublished-crate"\\n' ;;
      repos/example/static_elf/contents/.github/repository-settings.toml) printf 'profile = "published-crate"\\n' ;;
      repos/partsfoundry/crate-workflows/contents/.github/repository-settings.toml) printf 'profile = "not-rust"\\n' ;;
      repos/partsfoundry/crate-workflows-test/contents/.github/repository-settings.toml) printf 'profile = "unpublished-crate"\\n' ;;
      repos/other/foreign/contents/.github/repository-settings.toml) printf 'profile = "program"\\n' ;;
      *) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
    esac ;;
  repos/example/byte_glob) printf 'example/byte_glob\\n' ;;
  repos/example/static_elf) printf 'example/static_elf\\n' ;;
  repos/partsfoundry/crate-workflows) printf 'partsfoundry/crate-workflows\\n' ;;
  repos/partsfoundry/crate-workflows-test) printf 'partsfoundry/crate-workflows-test\\n' ;;
  repos/other/foreign) printf 'other/foreign\\n' ;;
  *) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
esac
''')
        os.chmod(gh_stub, 0o755)
        with open(os.path.join(stub, 'sitecustomize.py'), 'w') as f:
            f.write('''import io
import json
import urllib.error
import urllib.request

CRATES = {
    'static_elf': ('https://github.com/example/static_elf',
                   ['calef', 'github:partsfoundry:crate-maintainers']),
    'log': ('https://github.com/rust-lang/log', []),
    'cfg-if': ('https://github.com/rust-lang/cfg-if', []),
}
_original = urllib.request.urlopen


def urlopen(request, *args, **kwargs):
    url = request.full_url if hasattr(request, 'full_url') else str(request)
    prefix = 'https://crates.io/api/v1/crates/'
    if not url.startswith(prefix):
        return _original(request, *args, **kwargs)
    rest = url[len(prefix):]
    if rest.endswith('/owners'):
        name = rest[:-len('/owners')]
        if name in CRATES:
            return io.BytesIO(json.dumps(
                {'users': [{'login': login} for login in CRATES[name][1]]}).encode())
        raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
    if rest in CRATES:
        return io.BytesIO(json.dumps(
            {'crate': {'repository': CRATES[rest][0]}}).encode())
    raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)


urllib.request.urlopen = urlopen
''')
        base_manifest = ('[package]\nname = "x"\nversion = "0.1.0"\n\n'
                         '[dependencies]\nlog = "0.4"\n')
        with open(os.path.join(d, 'Cargo.toml'), 'w') as f:
            f.write(base_manifest)
        git('add', 'Cargo.toml')
        git('commit', '-qm', 'base')
        script = os.path.abspath(__file__)

        def head():
            return subprocess.run(['git', '-C', d, 'rev-parse', 'HEAD'],
                                  check=True, capture_output=True, text=True).stdout.strip()

        base = head()

        def cli(head_manifest, *args, env_extra=None):
            with open(os.path.join(d, 'Cargo.toml'), 'w') as f:
                f.write(head_manifest)
            git('add', 'Cargo.toml')
            git('commit', '-q', '--allow-empty', '-m', 'head')
            return judge(base, *args, env_extra=env_extra)

        def judge(base_rev, *args, env_extra=None):
            diff = subprocess.run(
                ['git', '-C', d, 'diff', '--unified=1000000', base_rev, 'HEAD'],
                check=True, capture_output=True, text=True).stdout
            env = {k: v for k, v in os.environ.items()
                   if k != 'GITHUB_REPOSITORY' and k != 'HEAD_FROM_FORK'
                   and not k.startswith('CRATE_WORKFLOWS_')}
            env.update(env_extra or {})
            env['PATH'] = stub + os.pathsep + env.get('PATH', '')
            env['PYTHONPATH'] = stub + (os.pathsep + env['PYTHONPATH']
                                        if env.get('PYTHONPATH') else '')
            return subprocess.run([sys.executable, script, '--base-rev', base_rev, *args], cwd=d,
                                  input=diff, capture_output=True, text=True, env=env)

        notice = ('this repository is owned by example, and template.organization names '
                  'partsfoundry: judging for example')
        fork_line = ('architect-label-rules: organization variables are not available for this fork '
                     'pull request; judging with empty own organizations')
        example_head = (base_manifest +
                        'byte_glob = { git = "https://github.com/example/byte_glob", rev = "a", version = "0.1" }\n')
        r = cli(example_head, '--owner', 'example',
                env_extra={'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'example'})
        expect('--owner example approves its own repository', (r.returncode, r.stdout), (1, ''))
        expect('--owner example prints the mismatch notice once', r.stderr.count(notice), 1)
        r = cli(example_head, '--owner', 'example',
                env_extra={'GITHUB_REPOSITORY': 'partsfoundry/crate-workflows-test',
                           'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'example'})
        expect('--owner wins over GITHUB_REPOSITORY', (r.returncode, r.stderr.count(notice)),
               (1, 1))
        r = cli(example_head, env_extra={'GITHUB_REPOSITORY': 'example/other',
                                         'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'example'})
        expect('GITHUB_REPOSITORY example approves its own repository',
               (r.returncode, r.stdout), (1, ''))
        expect('GITHUB_REPOSITORY example prints the mismatch notice once',
               r.stderr.count(notice), 1)
        parts_head = (base_manifest +
                      'byte_glob = { git = "https://github.com/partsfoundry/crate-workflows-test", rev = "a", version = "0.1" }\n')
        r = cli(parts_head, '--owner', 'example',
                env_extra={'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'example'})
        expect('--owner example fires on a template-organization repository',
               (r.returncode, 'dependency: Cargo.toml: byte_glob 0.1' in r.stdout), (0, True))
        expect('the firing case still prints the mismatch notice once', r.stderr.count(notice), 1)
        r = cli(example_head, env_extra={'GITHUB_REPOSITORY': 'partsfoundry/crate-workflows-test'})
        expect('GITHUB_REPOSITORY partsfoundry fires on an example repository',
               (r.returncode, 'dependency: Cargo.toml: byte_glob 0.1' in r.stdout), (0, True))
        expect('a matching owner prints no mismatch notice', r.stderr, '')
        # An organization the legacy settings do not name must set the variable.
        r = cli(example_head, '--owner', 'example')
        expect('--owner example without the variable exits 2', (r.returncode, r.stdout), (2, ''))
        expect('--owner example without the variable names it and the docs page', (
            'CRATE_WORKFLOWS_OWN_ORGANIZATIONS is not set for organization example' in r.stderr,
            'docs/organization-variables.md' in r.stderr), (True, True))
        r = cli(example_head, '--owner', 'example',
                env_extra={'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': '-bad',
                           'HEAD_FROM_FORK': 'true'})
        expect('a malformed variable on a fork still exits 2', (
            r.returncode, r.stdout, 'malformed' in r.stderr,
            'docs/organization-variables.md' in r.stderr), (2, '', True, True))
        fork_env = {'HEAD_FROM_FORK': 'true'}
        fork_tag = (base_manifest +
                    'byte_glob = { git = "https://github.com/example/byte_glob", tag = "v0.1.0" }\n')
        r = cli(fork_tag, '--owner', 'example', env_extra=fork_env)
        expect('a fork pull request without the variable reads an example tag pin',
               (r.returncode, r.stdout), (1, ''))
        expect('the fork fallback line is printed once for the example tag pin',
               r.stderr.count(fork_line), 1)
        template_tag = (base_manifest +
                        'crate_workflows = { git = "https://github.com/partsfoundry/crate-workflows", '
                        'tag = "v0.1.0" }\n')
        r = cli(template_tag, '--owner', 'example', env_extra=fork_env)
        expect('a fork pull request without the variable holds a template.repository tag pin',
               (r.returncode, r.stdout), (0, 'dependency: Cargo.toml: crate_workflows *\n'))
        expect('the fork fallback line is printed once for the template.repository tag pin',
               r.stderr.count(fork_line), 1)
        expect('a new held own-organization dependency prints one note',
               r.stderr.count("architect-label-rules: own crate crate_workflows: profile is "
                              "'not-rust', not a crate profile"), 1)
        foreign_fork = (base_manifest +
                        'foreign = { git = "https://github.com/other/foreign", tag = "v0.4.0", '
                        'version = "0.4" }\n')
        r = cli(foreign_fork, '--owner', 'example', env_extra=fork_env)
        expect('a fork pull request without the variable holds a foreign tag pin', (
            r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: [dependencies], entry "foreign": a tag on a repository outside '
               'our organizations\ndependency: Cargo.toml: foreign 0.4\n'))
        expect('the fork fallback line is printed once for the foreign tag pin',
               r.stderr.count(fork_line), 1)
        # A tag pin on an organization named in the variable is read, so the dependency rule judges
        # it; dropping the variable would turn the pin into a shape finding too.
        own_env = {'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'example,other'}
        pin_manifest = (base_manifest +
                        'foreign = { git = "https://github.com/other/foreign", tag = "v0.4.0" }\n')
        r = cli(pin_manifest, '--owner', 'example', env_extra=own_env)
        expect('a new tag pin on an own organization is held only as a dependency',
               (r.returncode, r.stdout), (0, 'dependency: Cargo.toml: foreign *\n'))
        expect('a new tag pin on a non-crate profile prints one note',
               r.stderr.count("architect-label-rules: own crate foreign: profile is 'program', "
                              "not a crate profile"), 1)
        pin_rev = head()
        with open(os.path.join(d, 'Cargo.toml'), 'w') as f:
            f.write(pin_manifest.replace('log = "0.4"', 'log = "0.4.1"'))
        git('add', 'Cargo.toml')
        git('commit', '-q', '-m', 'change another entry beside the pin')
        r = judge(pin_rev, '--owner', 'example', env_extra=own_env)
        expect('an own-organization tag pin already in the base stays read',
               (r.returncode, r.stdout), (1, ''))
        expect('a dependency already in the base prints no note',
               'own crate' not in r.stderr, True)
        # A crash while resolving the variable goes to a person as exit 3, never as nothing fired.
        crash_settings = json.loads(json.dumps(organization.read_settings(organization.SETTINGS)))
        crash_settings['owners']['nifeos']['rulesets'][0]['name'] = 'a ruleset the settings lack'
        crash_settings_path = os.path.join(d, 'crash-settings.json')
        with open(crash_settings_path, 'w') as f:
            json.dump(crash_settings, f)
        r = cli(base_manifest, '--owner', 'nifeos', '--settings', crash_settings_path)
        expect('a crash while resolving the variable exits 3', (r.returncode, r.stdout), (3, ''))
        own_git = 'https://github.com/partsfoundry/crate-workflows-test'
        cli(base_manifest +
            f'byte_glob = {{ git = "{own_git}", rev = "a", version = "0.1" }}\n',
            '--owner', 'partsfoundry')
        rev_pin = head()
        with open(os.path.join(d, 'Cargo.toml'), 'w') as f:
            f.write(base_manifest +
                    f'byte_glob = {{ git = "{own_git}", tag = "v0.1.0", version = "0.1" }}\n')
        with open(os.path.join(d, 'Cargo.lock'), 'w') as f:
            f.write('[package]\nname = "byte_glob"\nversion = "0.1.0"\n'
                    'source = "git+https://github.com/partsfoundry/crate-workflows-test?tag=v0.1.0#'
                    '0123456789abcdef0123456789abcdef01234567"\n')
        git('add', 'Cargo.toml', 'Cargo.lock')
        git('commit', '-q', '-m', 'release-tag pin')
        r = judge(rev_pin, '--owner', 'partsfoundry')
        expect('a rev-to-release-tag move with a ?tag= lock source is no finding',
               (r.returncode, r.stdout), (1, ''))
        tag_pin = head()
        cli(base_manifest +
            f'byte_glob = {{ git = "{own_git}", tag = "v0.2.0", version = "0.2" }}\n',
            '--owner', 'partsfoundry')
        r = judge(tag_pin, '--owner', 'partsfoundry')
        expect('a move to a newer release tag is no finding', (r.returncode, r.stdout),
               (1, ''))
        cli(base_manifest + f'byte_glob = {{ git = "{own_git}", rev = "a" }}\n',
            '--owner', 'partsfoundry')
        rev_without_version = head()
        cli(base_manifest + f'byte_glob = {{ git = "{own_git}", tag = "v0.1.0" }}\n',
            '--owner', 'partsfoundry')
        r = judge(rev_without_version, '--owner', 'partsfoundry')
        expect('a rev-to-release-tag move without a version is no finding',
               (r.returncode, r.stdout), (1, ''))
        r = cli(base_manifest +
                f'byte_glob = {{ git = "{own_git}", branch = "main", version = "0.1" }}\n',
                '--owner', 'partsfoundry')
        expect('a branch pin is held as a shape', (r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: [dependencies], entry "byte_glob": the source keys are '
               '["branch", "git", "version"]\n'))
        r = cli(base_manifest +
                f'byte_glob = {{ git = "{own_git}", rev = "a", tag = "v0.1.0", version = "0.1" }}\n',
                '--owner', 'partsfoundry')
        expect('a pin naming both rev and tag is held as a shape', (r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: [dependencies], entry "byte_glob": the source keys are '
               '["git", "rev", "tag", "version"]\n'))
        r = cli(base_manifest +
                'foreign = { git = "https://github.com/example/foreign", tag = "v0.4.0", '
                'version = "0.4" }\n', '--owner', 'partsfoundry')
        expect('a foreign release-tag pin is held as a dependency', (r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: [dependencies], entry "foreign": a tag on a repository outside our '
               'organizations\ndependency: Cargo.toml: foreign 0.4\n'))

        # A manifest the engine cannot parse was not judged, and the finding says so.
        for label, text in (('an inline table over several lines',
                             base_manifest + 'byte_glob = {\n  version = "0.1"\n}\n'),
                            ('a byte order mark', '\ufeff' + base_manifest)):
            r = cli(text)
            expect(f'{label} is a finding', (r.returncode, r.stdout.count('\n'), r.stdout.startswith(
                'shape: Cargo.toml: does not parse: ')), (0, 1, True))
        os.mkdir(os.path.join(d, 'sub'))
        os.symlink('../Cargo.toml', os.path.join(d, 'sub', 'Cargo.toml'))
        git('add', 'sub/Cargo.toml')
        git('commit', '-qm', 'link')
        r = cli(base_manifest)
        expect('a manifest that is a link exits 3', (r.returncode, r.stdout), (3, ''))
        git('rm', '-q', 'sub/Cargo.toml')
        git('commit', '-qm', 'no link')

        # A manifest that a checkout would change is not judged.
        def restore():
            os.remove(os.path.join(d, 'Cargo.toml'))
            git('checkout', '--', 'Cargo.toml')

        for attribute, line in (('ident', '# $Id$'), ('working-tree-encoding=SJIS', '# 5 \u00a5')):
            r = cli(base_manifest + line + '\n')
            expect(f'a comment line for {attribute} passes', (r.returncode, r.stdout), (1, ''))
            before = head()
            with open(os.path.join(d, '.gitattributes'), 'w') as f:
                f.write(f'Cargo.toml {attribute}\n')
            git('add', '.gitattributes')
            git('commit', '-qm', 'attributes')
            restore()
            r = judge(before)
            expect(f'a working copy changed by {attribute} exits 3', (r.returncode, r.stdout),
                   (3, ''))
            git('rm', '-q', '.gitattributes')
            git('commit', '-qm', 'no attributes')
            restore()

        # A package from our own tree or repository says nothing of the one crates.io has.
        os.makedirs(os.path.join(d, 'm', 'src'))
        for path, text in (('m/src/lib.rs', ''),
                           ('m/Cargo.toml', '[package]\nname = "m"\nversion = "0.4.0"\n'),
                           ('src/lib.rs', '')):
            os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
            with open(os.path.join(d, path), 'w') as f:
                f.write(text)
        git('add', 'm', 'src')
        git('commit', '-qm', 'a member')
        ours = 'git = "https://github.com/partsfoundry/crate-workflows-test", rev = "a"'
        for near in ('path = "m"', ours):
            tail = '\n[workspace]\nmembers = ["m"]\n'
            for version, want in (('', (1, '')), (', version = "0.4"', (1, ''))):
                r = cli(f'{base_manifest}m = {{ {near}{version} }}\n{tail}', '--owner', 'partsfoundry')
                expect(f'm by {near}{version}', (r.returncode, r.stdout), want)
            cli(f'{base_manifest}m = {{ {near} }}\n{tail}', '--owner', 'partsfoundry')
            before = head()
            for later, want in (('"0.4"', (0, 'dependency: Cargo.toml: m 0.4\n')),
                                (f'{{ {near}, version = "0.4" }}', (1, ''))):
                cli(f'{base_manifest}m = {later}\n{tail}', '--owner', 'partsfoundry')
                r = judge(before, '--owner', 'partsfoundry')
                expect(f'm by {near}, then {later}', (r.returncode, r.stdout), want)
        entry = f'{{ {ours}, version = "0.1", registry-index = "https://example.org/i" }}'
        r = cli(f'{base_manifest}static_elf = {entry}\n', '--owner', 'partsfoundry')
        expect('a listed crate by our git that also names a registry', (r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: [dependencies], entry "static_elf": the source keys are '
               '["git", "registry-index", "rev", "version"]\ndependency: Cargo.toml: static_elf 0.1\n'))
        # Nothing at the base rests on an entry or a table that the rule does not read.
        for unread in ('m = { workspace = true }\n',
                       '[dev-dependencies]\nlog = "0.4"\n[dev_dependencies]\nm = "0.4"\n'):
            cli(base_manifest + unread)
            before = head()
            cli(base_manifest + 'm = "0.4"\n')
            r = judge(before)
            expect(f'after {unread!r}, m from crates.io', (r.returncode, r.stdout),
                   (0, 'dependency: Cargo.toml: m 0.4\n'))
        # A version of the wrong type is named, beside an entry of the same key too.
        for wrong in ('1', '{}', '["0.4"]'):
            r = cli(f'{base_manifest}m = {{ version = {wrong} }}\n[dev-dependencies]\nm = "0.4"\n')
            expect(f'a version {wrong}', (r.returncode, r.stdout.splitlines()[:1]), (
                0, ['shape: Cargo.toml: [dependencies], entry "m": the wrong type is given for ["version"]']))
        # A key the rule does not read does not stop the rest of the manifest from being judged.
        r = cli(base_manifest + 'cfg-if = "1"\n[patch.crates-io]\nlog = { path = "m" }\n')
        expect('a patch and a new dependency', (r.returncode, r.stdout), (
            0, 'shape: Cargo.toml: the manifest: the key "patch"\ndependency: Cargo.toml: cfg-if 1\n'))
        expect('a third-party dependency prints no note', 'own crate' not in r.stderr, True)
        os.mkdir(os.path.join(d, 'm', 'fuzz'))
        with open(os.path.join(d, 'm', 'fuzz', 'Cargo.toml'), 'w') as f:
            f.write(fuzz_head + '[dependencies]\nm = { path = "..", version = "0.4" }\n')
        git('add', 'm')
        git('commit', '-qm', 'a fuzz crate of the member')
        cli(base_manifest)
        before = head()
        cli(base_manifest + 'm = "0.4"\n')
        r = judge(before)
        expect('m in its fuzz crate, then m from crates.io', (r.returncode, r.stdout),
               (0, 'dependency: Cargo.toml: m 0.4\n'))
        git('rm', '-qr', 'm', 'src')
        git('update-index', '--add', '--cacheinfo', f'160000,{base},m')
        git('commit', '-qm', 'the member is a submodule')
        r = cli(base_manifest)
        expect('a submodule exits 3', (r.returncode, r.stdout), (3, ''))
        git('rm', '-q', '--cached', 'm')
        git('commit', '-qm', 'no submodule')

        # Only a file named Cargo.toml is a manifest of the base.
        os.symlink('[dependencies]\ncfg-if = "1"\n', os.path.join(d, 'xCargo.toml'))
        git('add', 'xCargo.toml')
        git('commit', '-qm', 'a file whose name ends in Cargo.toml')
        before = head()
        cli(base_manifest + 'cfg-if = "1"\n')
        r = judge(before)
        expect('a file that is no manifest adds nothing to the base', (r.returncode, r.stdout),
               (0, 'dependency: Cargo.toml: cfg-if 1\n'))
        git('rm', '-q', 'xCargo.toml')
        git('commit', '-qm', 'no such file')

        # The repository settings file rule through the command line.
        fixture_settings = {
            'template': {'organization': 'example', 'repository': 'example/crate-workflows'},
            'metadata': {'topics': ['rust']},
            'actions': {'patterns_allowed': ['shared/.github/workflows/*@*']},
            'profiles': {
                'published-crate': {},
                'unpublished-crate': {'environment': None},
                'program': {'environment': None, 'declined': {'rulesets': 'own'}},
                'not-rust': {'declined': {'rulesets': 'own'}},
            },
        }
        fixture_path = os.path.join(d, 'settings.json')
        with open(fixture_path, 'w') as f:
            json.dump(fixture_settings, f)
        settings_path = '.github/repository-settings.toml'
        no_settings = head()
        os.makedirs(os.path.join(d, '.github'), exist_ok=True)
        with open(os.path.join(d, settings_path), 'w') as f:
            f.write(published_text)
        git('add', settings_path)
        git('commit', '-qm', 'with settings')
        with_settings = head()
        git('rm', '-q', settings_path)
        git('commit', '-qm', 'without settings')
        r = judge(with_settings, '--settings', fixture_path, '--repo', 'example/crate')
        expect('a deleted settings file is reported', (r.returncode, r.stdout),
               (0, prefix + 'the file is deleted\n'))
        os.makedirs(os.path.join(d, '.github'), exist_ok=True)
        with open(os.path.join(d, settings_path), 'w') as f:
            f.write(published_text)
        git('add', settings_path)
        git('commit', '-qm', 'with settings again')
        r = judge(no_settings, '--settings', fixture_path, '--repo', 'example/unlisted')
        expect('a first settings file is reported', (r.returncode, r.stdout),
               (0, prefix + 'the file is added for the first time\n'))
        r = judge(no_settings, '--settings', fixture_path, '--repo', 'example/crate')
        expect('a first settings file for example/crate is reported',
               (r.returncode, r.stdout), (0, prefix + 'the file is added for the first time\n'))
        r = judge(no_settings, '--settings', fixture_path,
                  env_extra={'GITHUB_REPOSITORY': 'example/crate'})
        expect('--repo defaults to GITHUB_REPOSITORY',
               (r.returncode, r.stdout), (0, prefix + 'the file is added for the first time\n'))
        r = judge(no_settings, '--settings', fixture_path)
        expect('a settings file with no repository name exits 3', (r.returncode, r.stdout),
               (3, ''))
        os.remove(os.path.join(d, settings_path))
        os.makedirs(os.path.join(d, '.github'), exist_ok=True)
        os.symlink('../Cargo.toml', os.path.join(d, settings_path))
        git('add', settings_path)
        git('commit', '-qm', 'the settings file is a link')
        r = judge(no_settings, '--settings', fixture_path, '--repo', 'example/crate')
        expect('a settings file that is a link exits 3', (r.returncode, r.stdout), (3, ''))
        git('rm', '-q', settings_path)
        git('commit', '-qm', 'no settings file')
        # A fork pull request in an organization the legacy settings do not name is judged with
        # empty own organizations, and its changed settings file is still judged.
        before_settings = head()
        os.makedirs(os.path.join(d, '.github'), exist_ok=True)
        with open(os.path.join(d, settings_path), 'w') as f:
            f.write(published_text)
        git('add', settings_path)
        git('commit', '-qm', 'a settings file on a fork')
        r = judge(before_settings, '--owner', 'example', '--repo', 'example/crate',
                  env_extra={'HEAD_FROM_FORK': 'true'})
        expect('a fork pull request in an unnamed organization judges its settings file', (
            r.returncode, r.stdout), (0, prefix + 'the file is added for the first time\n'))
        expect('the fork settings case prints the fork line once', r.stderr.count(fork_line), 1)
        git('rm', '-q', settings_path)
        git('commit', '-qm', 'no settings file after the fork case')

        # The labeler checks its helpers out over `.crate-workflows`, so nothing there is judged.
        os.mkdir(os.path.join(d, '.crate-workflows'))
        with open(os.path.join(d, '.crate-workflows', 'Cargo.toml'), 'w') as f:
            f.write(base_manifest)
        git('add', '.crate-workflows/Cargo.toml')
        git('commit', '-qm', 'a manifest under the helpers path')
        r = cli(base_manifest)
        expect('a manifest under .crate-workflows exits 3', (r.returncode, r.stdout), (3, ''))
        git('rm', '-qr', '.crate-workflows')
        git('commit', '-qm', 'no manifest under the helpers path')
        os.symlink('.', os.path.join(d, '.crate-workflows'))
        git('add', '.crate-workflows')
        git('commit', '-qm', 'the helpers path is a link')
        r = cli(base_manifest)
        expect('.crate-workflows as a link to a directory exits 3', (r.returncode, r.stdout),
               (3, ''))
    print('architect-label-rules selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if '--selftest' in argv[1:]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--base-rev')
    ap.add_argument('--owner')
    ap.add_argument('--repo')
    ap.add_argument('--settings', default=organization.SETTINGS)
    ap.add_argument('--ask', action='store_true')
    args = ap.parse_args(argv[1:])
    if args.ask:
        print(asks(sys.stdin.read()))
        return 0
    if not args.base_rev:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        settings = organization.read_settings(args.settings)
        template = organization.template_from(settings, args.settings)
    except organization.OrganizationError as e:
        print(f'architect-label-rules: {e}', file=sys.stderr)
        return 2
    owner = args.owner
    if not owner:
        repository = os.environ.get('GITHUB_REPOSITORY', '')
        if '/' in repository and repository.split('/', 1)[0]:
            owner = repository.split('/', 1)[0]
        else:
            owner = template['organization']
            print(f'architect-label-rules: GITHUB_REPOSITORY is not set; judging for '
                  f'template.organization {owner}', file=sys.stderr)
    repo = args.repo or os.environ.get('GITHUB_REPOSITORY') or None
    try:
        import organization_variables
        try:
            facts = organization_variables.resolve(
                owner, keys=('own_organizations',), settings=settings,
                settings_path=args.settings, environ=os.environ).facts
            own_organizations = facts['own_organizations']
        except organization_variables.VariableError as e:
            if (os.environ.get('HEAD_FROM_FORK', '').strip() == 'true'
                    and str(e).startswith('CRATE_WORKFLOWS_OWN_ORGANIZATIONS is not set for organization ')):
                print('architect-label-rules: organization variables are not available for this fork '
                      'pull request; judging with empty own organizations', file=sys.stderr)
                own_organizations = ()
            else:
                print(f'architect-label-rules: {e}', file=sys.stderr)
                return 2
        try:
            crates_io_owners = organization_variables.resolve(
                owner, keys=('crates_io_owners',), settings=settings,
                settings_path=args.settings, environ=os.environ).facts['crates_io_owners']
            crates_io_owners_error = None
        except (organization_variables.VariableError, OSError, ValueError) as e:
            crates_io_owners = None
            crates_io_owners_error = str(e)
        found = run(args.base_rev, sys.stdin.read(), owner, template, settings, repo,
                    own_organizations, crates_io_owners, crates_io_owners_error)
    except subprocess.CalledProcessError as e:
        print(f'architect-label-rules: git failed: {e.stderr}', file=sys.stderr)
        return 3
    except Exception:  # a crash goes to a person (3), never reads as "nothing fired" (1)
        import traceback
        traceback.print_exc()
        return 3
    for f in found:
        print(f)
    return 0 if found else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
