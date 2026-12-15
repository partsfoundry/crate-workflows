#!/usr/bin/env python3
"""List the dependencies `cargo publish` cannot package (provisional name).

    python3 helpers/publishable_dependencies.py refuse MANIFEST
    python3 helpers/publishable_dependencies.py report MANIFEST
    python3 helpers/publishable_dependencies.py held MANIFEST
    python3 helpers/publishable_dependencies.py --selftest

`cargo publish` keeps only a dependency's version requirement, so a dependency that has no version
to keep, or whose version crates.io cannot resolve, fails the publish. The release workflow's `gate`
job runs this before `tag`, so the failure comes before a release tag exists and not after it.

THE RULE. Every dependency of the package at MANIFEST is read from `cargo metadata --no-deps`, which
resolves `dep.workspace = true` and lists optional dependencies and the
`[target.'cfg(...)'.dependencies]` tables with the rest. A dependency is a finding when:

  - it is a normal or build dependency from git, with or without a version;
  - it is a normal or build dependency given by a path with no version requirement;
  - it is a dev-dependency from git with a version requirement.

It is no finding when it is a dev-dependency from git or by path with no version (`cargo publish`
drops it from the package), a dependency by path with a version (the crate's own dependency order,
which this helper leaves alone), or a dependency from a registry.

WHY EACH KIND. Measured on cargo 1.100.1 with a dependency that crates.io lacks: a dev-dependency
with `git` and `version` fails `cargo publish --dry-run` with `no matching package named ...`; one
with `git` and no `version` is dropped from the package and passes. A git dependency with a version
that crates.io does have publishes, but it is still a finding: the package then builds against
crates.io's copy and not the commit the crate was tested with, and the fix is one key.

MODES. `refuse` is for a real publish: each finding prints plain and as an `::error::` workflow
command, and the exit code is 1. `report` is for a rehearsal or a tag-only run: each finding prints
plain and as a `::warning::` workflow command, and the exit code is 0, because a rehearsal of a crate
with `publish = false` stands in for an unpublished sibling on purpose (helpers/unpublished_siblings.py).

`held` is for `check / standalone`, on the pull request: it speaks only for a crate that carries
`publish = false`, which may hold such a dependency on purpose while it waits for a sibling's first
release (`helpers/unpublished_siblings.py`). Each finding prints plain and as a `::notice::` workflow
command, naming the dependency and saying it is held until the crate is publishable, and the exit
code is 0. A crate that may be published prints nothing at all: the release gate already lists its
findings before a tag, and a second report would say the same thing twice. The step that calls
`held` never fails the job, so the mode also answers 0 for a MANIFEST it cannot read, or a cargo it
cannot run or whose output is not JSON, with a notice, rather than turning a visibility aid into a
red check.

EXIT CODES. 0: no finding, or `report` or `held` mode. 1: `refuse` mode with a finding. 2: a usage
error, or, in `refuse` and `report`, a MANIFEST that is not a package (a virtual workspace root
names none), one that cargo cannot read, or a cargo that cannot be run.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

from unpublished_siblings import git_url

USAGE = ('usage: publishable_dependencies.py refuse MANIFEST\n'
         '       publishable_dependencies.py report MANIFEST\n'
         '       publishable_dependencies.py held MANIFEST\n'
         '       publishable_dependencies.py --selftest')
KIND_ORDER = {None: 0, 'build': 1, 'dev': 2}


def metadata(manifest):
    run = subprocess.run(['cargo', 'metadata', '--no-deps', '--format-version', '1',
                          '--manifest-path', manifest], capture_output=True, text=True, check=False)
    if run.returncode:
        raise RuntimeError(run.stderr.strip() or 'cargo metadata failed')
    meta = json.loads(run.stdout)
    here = os.path.realpath(manifest)
    for p in meta['packages']:
        if os.path.realpath(p['manifest_path']) == here:
            return p
    raise RuntimeError(f'{manifest} is not a package (a virtual workspace root names none)')


def findings(package, manifest):
    """One record per dependency `cargo publish` cannot package, by kind and then by key.

    `text` is the finding as `refuse` and `report` print it. `held` is the same finding as `held`
    prints it, for a crate that keeps the dependency on purpose until it is publishable.
    """
    base = os.path.dirname(os.path.realpath(manifest))
    out = []
    for dep in package['dependencies']:
        kind = dep['kind']
        label = kind or 'normal'
        key = dep.get('rename') or dep['name']
        name = dep['name']
        named = f'`{key}`' if key == name else f'`{key}` (package `{name}`)'
        where = f" for `{dep['target']}`" if dep.get('target') else ''
        req = dep['req']
        versioned = req != '*'
        source = dep.get('source') or ''
        text = held = None
        if source.startswith('git+'):
            url, _ = git_url(source)
            if versioned:
                text = (f'{manifest}: the {label} dependency {named}{where} comes from git ({url}); '
                        f'cargo publish keeps only its version, {req}, and resolves it on crates.io. '
                        f'Remove the git source if crates.io has {name} at {req}, or publish {name} first.')
                held = (f'{manifest}: the {label} dependency {named}{where} comes from git ({url}) and '
                        f'is held until this crate is publishable; cargo publish would keep only its '
                        f'version, {req}, and resolve it on crates.io.')
            elif kind != 'dev':
                text = (f'{manifest}: the {label} dependency {named}{where} comes from git ({url}) '
                        f'with no version, and cargo publish refuses it. '
                        f'Publish {name} first and name it by version.')
                held = (f'{manifest}: the {label} dependency {named}{where} comes from git ({url}) '
                        f'with no version and is held until this crate is publishable; '
                        f'cargo publish refuses it.')
        elif dep.get('path') and not source and not versioned and kind != 'dev':
            path = os.path.relpath(os.path.realpath(dep['path']), base)
            text = (f'{manifest}: the {label} dependency {named}{where} is a path ({path}) '
                    f'with no version, and cargo publish refuses it. '
                    f'Publish {name} first and give it a version beside the path.')
            held = (f'{manifest}: the {label} dependency {named}{where} is a path ({path}) '
                    f'with no version and is held until this crate is publishable; '
                    f'cargo publish refuses it.')
        if text:
            out.append({'order': KIND_ORDER[kind], 'key': key, 'text': text, 'held': held})
    return sorted(out, key=lambda e: (e['order'], e['key']))


def publishable(package):
    """Whether this package may be published, as helpers/crate_info.py reads it: an empty list is not."""
    listed = package.get('publish')
    return listed is None or bool(listed)


def one_line(text):
    """`text` as one line for a `::notice::`, with the workflow-command escapes applied.

    GitHub reads a workflow command to the end of its line, so a multi-line cargo stderr inside one
    `::notice::` would end the annotation at its first line break and print the rest as plain log
    text. Whitespace runs collapse to one space, a carriage return is dropped, and `%` becomes `%25`.
    """
    return ' '.join(text.replace('\r', '').split()).replace('%', '%25')


def main(argv):
    if len(argv) != 2 or argv[0] not in ('refuse', 'report', 'held'):
        print(USAGE, file=sys.stderr)
        return 2
    mode, manifest = argv
    try:
        package = metadata(manifest)
        found = findings(package, manifest)
    except (RuntimeError, OSError, json.JSONDecodeError) as e:
        # A cargo missing from PATH raises FileNotFoundError, an OSError, from subprocess.run, and a
        # cargo that exits 0 with non-JSON on stdout raises JSONDecodeError from json.loads; the
        # notice covers both, so the step cannot die on a traceback. `refuse` and `report` keep
        # their exit 2 with the message on stderr.
        if mode != 'held':
            print(f'publishable_dependencies: {e}', file=sys.stderr)
            return 2
        print(f'::notice::publishable_dependencies could not read {manifest} '
              f'({one_line(str(e))}); no held dependency is listed, and this notice never fails '
              f'the job')
        return 0
    if mode == 'held' and publishable(package):
        # The release gate lists the same findings for a crate that may be published, before its
        # tag; a second report on every pull request would say it twice.
        return 0
    if not found:
        print(f'==> {manifest}: cargo publish can package every dependency')
        return 0
    if mode == 'held':
        for f in found:
            print(f['held'])
            print(f"::notice::{f['held']}")
        n = len(found)
        count = '1 dependency' if n == 1 else f'{n} dependencies'
        print(f'==> {manifest}: {count} cargo publish cannot package, '
              f'held until this crate is publishable')
        return 0
    command = 'error' if mode == 'refuse' else 'warning'
    for f in found:
        print(f['text'])
        print(f'::{command}::{f["text"]}')
    n = len(found)
    count = '1 dependency' if n == 1 else f'{n} dependencies'
    if mode == 'refuse':
        print(f'==> {manifest}: {count} cargo publish cannot package; the release stops before its tag')
        return 1
    print(f'==> {manifest}: {count} cargo publish cannot package; a real publish refuses them before its tag')
    return 0


URL = 'https://github.com/partsfoundry/no_such_repository'
REV = '0123456789abcdef0123456789abcdef01234567'
GIT = f'git = "{URL}", rev = "{REV}"'


def selftest():
    os.environ['CARGO_NET_OFFLINE'] = 'true'

    def write(root, rel, text):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def crate(root, name, deps=''):
        write(root, f'{name}/src/lib.rs', '')
        write(root, f'{name}/Cargo.toml',
              f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n{deps}\n')
        return os.path.join(root, name, 'Cargo.toml')

    def run(mode, manifest):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([mode, manifest])
        return code, out.getvalue(), err.getvalue()

    def check(case, cond, got):
        if not cond:
            raise AssertionError(f'{case}: got {got!r}')

    def lines(out, prefix):
        return [l for l in out.splitlines() if l.startswith(prefix)]

    with tempfile.TemporaryDirectory() as d:
        crate(d, 'sibling')

        m = crate(d, 'clean', '[dependencies]\nserde = "1"\n'
                  'sibling = { path = "../sibling", version = "0.1.0" }\n'
                  f'[dev-dependencies]\ndev_git = {{ package = "x", {GIT} }}\n'
                  'dev_path = { package = "sibling", path = "../sibling" }\n')
        code, out, err = run('refuse', m)
        check('clean', code == 0 and 'cargo publish can package every dependency' in out
              and '::' not in out, (code, out, err))

        m = crate(d, 'normal_git', f'[dependencies]\nremote = {{ version = "0.1.0", {GIT} }}\n')
        code, out, err = run('refuse', m)
        errors = lines(out, '::error::')
        check('normal_git', code == 1 and len(errors) == 1 and '`remote`' in errors[0]
              and 'normal dependency' in errors[0] and m in errors[0]
              and 'publish remote first' in errors[0], (code, out, err))
        code, out2, err = run('report', m)
        warnings = lines(out2, '::warning::')
        check('normal_git report', code == 0 and len(warnings) == 1
              and warnings[0][len('::warning::'):] == errors[0][len('::error::'):], (code, out2, err))

        m = crate(d, 'build_git_unversioned', f'[build-dependencies]\nremote = {{ {GIT} }}\n')
        code, out, err = run('refuse', m)
        check('build_git_unversioned', code == 1 and 'build dependency' in out
              and 'with no version' in out, (code, out, err))

        m = crate(d, 'normal_path_unversioned', '[dependencies]\nsibling = { path = "../sibling" }\n')
        code, out, err = run('refuse', m)
        check('normal_path_unversioned', code == 1 and 'is a path (../sibling)' in out, (code, out, err))

        # The temporary root reaches the tree through a symlink on a host whose TMPDIR lies under
        # one (macOS: TMPDIR is /var/folders/.../T and /var links to /private/var), so the path
        # printed for a path dependency must be resolved against the package, not walked around
        # the link.
        linked = os.path.join(d, 'linked')
        os.makedirs(linked)
        crate(linked, 'sibling')
        os.symlink(linked, os.path.join(d, 'linked_alias'))
        m = crate(os.path.join(d, 'linked_alias'), 'normal_path_through_link',
                  '[dependencies]\nsibling = { path = "../sibling" }\n')
        code, out, err = run('refuse', m)
        check('normal_path_unversioned through a symlinked root',
              code == 1 and 'is a path (../sibling)' in out, (code, out, err))

        m = crate(d, 'dev_git_versioned', f'[dev-dependencies]\nremote = {{ version = "0.1.0", {GIT} }}\n')
        code, out, err = run('refuse', m)
        check('dev_git_versioned', code == 1 and 'dev dependency' in out, (code, out, err))

        m = crate(d, 'renamed_target', '[target.\'cfg(unix)\'.dependencies]\n'
                  f'alias = {{ package = "remote", version = "0.1.0", {GIT} }}\n')
        code, out, err = run('refuse', m)
        check('renamed_target', code == 1 and '`alias` (package `remote`) for `cfg(unix)`' in out,
              (code, out, err))

        root = os.path.join(d, 'inherited')
        write(root, 'Cargo.toml', '[workspace]\nmembers = ["member"]\nresolver = "2"\n'
              f'[workspace.dependencies]\nremote = {{ version = "0.1.0", {GIT} }}\n')
        write(root, 'member/src/lib.rs', '')
        member = os.path.join(root, 'member', 'Cargo.toml')
        write(root, 'member/Cargo.toml', '[package]\nname = "member"\nversion = "0.1.0"\n'
              'edition = "2021"\n[dependencies]\nremote.workspace = true\n')
        code, out, err = run('refuse', member)
        errors = lines(out, '::error::')
        check('inherited', code == 1 and len(errors) == 1 and 'member/Cargo.toml' in errors[0]
              and member in errors[0], (code, out, err))

        m = crate(d, 'several', f'[dependencies]\nremote = {{ version = "0.1.0", {GIT} }}\n'
                  'sibling = { path = "../sibling" }\n')
        code, out, err = run('refuse', m)
        check('several', code == 1 and len(lines(out, '::error::')) == 2
              and '2 dependencies cargo publish cannot package' in out, (code, out, err))

        # 181: `check / standalone` prints one notice per finding while the crate is held by
        # `publish = false`, and says nothing for a crate that may be published, whose findings
        # the release gate lists before its tag.
        m = crate(d, 'held_git', f'publish = false\n[dependencies]\nremote = {{ {GIT} }}\n')
        code, out, err = run('held', m)
        notices = lines(out, '::notice::')
        check('held: a held crate notices its git dependency', code == 0 and len(notices) == 1
              and '`remote`' in notices[0]
              and 'held until this crate is publishable' in notices[0]
              and '::error::' not in out and '::warning::' not in out, (code, out, err))
        check('held: the plain line and the notice carry the same text',
              lines(out, m)[0] == notices[0][len('::notice::'):], (code, out, err))

        m = crate(d, 'held_empty', f'publish = []\n[dependencies]\nremote = {{ {GIT} }}\n')
        code, out, err = run('held', m)
        check('held: an empty registry list is held too', code == 0
              and len(lines(out, '::notice::')) == 1, (code, out, err))

        m = crate(d, 'held_published', f'[dependencies]\nremote = {{ {GIT} }}\n')
        code, out, err = run('held', m)
        check('held: a crate that may be published prints nothing', code == 0 and out == '',
              (code, out, err))
        code, out, err = run('report', m)
        check('held: and report still warns for it', code == 0
              and len(lines(out, '::warning::')) == 1, (code, out, err))

        m = crate(d, 'held_clean', 'publish = false\n[dependencies]\nserde = "1"\n')
        code, out, err = run('held', m)
        check('held: a held crate with no finding prints no notice', code == 0
              and 'cargo publish can package every dependency' in out and '::' not in out,
              (code, out, err))

        code, out, err = run('refuse', os.path.join(root, 'Cargo.toml'))
        check('virtual root', code == 2 and 'is not a package' in err, (code, out, err))
        code, out, err = run('held', os.path.join(root, 'Cargo.toml'))
        check('held: a manifest it cannot read is a notice, never a failure', code == 0
              and 'no held dependency is listed' in out and 'is not a package' in out,
              (code, out, err))

        # A manifest cargo cannot parse: its stderr spans several lines, and GitHub reads a workflow
        # command to the end of its line, so the notice must arrive as one line or the annotation
        # stops in the middle of cargo's message and the rest leaks as plain log text.
        write(d, 'unreadable/src/lib.rs', '')
        write(d, 'unreadable/Cargo.toml', 'this is not toml [[[\n')
        bad = os.path.join(d, 'unreadable', 'Cargo.toml')
        code, out, err = run('held', bad)
        check('held: a multi-line cargo error is one notice line', code == 0
              and len(out.splitlines()) == 1 and out.startswith('::notice::')
              and 'could not read' in out and err == '', (code, out, err))
        check('held: the notice escapes a percent and drops a carriage return',
              one_line('50% of\r\nit\n is one line') == '50%25 of it is one line',
              one_line('50% of\r\nit\n is one line'))

        # A PATH that holds no cargo: subprocess.run raises FileNotFoundError, which the held mode
        # must turn into the same notice and exit 0, never a traceback that fails the step. The
        # modes that may fail keep exit 2 with the message on stderr.
        m = crate(d, 'cargo_missing', 'publish = false\n')
        empty = os.path.join(d, 'bin')
        os.makedirs(empty)

        def run_with_path(mode, path):
            return subprocess.run([sys.executable, os.path.realpath(__file__), mode, m],
                                  env=dict(os.environ, PATH=path), capture_output=True, text=True)

        ran = run_with_path('held', empty)
        check('held: a PATH with no cargo is the notice, never a traceback',
              ran.returncode == 0 and 'could not read' in ran.stdout and 'cargo' in ran.stdout
              and 'no held dependency is listed' in ran.stdout and ran.stderr == '',
              (ran.returncode, ran.stdout, ran.stderr))
        for mode in ('refuse', 'report'):
            kept = run_with_path(mode, empty)
            check(f'{mode}: a PATH with no cargo is stderr and exit 2',
                  kept.returncode == 2 and kept.stdout == '' and 'cargo' in kept.stderr,
                  (kept.returncode, kept.stdout, kept.stderr))

        # A cargo that exits 0 with non-JSON on stdout: json.loads raises JSONDecodeError, which the
        # held mode must also turn into the notice and exit 0; refuse and report keep exit 2.
        fake = os.path.join(d, 'fake-bin')
        os.makedirs(fake)
        with open(os.path.join(fake, 'cargo'), 'w') as f:
            f.write('#!/bin/sh\necho "this is not json"\nexit 0\n')
        os.chmod(os.path.join(fake, 'cargo'), 0o755)
        ran = run_with_path('held', fake)
        check('held: a cargo whose output is not JSON is the notice, never a traceback',
              ran.returncode == 0 and 'could not read' in ran.stdout and 'Expecting value' in ran.stdout
              and 'no held dependency is listed' in ran.stdout and ran.stderr == '',
              (ran.returncode, ran.stdout, ran.stderr))
        for mode in ('refuse', 'report'):
            kept = run_with_path(mode, fake)
            check(f'{mode}: a cargo whose output is not JSON is stderr and exit 2',
                  kept.returncode == 2 and kept.stdout == '' and 'Expecting value' in kept.stderr,
                  (kept.returncode, kept.stdout, kept.stderr))

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['x', 'refuse'])
    check('usage', code == 2, (code, out.getvalue(), err.getvalue()))
    print('publishable_dependencies selftest: ok')
    return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    sys.exit(main(sys.argv[1:]))
