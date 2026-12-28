#!/usr/bin/env python3
"""Add a crate's crates.io owners after its first publish (names provisional).

    python3 helpers/crates_io_owners.py plan MANIFEST   # says what a first publish would add; no credential
    python3 helpers/crates_io_owners.py add MANIFEST    # adds the missing owners; needs CARGO_REGISTRY_TOKEN
    python3 helpers/crates_io_owners.py --selftest

crates.io makes the account behind the first-publish token the crate's only owner. The owners every
crate carries come from the organization's `CRATE_WORKFLOWS_CRATES_IO_OWNERS` variable (see
`docs/organization-variables.md`), with `helpers/crates-io-owners.txt` as the legacy fallback for a
legacy organization. `add` runs `cargo owner --add` for each owner the crate lacks, with the token
in CARGO_REGISTRY_TOKEN (the change-owners scope). It skips an owner already present, because
crates.io refuses adding one twice.
"""

import json
import os
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request

OWNERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crates-io-owners.txt')
AGENT = 'partsfoundry-crate-workflows crates-io-owners (https://github.com/partsfoundry/crate-workflows)'
API = 'https://crates.io/api/v1/crates/'
TOKEN_VARIABLE = 'CARGO_REGISTRY_TOKEN'


def read_owners(path):
    """The owners in file order; blank lines and `#` lines are ignored."""
    owners = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                owners.append(line)
    if not owners:
        raise ValueError(f'{path} lists no owners')
    return owners


def owners_for(org, environ=None, explicit=None):
    """The organization's crates.io owners, from CRATE_WORKFLOWS_CRATES_IO_OWNERS or the legacy file."""
    import organization_variables
    return organization_variables.resolve(
        org, keys=('crates_io_owners',), explicit=explicit, environ=environ).facts['crates_io_owners']


def crate_name(manifest):
    with open(manifest, 'rb') as f:
        name = tomllib.load(f).get('package', {}).get('name', '')
    if not name:
        raise ValueError(f'{manifest} names no package')
    return name


def current_owners(name, attempts=6, wait_seconds=10):
    """The owners' logins on crates.io. A 404 is `[]` only on the last attempt, because the crate
    may have been published seconds ago; a 5xx, a 429 or a network error retries too."""
    req = urllib.request.Request(API + name + '/owners', headers={'User-Agent': AGENT})
    for attempt in range(1, attempts + 1):
        last = attempt == attempts
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return [u['login'] for u in json.load(r).get('users', [])]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                if last:
                    return []
            elif e.code == 429 or e.code >= 500:
                if last:
                    raise
            else:
                raise
        except (urllib.error.URLError, OSError):
            if last:
                raise
        time.sleep(wait_seconds)
    return []


def missing(wanted, present):
    """The entries of `wanted` not in `present`; crates.io compares without case."""
    have = {p.lower() for p in present}
    return [w for w in wanted if w.lower() not in have]


def add(name, wanted, lookup, run):
    """Add each missing owner, trying all of them; returns the owners not added."""
    present = lookup(name)
    lacking = missing(wanted, present)
    for owner in wanted:
        if owner not in lacking:
            print(f'==> {name} already has {owner}')
    failed = []
    for owner in lacking:
        code = run(['cargo', 'owner', '--add', owner, name])
        if code == 0:
            print(f'==> added {owner}')
        else:
            print(f'==> could not add {owner} (cargo exit {code})')
            failed.append(owner)
    return failed


def plan(name, wanted, lookup):
    present = lookup(name)
    if not present:
        print(f'{name} is not on crates.io; its first publish would add: {", ".join(wanted)}')
        return
    lacking = missing(wanted, present)
    print(f'{name} has these owners: {", ".join(present)}')
    if lacking:
        print(f'a first publish would have added: {", ".join(lacking)}')
    else:
        print(f'{name} already has every owner')


def token_present(environ):
    return bool(environ.get(TOKEN_VARIABLE, ''))


def main(argv, environ=None, run=None, lookup=None):
    import organization_variables
    environ = os.environ if environ is None else environ
    run = run or (lambda argv: subprocess.run(argv).returncode)
    lookup = lookup or current_owners
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 3 or argv[1] not in ('plan', 'add'):
        print(__doc__, file=sys.stderr)
        return 2
    if argv[1] == 'plan':
        try:
            plan(crate_name(argv[2]),
                 owners_for(organization_variables.org_from(environ), environ=environ), lookup)
        except Exception as e:  # noqa: BLE001 (the rehearse step tolerates any failure)
            print(f'crates_io_owners: {e}', file=sys.stderr)
            return 1
        return 0
    if not token_present(environ):
        print(f'{TOKEN_VARIABLE} is empty: the first-publish token is needed to add owners',
              file=sys.stderr)
        return 1
    try:
        name = crate_name(argv[2])
        failed = add(name, owners_for(organization_variables.org_from(environ), environ=environ),
                     lookup, run)
    except Exception as e:  # noqa: BLE001 (any failure is one red step)
        print(f'crates_io_owners: {e}', file=sys.stderr)
        return 1
    if not failed:
        return 0
    print(f'{name} is published, but these owners were not added: {", ".join(failed)}. Add each by '
          'hand with the same token, before it is deleted:')
    for owner in failed:
        print(f'cargo owner --add {owner} {name}')
    return 1


