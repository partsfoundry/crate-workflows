#!/usr/bin/env python3
"""The release rehearsal's stand-in for a sibling dependency that crates.io does not have yet.

    python3 helpers/unpublished_siblings.py patch MANIFEST OWNER_URL OUT.toml
    python3 helpers/unpublished_siblings.py --selftest

A crate may depend on a crate of its own organization that has no release yet, written as
`name = { version = "0.1.0", git = "OWNER_URL/name", rev = "..." }`. `cargo package` keeps only the
version in the packaged manifest and then resolves that manifest against crates.io, so the rehearsal
of such a crate fails on `no matching package named ...` before it can check anything of its own.

`patch` writes OUT.toml, a cargo configuration file with one `[patch.crates-io]` entry for each
direct dependency (of any kind) that

- comes from a git repository under OWNER_URL (the calling repository's organization, written
  `https://github.com/OWNER` and compared with the dependency's URL exactly, case included, so a
  third party's git dependency is never stood in for; one from another owner is named in a notice
  and left alone),
- has a version requirement (one with none is not packaged as a git source at all), and
- names a package crates.io does not have at all (404).

Each entry points at the git repository and the exact commit `cargo metadata` resolved, so the
rehearsal builds what the manifest already builds. The step passes OUT.toml to `cargo package
--config`; with no entry it writes no file and the rehearsal runs unchanged. A dependency crates.io
has is never patched, even at a version the git source is ahead of: the rehearsal resolves it from
crates.io as the real publish will, and fails if crates.io cannot satisfy it.

What the patch leaves true: the packaged Cargo.toml still names the dependency by version only, the
patched package must satisfy that version requirement (cargo stops with an error when it does
not), and the
crate's own files, build and verification are the ones a real publish makes. What it cannot check
until the dependency is published: that crates.io's archive of the dependency satisfies the
requirement and builds with this crate. That archive may differ from the pinned commit: it is
whatever commit the dependency is published from, cut down to the files its own manifest
includes. The packaged Cargo.lock records the git source in place of
crates.io. A real publish needs the dependency published first.

A rate limit (429), a server error or a network error is tried again twice, with a pause. Any
other answer from crates.io than 200 or 404, or a third failure, is a failure: guessing would either
hide a missing release or stand in for one that exists.
"""

import http.client
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = 'https://crates.io/api/v1/crates/'
AGENT = 'crate-workflows release rehearsal (https://github.com/partsfoundry/crate-workflows)'


def crate_exists(name, attempts=3, pause_seconds=5, opener=urllib.request.urlopen):
    """True on 200, False on 404. A 429, a 5xx or a network error is tried again, up to `attempts`
    times; anything else, or the last failure, raises, because it answers nothing."""
    req = urllib.request.Request(API + name, headers={'User-Agent': AGENT})
    for attempt in range(1, attempts + 1):
        try:
            with opener(req, timeout=30):
                return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
            if attempt == attempts or not (e.code == 429 or e.code >= 500):
                raise
        except (OSError, http.client.HTTPException):
            # A refused connection, a timeout, a reset or a dropped response (URLError is an OSError).
            if attempt == attempts:
                raise
        time.sleep(pause_seconds * attempt)
    raise RuntimeError('unreachable')


def metadata(manifest):
    # Every feature on, so an optional dependency is in the root's resolve node: `cargo package`
    # resolves the whole manifest, optional dependencies included.
    run = subprocess.run(['cargo', 'metadata', '--format-version', '1', '--all-features',
                          '--manifest-path', manifest],
                         capture_output=True, text=True, check=False)
    if run.returncode:
        raise RuntimeError(run.stderr.strip() or 'cargo metadata failed')
    return json.loads(run.stdout)


def git_url(source):
    """`git+URL?query#commit` -> (URL, commit or '')."""
    rest = source[len('git+'):]
    rest, _, commit = rest.partition('#')
    return rest.partition('?')[0], commit


