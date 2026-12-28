#!/usr/bin/env python3
"""The release rehearsal's stand-in for a sibling dependency that crates.io does not have yet.

    python3 helpers/unpublished_siblings.py patch MANIFEST OUT.toml
    python3 helpers/unpublished_siblings.py --selftest

A crate may depend on a crate of one of its own organizations that has no release yet, written as
`name = { version = "0.1.0", git = "https://github.com/partsfoundry/name", rev = "..." }` or
the same entry pinned by a `tag` or a `branch`, or with no reference at all.
`cargo package` keeps only the version in the packaged manifest and then resolves that manifest
against crates.io, so the rehearsal of such a crate fails on `no matching package named ...` before
it can check anything of its own.

`patch` writes OUT.toml, a cargo configuration file with one `[patch.crates-io]` entry for each
direct dependency (of any kind) that

- comes from a git repository directly under one of the calling repository's own organizations
  (the owner part of the dependency's URL is compared whole and exactly, case included, so a third
  party's git dependency is never stood in for; one from another owner is named in a notice and
  left alone),
- has a version requirement (one with none is not packaged as a git source at all), and
- names a package crates.io does not have at all (404).

The set is the `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` value of the calling repository (its organization
variable, or a repository variable that overrides it), with `nifeos` and `partsfoundry` as the
fallback for a legacy organization (`docs/organization-variables.md`). A crate is judged against its
own organizations, so another organization's crates are not stood in for.

Names here (`owner_urls`, `REPOSITORY`, `owner_of`) are provisional.

`patch` refuses a MANIFEST that may be published (no `publish = false`): such a crate rehearses with
`cargo publish --dry-run`, unpatched, and fails on an unpublished dependency as its real publish
would.

Each entry names the git repository and the reference the manifest uses (`rev`, `tag`, `branch`, or
none when the manifest names none). Cargo then reads the patch as the dependency's own source and
takes the commit `Cargo.lock` holds, so the rehearsal builds what the manifest already builds. A
different reference to the same commit is another source to Cargo: it leaves the patch unused and
changes `Cargo.lock`, which `cargo package` refuses. The step passes OUT.toml to `cargo package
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
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = 'https://crates.io/api/v1/crates/'
AGENT = 'crate-workflows release rehearsal (https://github.com/partsfoundry/crate-workflows)'

# One repository name: no escape, no empty name and, with the check in owner_of, no dot segment.
REPOSITORY = re.compile(r'[A-Za-z0-9_.-]+')


def owner_urls(facts):
    """The GitHub organization URL of each own organization, as a set for exact membership."""
    return frozenset(f'https://github.com/{org}' for org in facts['own_organizations'])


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


def owner_of(url):
    """The owner part of `OWNER/NAME`, or '' when NAME is not one plain repository name."""
    owner, _, name = url.rpartition('/')
    return owner if REPOSITORY.fullmatch(name) and name not in ('.', '..') else ''


def plan(meta, manifest, owners=frozenset(), lookup=crate_exists, skipped=None):
    """{package name: (url, commit, key, value)} for each direct git dependency of `owners` that is
    absent.

    `key` and `value` are the `rev`, `tag` or `branch` its manifest entry names, or two empty
    strings when it names none. The commit is the one this crate's own dependency resolved to (its
    node in cargo's resolve), so a sibling that another dependency pins at a different commit does
    not confuse it. A dependency
    with no version requirement is left alone: `cargo package` drops it (a dev-dependency) or refuses
    it. A versioned git dependency from another owner is named in `skipped`, when given, and left
    for cargo to resolve against crates.io as before.
    """
    here = os.path.realpath(manifest)
    root = next((p for p in meta['packages'] if os.path.realpath(p['manifest_path']) == here), None)
    if root is None:
        raise RuntimeError(f'{manifest} is not a package (a virtual workspace root names none)')
    if root.get('publish') != []:
        raise RuntimeError(f'{root["name"]} may be published, so nothing stands in for its '
                           'dependencies: publish them first')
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
        if owner_of(url) not in owners:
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
        commit = entry[1]
        query = source[len('git+'):].partition('#')[0].partition('?')[2]
        key, sep, value = query.partition('=')
        if key not in ('rev', 'tag', 'branch') or not sep or not value:
            key, value = '', ''
        entry = (url, commit, key, value)
        if out.get(name, entry) != entry:
            raise RuntimeError(f'{name}: two git sources, {out[name]} and {entry}')
        out[name] = entry
    return out


def render(patches):
    lines = ['[patch.crates-io]']
    for name in sorted(patches):
        url, _, key, value = patches[name]
        reference = f', {key} = "{value}"' if key else ''
        lines.append(f'{name} = {{ git = "{url}"{reference} }}')
    return '\n'.join(lines) + '\n'


def selftest():
    import contextlib
    import io
    import shutil
    import tempfile
    import organization_variables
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

    legacy_facts = organization_variables.resolve('partsfoundry', keys=('own_organizations',),
                                                  environ={}).facts
    legacy_owners = owner_urls(legacy_facts)
    for label, url, want in [
            ('nifeos', 'https://github.com/nifeos/x', True),
            ('partsfoundry', 'https://github.com/partsfoundry/x', True),
            ('a .git suffix', 'https://github.com/nifeos/x.git', True),
            ('an owner that a sibling owner prefixes', 'https://github.com/nifeos-fork/x', False),
            ('an owner that ends in a sibling owner', 'https://github.com/not-nifeos/x', False),
            ('part of a sibling owner', 'https://github.com/nife/x', False),
            ('a sibling owner on another host', 'https://example.invalid/nifeos/x', False),
            ('a host that the sibling host prefixes', 'https://github.com.example.invalid/nifeos/x',
             False),
            ('a sibling owner inside a path', 'https://example.invalid/https://github.com/nifeos/x',
             False),
            ('a sibling owner as a user name', 'https://github.com%2Fnifeos@example.invalid/x', False),
            ('a dot segment', 'https://github.com/nifeos/../other/x', False),
            ('a bare dot segment', 'https://github.com/nifeos/..', False),
            ('an escaped slash', 'https://github.com/nifeos/..%2Fother%2Fx', False),
            ('a path below a repository', 'https://github.com/nifeos/x/y', False),
            ('no repository', 'https://github.com/nifeos/', False),
            ('another scheme', 'http://github.com/nifeos/x', False),
            ('another case', 'https://github.com/NifeOS/x', False),
            ('a third owner', 'https://github.com/other/x', False)]:
        check(f'the owner set, {label}', owner_of(url) in legacy_owners, want)
    check('the legacy owner set names two organizations', sorted(legacy_owners),
          ['https://github.com/nifeos', 'https://github.com/partsfoundry'])
    example_owners = owner_urls(organization_variables.resolve(
        'example', keys=('own_organizations',),
        environ={'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'acme,example'}).facts)
    check('the owner set allows acme and example',
          ('https://github.com/acme' in example_owners,
           'https://github.com/example' in example_owners), (True, True))
    check('the owner set refuses nifeos and partsfoundry',
          ('https://github.com/nifeos' in example_owners,
           'https://github.com/partsfoundry' in example_owners), (False, False))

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
        # The second organization of the set, and an owner outside it whose name the first prefixes.
        second = os.path.join(d, 'second')
        other = os.path.join(d, 'org-other')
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
        second_rev = git_crate(os.path.join(second, 'second_sibling'), 'second_sibling', '0.6.0')
        git_crate(os.path.join(other, 'stranger'), 'stranger', '0.1.0')
        crate = os.path.join(d, 'crate')
        os.makedirs(os.path.join(crate, 'src'))
        owner = f'file://{org}'
        owners = frozenset({owner, f'file://{second}'})
        with open(os.path.join(crate, 'Cargo.toml'), 'w') as f:
            f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\npublish = false\n\n[dependencies]\n'
                    f'sibling = {{ version = "0.2.0", git = "{owner}/sibling", rev = "{sibling_rev}" }}\n'
                    f'middle = {{ version = "0.3.0", git = "{owner}/middle" }}\n'
                    f'published_sibling = {{ version = "1.0.0", git = "{owner}/published_sibling" }}\n'
                    f'second_sibling = {{ version = "0.6.0", git = "file://{second}/second_sibling" }}\n'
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
        patches = plan(meta, manifest, owners, lookup=registry, skipped=skipped)
        middle_rev = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=os.path.join(org, 'middle'),
                                    check=True, capture_output=True, text=True).stdout.strip()
        check('the absent siblings are patched, each at the commit the crate itself resolved '
              '(not the one another dependency pins), a renamed dev-dependency by its package, and '
              'an optional one', patches, {'sibling': (f'{owner}/sibling', sibling_rev, 'rev',
                                                       sibling_rev),
                        'optional_sibling': (f'{owner}/optional_sibling', optional_rev, '', ''),
                        'middle': (f'{owner}/middle', middle_rev, '', ''),
                        'second_sibling': (f'file://{second}/second_sibling', second_rev, '', ''),
                        'tester': (f'{owner}/tester', tester_rev, '', '')})
        check('crates.io is asked once per versioned crate of the two organizations', sorted(asked),
              ['middle', 'optional_sibling', 'published_sibling', 'second_sibling', 'sibling', 'tester'])
        check('a versioned git dependency of another owner is named', skipped,
              [f'stranger (file://{other}/stranger)'])
        check('one owner alone patches none of the other', sorted(plan(
            meta, manifest, frozenset({f'file://{second}'}), lookup=registry)), ['second_sibling'])
        check('another owner patches nothing', plan(meta, manifest, frozenset({f'file://{d}/elsewhere'}),
                                                    lookup=registry), {})
        check('the legacy owners are the set, and no fixture is under them',
              plan(meta, manifest, legacy_owners, lookup=registry), {})
        check('the rendered file', render({'sibling': patches['sibling']}),
              f'[patch.crates-io]\nsibling = {{ git = "{owner}/sibling", rev = "{sibling_rev}" }}\n')

        def broken(_):
            raise OSError('timed out')
        try:
            plan(meta, manifest, owners, lookup=broken)
            check('a failed lookup is a failure', 'returned', 'raised')
        except OSError:
            pass

        # The packaged manifest keeps the version and drops the git source. Run offline over a
        # crate whose only dependency is the patched sibling, so no registry is reached.
        with open(manifest, 'w') as f:
            f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                    'license = "MIT"\ndescription = "fixture"\npublish = false\n\n[dependencies]\n'
                    f'sibling = {{ version = "0.2.0", git = "{owner}/sibling", rev = "{sibling_rev}" }}\n')
        config = os.path.join(d, 'patch.toml')
        with open(config, 'w') as f:
            f.write(render(plan(metadata(manifest), manifest, owners, lookup=lambda n: False)))

        # The command itself: the file the step tests for exists only when there is a patch, and a
        # stale one from an earlier call never survives.
        out = os.path.join(d, 'out.toml')

        def command(owners, lookup, *extra):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                code = main(['unpublished_siblings.py', 'patch', manifest, *extra, out],
                            lookup=lookup, owners=owners)
            return code, printed.getvalue()
        code, printed = command(owners, lambda n: False)
        with open(out) as f:
            written = f.read()
        check('an absent sibling writes the file and names it', (code, written, 'sibling is not on '
              'crates.io' in printed), (0, render({'sibling': (f'{owner}/sibling', sibling_rev, 'rev',
                                                               sibling_rev)}), True))
        code, printed = command(owners, lambda n: True)
        check('with nothing to patch the stale file is removed and none is written',
              (code, os.path.exists(out)), (0, False))
        code, printed = command(frozenset({owner.upper()}), lambda n: False)
        check('an owner that differs only in case patches nothing and says so',
              (code, os.path.exists(out), 'differs from the owner only in case' in printed),
              (0, False, True))
        code, printed = command(frozenset({f'file://{d}/elsewhere'}), lambda n: False)
        check('an unrelated owner patches nothing, is named and gets no hint about case',
              (code, os.path.exists(out), f'sibling ({owner}/sibling)' in printed,
               'differs from the owner only in case' in printed), (0, False, True, False))
        code, _ = command(owners, lambda n: False, owner)
        check('a caller that names an owner is a usage error', (code, os.path.exists(out)), (2, False))

        def run_main(**kwargs):
            so, se = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
                code = main(['unpublished_siblings.py', 'patch', manifest, out], **kwargs)
            return code, so.getvalue(), se.getvalue()

        code, so, _ = run_main(facts={'own_organizations': ('acme',)}, lookup=lambda n: False)
        check('a facts owner set names its owner in the skipped notices, and not nifeos',
              (code, 'https://github.com/acme' in so, 'nifeos' in so), (0, True, False))
        code, so, _ = run_main(environ={'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'acme'},
                               lookup=lambda n: False)
        check('the own organizations variable names its owner in the skipped notices, and not nifeos',
              (code, 'https://github.com/acme' in so, 'nifeos' in so), (0, True, False))
        code, _, se = run_main(environ={'GITHUB_REPOSITORY': 'example/x'}, lookup=lambda n: False)
        check('a missing variable returns 1 naming the variable, organization, docs page and not '
              'guessing', (code,
                           'unpublished_siblings: CRATE_WORKFLOWS_OWN_ORGANIZATIONS is not set for '
                           'organization example' in se,
                           'docs/organization-variables.md' in se, '; not guessing' in se),
              (1, True, True, True))

        # A crate that may be published: refused, and the file of an earlier call is gone with it.
        command(owners, lambda n: False)
        with open(manifest) as f:
            held = f.read()
        for key in ('', 'publish = ["a-registry"]\n'):
            with open(manifest, 'w') as f:
                f.write(held.replace('publish = false\n', key))
            code, printed = command(owners, lambda n: False)
            check(f'a crate that may be published is refused ({key.strip() or "no publish key"})',
                  (code, os.path.exists(out), 'may be published' in printed), (1, False, True))
        with open(manifest, 'w') as f:
            f.write(held)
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

        # A sibling pinned by a tag, by a branch or by nothing: the patch must name the reference the
        # manifest does, or cargo reads it as a different source and changes Cargo.lock.
        for kind, key, value in [('tag', 'tag', 'v0.2.0'), ('branch', 'branch', 'feature'),
                                 ('no', '', '')]:
            name = f'{kind}_sibling'
            pinned = os.path.join(org, name)
            pinned_rev = git_crate(pinned, name, '0.2.0')
            if key:
                sh(pinned, 'git', key, value)
            reference = f', {key} = "{value}"' if key else ''
            fixture = os.path.join(d, f'{kind}_crate')
            os.makedirs(os.path.join(fixture, 'src'))
            fixture_manifest = os.path.join(fixture, 'Cargo.toml')
            with open(fixture_manifest, 'w') as f:
                f.write('[package]\nname = "crate_under_test"\nversion = "0.1.0"\nedition = "2021"\n'
                        'license = "MIT"\ndescription = "fixture"\npublish = false\n\n[dependencies]\n'
                        f'{name} = {{ version = "0.2.0", git = "{owner}/{name}"{reference} }}\n')
            with open(os.path.join(fixture, 'src', 'lib.rs'), 'w') as f:
                f.write(f'pub fn seven() -> u8 {{ {name}::sibling() }}\n')
            patches = plan(metadata(fixture_manifest), fixture_manifest, owners, lookup=lambda n: False)
            check(f'a sibling with {kind} reference keeps what its manifest names', patches,
                  {name: (f'{owner}/{name}', pinned_rev, key, value)})
            rendered = render(patches)
            check(f'the rendered file, {kind} reference', rendered,
                  f'[patch.crates-io]\n{name} = {{ git = "{owner}/{name}"{reference} }}\n')
            config = os.path.join(d, f'{kind}-patch.toml')
            with open(config, 'w') as f:
                f.write(rendered)
            sh(fixture, 'git', 'init', '-q')
            commit(fixture, 'crate')
            lock = os.path.join(fixture, 'Cargo.lock')
            with open(lock, 'rb') as f:
                lock_before = f.read()
            run = subprocess.run(['cargo', 'package', '--offline', '--config', config,
                                  '--manifest-path', fixture_manifest,
                                  '--target-dir', os.path.join(d, f'{kind}-target')],
                                 capture_output=True, text=True, check=False)
            with open(lock, 'rb') as f:
                lock_after = f.read()
            check(f'the rehearsal packages and leaves Cargo.lock unchanged, {kind} reference',
                  (run.returncode, lock_after == lock_before), (0, True))
            if run.returncode:
                print(run.stderr)
    print('unpublished_siblings selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv, lookup=crate_exists, owners=None, facts=None, environ=None):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 4 or argv[1] != 'patch':
        print(__doc__, file=sys.stderr)
        return 2
    manifest, out = argv[2], argv[3]
    skipped = []
    if os.path.exists(out):
        os.remove(out)
    if owners is None:
        if facts is None:
            import organization_variables
            org = organization_variables.org_from(environ)
            try:
                facts = organization_variables.resolve(
                    org, keys=('own_organizations',), environ=environ).facts
            except organization_variables.VariableError as e:
                print(f'unpublished_siblings: {e}; not guessing', file=sys.stderr)
                return 1
        owners = owner_urls(facts)
    try:
        patches = plan(metadata(manifest), manifest, owners, lookup=lookup, skipped=skipped)
    except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
        print(f'unpublished_siblings: {e}; not guessing', file=sys.stderr)
        return 1
    named = ' and '.join(sorted(owners))
    lowered = {owner.lower() for owner in owners}
    for entry in skipped:
        hint = ''
        if owner_of(entry.partition('(')[2].rstrip(')')).lower() in lowered:
            hint = ' Its URL differs from the owner only in case; write the owner as GitHub does.'
        print(f'::notice::{entry} is a git dependency from outside {named}; the rehearsal leaves '
              f'it to crates.io.{hint}')
    if not patches:
        print('==> every git dependency of the own organizations is on crates.io, or there is none')
        return 0
    with open(out, 'w') as f:
        f.write(render(patches))
    for name in sorted(patches):
        url, commit, _, _ = patches[name]
        print(f'::notice::{name} is not on crates.io; the rehearsal builds it from {url} at {commit}. '
              f'A real publish needs {name} published first.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