def selftest():
    import contextlib
    import io
    import tempfile
    import organization_variables
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want}, got {got}')

    def raises(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return True
        return False

    team = 'github:partsfoundry:crate-maintainers'
    both = ['calef', team]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'owners.txt')
        open(path, 'w').write('# note\n\n  calef  \n')
        check('read_owners strips and skips', read_owners(path), ['calef'])
        open(path, 'w').write('# only a comment\n\n')
        check('read_owners on an all-comment file raises', raises(read_owners, path), True)
        check('the shipped file lists the team', team in read_owners(OWNERS_FILE), True)
        check('missing ignores case',
              missing(both, ['CALEF', 'github:PartsFoundry:Crate-Maintainers']), [])

        calls = []

        def record(argv):
            calls.append(argv)
            return 0
        check('add with none present returns nothing', add('c', both, lambda n: [], record), [])
        check('add runs each owner in order', calls,
              [['cargo', 'owner', '--add', 'calef', 'c'], ['cargo', 'owner', '--add', team, 'c']])
        calls.clear()
        add('c', both, lambda n: ['calef'], record)
        check('add skips an owner already present', calls, [['cargo', 'owner', '--add', team, 'c']])
        calls.clear()

        def failing(argv):
            calls.append(argv)
            return 101 if argv[3] == 'calef' else 0
        check('add returns the owners not added', add('c', both, lambda n: [], failing), ['calef'])
        check('add tries every owner after a failure', len(calls), 2)

        manifest = os.path.join(d, 'Cargo.toml')
        open(manifest, 'w').write('[package]\nname = "demo"\nversion = "0.1.0"\n')
        check('crate_name reads the package name', crate_name(manifest), 'demo')
        ran = []
        code = main(['x', 'add', manifest], environ={}, run=lambda a: ran.append(a) or 0,
                    lookup=lambda n: [])
        check('add without a token exits 1', code, 1)
        check('and runs nothing', ran, [])
        check('token_present is false when unset', token_present({}), False)
        check('token_present is false when empty', token_present({TOKEN_VARIABLE: ''}), False)
        check('owners_for reads the organization variable',
              owners_for('example', environ={'CRATE_WORKFLOWS_CRATES_IO_OWNERS':
                                             'calef, github:example:team'}),
              ('calef', 'github:example:team'))
        check('owners_for falls back to the legacy file for a legacy organization',
              owners_for('partsfoundry', environ={}), ('calef', team))
        try:
            owners_for('example', environ={})
            check('owners_for refuses a missing variable', 'returned', 'VariableError')
        except organization_variables.VariableError as e:
            text = str(e)
            check('the missing variable error names the variable, organization and docs page',
                  ('CRATE_WORKFLOWS_CRATES_IO_OWNERS' in text, 'example' in text,
                   'docs/organization-variables.md' in text), (True, True, True))
        ran = []
        with contextlib.redirect_stdout(io.StringIO()):
            code = main(['x', 'add', manifest],
                        environ={TOKEN_VARIABLE: 't', 'CRATE_WORKFLOWS_CRATES_IO_OWNERS': 'someone'},
                        run=lambda a: ran.append(a) or 0, lookup=lambda n: [])
        check('add uses the variable owners', (code, ran),
              (0, [['cargo', 'owner', '--add', 'someone', 'demo']]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(['x', 'plan', manifest],
                        environ={'CRATE_WORKFLOWS_CRATES_IO_OWNERS': 'someone'},
                        lookup=lambda n: ['calef'])
        check('plan uses the variable owners',
              (code, 'a first publish would have added: someone' in out.getvalue()), (0, True))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(['x', 'plan', manifest], environ={'GITHUB_REPOSITORY': 'example/x'},
                        lookup=lambda n: ['calef'])
        text = err.getvalue()
        check('plan with a missing variable returns 1 naming the variable, organization and docs page',
              (code, 'CRATE_WORKFLOWS_CRATES_IO_OWNERS' in text, 'example' in text,
               'docs/organization-variables.md' in text), (1, True, True, True))
        open(manifest, 'w').write('[workspace]\n')
        check('crate_name without [package] raises', raises(crate_name, manifest), True)
    print('crates_io_owners selftest %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