def plan(meta, manifest, owner_url, lookup=crate_exists, skipped=None):
    """{package name: (url, commit)} for each direct git dependency under owner_url that is absent.

    The commit is the one this crate's own dependency resolved to (its node in cargo's resolve), so
    a sibling that another dependency pins at a different commit does not confuse it. A dependency
    with no version requirement is left alone: `cargo package` drops it (a dev-dependency) or refuses
    it. A versioned git dependency from another owner is named in `skipped`, when given, and left
    for cargo to resolve against crates.io as before.
    """
    here = os.path.realpath(manifest)
    root = next((p for p in meta['packages'] if os.path.realpath(p['manifest_path']) == here), None)
    if root is None:
        raise RuntimeError(f'{manifest} is not a package (a virtual workspace root names none)')
    prefix = owner_url.rstrip('/') + '/'
    by_id = {p['id']: p for p in meta['packages']}
    node = next((n for n in (meta.get('resolve') or {}).get('nodes', []) if n['id'] == root['id']),
                None)
    if node is None:
        raise RuntimeError(f'cargo metadata has no resolve node for {root["name"]}')
    direct = [by_id[d['pkg']] for d in node.get('deps', []) if d['pkg'] in by_id]
    out = {}
    answers = {}
    for dep in root['dependencies']:
        source = dep.get('source') or ''
        if not source.startswith('git+') or dep.get('req', '*') == '*':
            continue
        url, _ = git_url(source)
        name = dep['name']
        if not url.startswith(prefix):
            if skipped is not None:
                skipped.append(f'{name} ({url})')
            continue
        found = {git_url(p['source']) for p in direct
                 if p['name'] == name and (p.get('source') or '').startswith('git+')
                 and git_url(p['source'])[0] == url}
        found = {(u, c) for (u, c) in found if c}
        if len(found) != 1:
            raise RuntimeError(f'{name}: expected one resolved commit of {url}, found {sorted(found)}')
        if name not in answers:
            answers[name] = lookup(name)
        if answers[name]:
            continue
        entry = found.pop()
        if out.get(name, entry) != entry:
            raise RuntimeError(f'{name}: two git sources, {out[name]} and {entry}')
        out[name] = entry
    return out


def render(patches):
    lines = ['[patch.crates-io]']
    for name in sorted(patches):
        url, commit = patches[name]
        lines.append(f'{name} = {{ git = "{url}", rev = "{commit}" }}')
    return '\n'.join(lines) + '\n'


