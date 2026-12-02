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

- comes from a git repository under OWNER_URL (the calling repository's organization, so a third
  party's git dependency is never stood in for), and
- names a package crates.io does not have at all (404).

Each entry points at the git repository and the exact commit `cargo metadata` resolved, so the
rehearsal builds what the manifest already builds. The step passes OUT.toml to `cargo package
--config`; with no entry it writes no file and the rehearsal runs unchanged. A dependency crates.io
has is never patched, even at a version the git source is ahead of: the rehearsal resolves it from
crates.io as the real publish will, and fails if crates.io cannot satisfy it.

What the patch leaves true: the packaged Cargo.toml still names the dependency by version only, the
patched package must satisfy that version requirement (cargo refuses one that does not), and the
crate's own files, build and verification are the ones a real publish makes. What it cannot check
until the dependency is published: that crates.io's archive of the dependency satisfies the
requirement and builds with this crate. The packaged Cargo.lock records the git source in place of
crates.io. A real publish needs the dependency published first.

Any answer from crates.io other than 200 or 404 is a failure: guessing would either hide a missing
release or stand in for one that exists.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

API = 'https://crates.io/api/v1/crates/'
AGENT = 'crate-workflows release rehearsal (https://github.com/partsfoundry/crate-workflows)'


def crate_exists(name):
    """True on 200, False on 404; anything else raises, because it answers nothing."""
    req = urllib.request.Request(API + name, headers={'User-Agent': AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def metadata(manifest):
    run = subprocess.run(['cargo', 'metadata', '--format-version', '1', '--manifest-path', manifest],
                         capture_output=True, text=True, check=False)
    if run.returncode:
        raise RuntimeError(run.stderr.strip() or 'cargo metadata failed')
    return json.loads(run.stdout)


def git_url(source):
    """`git+URL?query#commit` -> (URL, commit or '')."""
    rest = source[len('git+'):]
    rest, _, commit = rest.partition('#')
    return rest.partition('?')[0], commit


def plan(meta, manifest, owner_url, lookup=crate_exists):
    """{package name: (url, commit)} for each direct git dependency under owner_url that is absent."""
    here = os.path.realpath(manifest)
    root = next((p for p in meta['packages'] if os.path.realpath(p['manifest_path']) == here), None)
    if root is None:
        raise RuntimeError(f'{manifest} is not a package (a virtual workspace root names none)')
    prefix = owner_url.rstrip('/') + '/'
    resolved = {}
    for p in meta['packages']:
        if (p.get('source') or '').startswith('git+'):
            resolved.setdefault(p['name'], set()).add(git_url(p['source']))
    out = {}
    for dep in root['dependencies']:
        source = dep.get('source') or ''
        if not source.startswith('git+'):
            continue
        url, _ = git_url(source)
        if not url.startswith(prefix):
            continue
        name = dep['name']
        found = {(u, c) for (u, c) in resolved.get(name, ()) if u == url and c}
        if len(found) != 1:
            raise RuntimeError(f'{name}: expected one resolved commit of {url}, found {sorted(found)}')
        if lookup(name):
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

    def git_crate(path, name, version):
        os.makedirs(os.path.join(path, 'src'))
        with open(os.path.join(path, 'Cargo.toml'), 'w') as f:
            f.write(f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\n')
        with open(os.path.join(path, 'src', 'lib.rs'), 'w') as f:
            f.write('pub fn sibling() -> u8 { 7 }\n')
        sh(path, 'git', 'init', '-q')
        sh(path, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'empty')
        sh(path, 'git', 'add', '-A')
        sh(path, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'crate')
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, check=True, capture_output=True,
                              text=True).stdout.strip()

    if shutil.which('cargo') is None or shutil.which('git') is None:
        print('unpublished_siblings selftest: FAILED (needs cargo and git on PATH)')
        return 1
    with tempfile.TemporaryDirectory() as d:
        org = os.path.join(d, 'org')
        other = os.path.join(d, 'other')
        sibling_rev = git_crate(os.path.join(org, 'sibling'), 'sibling', '0.2.0')
        git_crate(os.path.join(org, 'published_sibling'), 'published_sibling', '1.0.0')
        git_crate(os.path.join(other, 'stranger'), 'stranger', '0.1.0')
        crate = os.path.join(d, 'crate')
        os.makedirs(os.path.join(crate, 'src'))
        owner = f'file://{org}'
        with open(os.path.join(crate, 'Cargo.toml'), 'w') as f:
            f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\n\n[dependencies]\n'
                    f'sibling = {{ version = "0.2.0", git = "{owner}/sibling", rev = "{sibling_rev}" }}\n'
                    f'published_sibling = {{ version = "1.0.0", git = "{owner}/published_sibling" }}\n'
                    f'stranger = {{ version = "0.1.0", git = "file://{other}/stranger" }}\n')
        with open(os.path.join(crate, 'src', 'lib.rs'), 'w') as f:
            f.write('pub fn seven() -> u8 { sibling::sibling() }\n')
        manifest = os.path.join(crate, 'Cargo.toml')
        meta = metadata(manifest)
        asked = []

        def registry(name):
            asked.append(name)
            return name == 'published_sibling'
        patches = plan(meta, manifest, owner, lookup=registry)
        check('only the absent sibling is patched, at its resolved commit', patches,
              {'sibling': (f'{owner}/sibling', sibling_rev)})
        check('crates.io is asked only about the organization\'s crates', sorted(asked),
              ['published_sibling', 'sibling'])
        check('a trailing slash on the owner changes nothing',
              plan(meta, manifest, owner + '/', lookup=registry), patches)
        check('another owner patches nothing', plan(meta, manifest, f'file://{d}/elsewhere',
                                                    lookup=registry), {})
        check('the rendered file', render(patches),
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
        sh(crate, 'git', 'init', '-q')
        sh(crate, 'git', 'add', '-A')
        sh(crate, 'git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
           '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'crate')
        run = subprocess.run(['cargo', 'package', '--offline', '--manifest-path', manifest,
                              '--target-dir', os.path.join(d, 'target')],
                             capture_output=True, text=True, check=False)
        check('without the patch the rehearsal finds no sibling', run.returncode != 0, True)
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
            check('the packaged manifest names the version', '[dependencies.sibling]\nversion = "0.2.0"'
                  in text, True)
            check('the packaged manifest names no git source', 'git' in text, False)
    print('unpublished_siblings selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 5 or argv[1] != 'patch':
        print(__doc__, file=sys.stderr)
        return 2
    manifest, owner_url, out = argv[2], argv[3], argv[4]
    try:
        patches = plan(metadata(manifest), manifest, owner_url)
    except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
        print(f'unpublished_siblings: {e}; not guessing', file=sys.stderr)
        return 1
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