def selftest():
    import contextlib
    import io
    import shutil
    import tempfile
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want!r}, got {got!r}')

    def sh(cwd, *args):
        subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)

    def commit(path, message):
        sh(path, 'git', 'add', '-A')
        sh(path, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', message)
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, check=True, capture_output=True,
                              text=True).stdout.strip()

    def git_crate(path, name, version, dependencies=''):
        os.makedirs(os.path.join(path, 'src'))
        with open(os.path.join(path, 'Cargo.toml'), 'w') as f:
            f.write(f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\n')
            if dependencies:
                f.write('\n[dependencies]\n' + dependencies)
        with open(os.path.join(path, 'src', 'lib.rs'), 'w') as f:
            f.write('pub fn sibling() -> u8 { 7 }\n')
        sh(path, 'git', 'init', '-q')
        sh(path, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'empty')
        return commit(path, 'crate')

    def org_url(path):
        return f'file://{path}'

    def opener_of(*answers):
        calls = []

        def opener(_req, timeout):
            calls.append(timeout)
            answer = answers[len(calls) - 1]
            if isinstance(answer, BaseException):
                raise answer
            return contextlib.nullcontext()
        return opener, calls

    def http_error(code):
        return urllib.error.HTTPError(API + 'x', code, 'fixture', {}, None)

    for label, answers, want, tries in [
            ('200 is present', [None], True, 1),
            ('404 is absent', [http_error(404)], False, 1),
            ('a 429 then 404 is tried again', [http_error(429), http_error(404)], False, 2),
            ('a 502 then 200 is tried again', [http_error(502), None], True, 2),
            ('a timeout then 200 is tried again', [TimeoutError(), None], True, 2),
            ('a dropped response then 404 is tried again',
             [http.client.RemoteDisconnected('fixture'), http_error(404)], False, 2),
            ('a 403 is a failure at once', [http_error(403)], 'raised', 1),
            ('three 503 are a failure', [http_error(503)] * 3, 'raised', 3),
            ('three resets are a failure', [ConnectionResetError()] * 3, 'raised', 3)]:
        opener, calls = opener_of(*answers)
        try:
            got = crate_exists('x', pause_seconds=0, opener=opener)
        except (OSError, http.client.HTTPException):
            got = 'raised'
        check(label, (got, len(calls)), (want, tries))

    if shutil.which('cargo') is None or shutil.which('git') is None:
        print('unpublished_siblings selftest: FAILED (needs cargo and git on PATH)')
        return 1
    with tempfile.TemporaryDirectory() as d:
        org = os.path.join(d, 'org')
        other = os.path.join(d, 'other')
        sibling_rev = git_crate(os.path.join(org, 'sibling'), 'sibling', '0.2.0')
        # A second commit of the sibling, which another dependency pins: the graph then holds the
        # sibling at two commits, and only the crate's own one may be chosen.
        with open(os.path.join(org, 'sibling', 'README'), 'w') as f:
            f.write('later\n')
        later_rev = commit(os.path.join(org, 'sibling'), 'later')
        git_crate(os.path.join(org, 'middle'), 'middle', '0.3.0',
                  f'sibling = {{ version = "0.2.0", git = "{org_url(org)}/sibling", rev = "{later_rev}" }}\n')
        git_crate(os.path.join(org, 'published_sibling'), 'published_sibling', '1.0.0')
        git_crate(os.path.join(org, 'unversioned'), 'unversioned', '0.1.0')
        tester_rev = git_crate(os.path.join(org, 'tester'), 'tester', '0.4.0')
        optional_rev = git_crate(os.path.join(org, 'optional_sibling'), 'optional_sibling', '0.5.0')
        git_crate(os.path.join(other, 'stranger'), 'stranger', '0.1.0')
        crate = os.path.join(d, 'crate')
        os.makedirs(os.path.join(crate, 'src'))
        owner = f'file://{org}'
        with open(os.path.join(crate, 'Cargo.toml'), 'w') as f:
            f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\n\n[dependencies]\n'
                    f'sibling = {{ version = "0.2.0", git = "{owner}/sibling", rev = "{sibling_rev}" }}\n'
                    f'middle = {{ version = "0.3.0", git = "{owner}/middle" }}\n'
                    f'published_sibling = {{ version = "1.0.0", git = "{owner}/published_sibling" }}\n'
                    f'stranger = {{ version = "0.1.0", git = "file://{other}/stranger" }}\n'
                    f'optional_sibling = {{ version = "0.5.0", git = "{owner}/optional_sibling", '
                    'optional = true }\n'
                    '\n[dev-dependencies]\n'
                    f'unversioned = {{ git = "{owner}/unversioned" }}\n'
                    f'renamed = {{ package = "tester", version = "0.4.0", git = "{owner}/tester" }}\n')
        with open(os.path.join(crate, 'src', 'lib.rs'), 'w') as f:
            f.write('pub fn seven() -> u8 { sibling::sibling() }\n')
        manifest = os.path.join(crate, 'Cargo.toml')
        meta = metadata(manifest)
        asked = []

        def registry(name):
            asked.append(name)
            return name == 'published_sibling'
        skipped = []
        patches = plan(meta, manifest, owner, lookup=registry, skipped=skipped)
        middle_rev = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=os.path.join(org, 'middle'),
                                    check=True, capture_output=True, text=True).stdout.strip()
        check('the absent siblings are patched, each at the commit the crate itself resolved '
              '(not the one another dependency pins), a renamed dev-dependency by its package, and '
              'an optional one', patches, {'sibling': (f'{owner}/sibling', sibling_rev),
                        'optional_sibling': (f'{owner}/optional_sibling', optional_rev),
                        'middle': (f'{owner}/middle', middle_rev),
                        'tester': (f'{owner}/tester', tester_rev)})
        check('crates.io is asked once per versioned crate of the organization', sorted(asked),
              ['middle', 'optional_sibling', 'published_sibling', 'sibling', 'tester'])
        check('a versioned git dependency of another owner is named', skipped,
              [f'stranger (file://{other}/stranger)'])
        check('a trailing slash on the owner changes nothing',
              plan(meta, manifest, owner + '/', lookup=registry), patches)
        check('another owner patches nothing', plan(meta, manifest, f'file://{d}/elsewhere',
                                                    lookup=registry), {})
        check('the rendered file', render({'sibling': patches['sibling']}),
              f'[patch.crates-io]\nsibling = {{ git = "{owner}/sibling", rev = "{sibling_rev}" }}\n')

        def broken(_):
            raise OSError('timed out')
        try:
            plan(meta, manifest, owner, lookup=broken)
            check('a failed lookup is a failure', 'returned', 'raised')
        except OSError:
            pass

        # The packaged manifest keeps the version and drops the git source. Run offline over a
        # crate whose only dependency is the patched sibling, so no registry is reached.
        with open(manifest, 'w') as f:
            f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\n\n[dependencies]\n'
                    f'sibling = {{ version = "0.2.0", git = "{owner}/sibling", rev = "{sibling_rev}" }}\n')
        config = os.path.join(d, 'patch.toml')
        with open(config, 'w') as f:
            f.write(render(plan(metadata(manifest), manifest, owner, lookup=lambda n: False)))

        # The command itself: the file the step tests for exists only when there is a patch, and a
        # stale one from an earlier call never survives.
        out = os.path.join(d, 'out.toml')

        def command(owner_url, lookup):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                code = main(['unpublished_siblings.py', 'patch', manifest, owner_url, out],
                            lookup=lookup)
            return code, printed.getvalue()
        code, printed = command(owner, lambda n: False)
        with open(out) as f:
            written = f.read()
        check('an absent sibling writes the file and names it', (code, written, 'sibling is not on '
              'crates.io' in printed), (0, render({'sibling': (f'{owner}/sibling', sibling_rev)}),
                                        True))
        code, printed = command(owner, lambda n: True)
        check('with nothing to patch the stale file is removed and none is written',
              (code, os.path.exists(out)), (0, False))
        code, printed = command(owner.upper(), lambda n: False)
        check('an owner that differs only in case patches nothing and says so',
              (code, os.path.exists(out), 'differs from the owner only in case' in printed),
              (0, False, True))
        sh(crate, 'git', 'init', '-q')
        sh(crate, 'git', 'add', '-A')
        sh(crate, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'crate')
        run = subprocess.run(['cargo', 'package', '--offline', '--manifest-path', manifest,
                              '--target-dir', os.path.join(d, 'target')],
                             capture_output=True, text=True, check=False)
        check('without the patch the rehearsal finds no sibling',
              run.returncode != 0 and 'no matching package named `sibling`' in run.stderr, True)
        run = subprocess.run(['cargo', 'package', '--offline', '--config', config, '--manifest-path',
                              manifest, '--target-dir', os.path.join(d, 'target')],
                             capture_output=True, text=True, check=False)
        check('the rehearsal packages and verifies with the patch', run.returncode, 0)
        if run.returncode:
            print(run.stderr)
        else:
            packaged = os.path.join(d, 'target', 'package', 'crate_under_test-0.1.0', 'Cargo.toml')
            with open(packaged) as f:
                text = f.read()
            table = text.partition('[dependencies.sibling]\n')[2].partition('\n[')[0].strip()
            check('the packaged manifest names the sibling by version only', table,
                  'version = "0.2.0"')
    print('unpublished_siblings selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv, lookup=crate_exists):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 5 or argv[1] != 'patch':
        print(__doc__, file=sys.stderr)
        return 2
    manifest, owner_url, out = argv[2], argv[3], argv[4]
    skipped = []
    try:
        patches = plan(metadata(manifest), manifest, owner_url, lookup=lookup, skipped=skipped)
    except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
        print(f'unpublished_siblings: {e}; not guessing', file=sys.stderr)
        return 1
    for entry in skipped:
        hint = ''
        if entry.lower().partition('(')[2].startswith(owner_url.rstrip('/').lower() + '/'):
            hint = ' Its URL differs from the owner only in case; write the owner as GitHub does.'
        print(f'::notice::{entry} is a git dependency from outside {owner_url}; the rehearsal leaves '
              f'it to crates.io.{hint}')
    if os.path.exists(out):
        os.remove(out)
    if not patches:
        print('==> every git dependency of the organization is on crates.io, or there is none')
        return 0
    with open(out, 'w') as f:
        f.write(render(patches))
    for name in sorted(patches):
        url, commit = patches[name]
        print(f'::notice::{name} is not on crates.io; the rehearsal builds it from {url} at {commit}. '
              f'A real publish needs {name} published first.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
