#!/usr/bin/env python3
"""Check that crates.io's copy of each dependency of ours is ours (names provisional).

    python3 helpers/own_dependency_owners.py refuse MANIFEST
    python3 helpers/own_dependency_owners.py report MANIFEST
    python3 helpers/own_dependency_owners.py --selftest

`cargo publish` keeps only a dependency's version requirement, so a published crate takes the package
of that name from crates.io, whatever source the repository builds with. The release workflow's
`gate` job runs this before `tag`.

THE RULE. The dependencies are those of the package at MANIFEST in `cargo metadata --no-deps`, of
every kind, with a version requirement. One is judged when it comes by path, so the repository holds
its source, or when `helpers/own-crates.txt` names its package. It is a finding when:

  - crates.io has no package of that name: it is published first;
  - an owner of the package is not in `CRATE_WORKFLOWS_CRATES_IO_OWNERS` (the organization
    variable, see `docs/organization-variables.md`; `helpers/crates-io-owners.txt` stays the
    legacy fallback for a legacy organization): the package is not ours.

A git dependency is left to `helpers/publishable_dependencies.py`, which refuses each one that the
package would keep. A package with fewer owners than the list is ours still.

The version is not compared: when crates.io has our package but no version that meets the
requirement, `cargo publish` fails after the tag, and a new dispatch at the same commit finishes the
release once that version is there (`helpers/existing_tag.py`). Who published a version is not read:
a version from before the package was ours passes.

MODES. `refuse` is for a real publish: each finding prints as an `::error::` workflow command, and
the exit code is 1. `report` is for a rehearsal or a tag-only run: each prints as a `::warning::`,
and the exit code is 0.

EXIT CODES. 0: no finding, or `report`. 1: `refuse` with a finding. 2: a usage error, or, in
`refuse`, an answer that could not be had: a MANIFEST that cargo cannot read, an empty list of our
crates or owners, or a crates.io that does not answer. `report` prints that as a warning.
"""

import contextlib
import http.client
import io
import os
import sys
import tempfile

import crates_io_owners
import organization
import organization_variables
import publishable_dependencies

USAGE = ('usage: own_dependency_owners.py refuse MANIFEST\n'
         '       own_dependency_owners.py report MANIFEST\n'
         '       own_dependency_owners.py --selftest')


def judged(package, own):
    """The packages to look up, sorted: a versioned path dependency, or a plain one of ours."""
    out = set()
    for dep in package['dependencies']:
        if (dep.get('source') or '').startswith('git+'):
            continue
        by_path = dep.get('path') and dep['req'] != '*'
        if by_path or (dep.get('source') and dep['name'] in own):
            out.add(dep['name'])
    return sorted(out)


def findings(names, wanted, lookup):
    out = []
    for name in names:
        present = lookup(name)
        if not present:
            out.append(f'crates.io has no package {name}, which this crate depends on. '
                       f'Publish {name} first.')
            continue
        strangers = crates_io_owners.missing(present, wanted)
        if strangers:
            out.append(f'the package {name} on crates.io has an owner that is not ours: '
                       f'{", ".join(strangers)}. A published crate would take its code from there. '
                       f'Rename the dependency, or have the owner removed.')
    return out


def look_up(name):
    return crates_io_owners.current_owners(name, attempts=3, wait_seconds=5)


def main(argv, lookup=look_up, environ=None):
    environ = os.environ if environ is None else environ
    if len(argv) != 2 or argv[0] not in ('refuse', 'report'):
        print(USAGE, file=sys.stderr)
        return 2
    mode, manifest = argv
    try:
        own = organization.own_crate_names()
        if not own:
            raise RuntimeError('helpers/own-crates.txt names no crate, or cannot be read')
        names = judged(publishable_dependencies.metadata(manifest), own)
        found = findings(names, crates_io_owners.owners_for(
            organization_variables.org_from(environ), environ=environ), lookup)
    except (RuntimeError, OSError, ValueError, KeyError, http.client.HTTPException) as e:
        text = publishable_dependencies.one_line(f'{manifest}: {e}')
        if mode == 'report':
            print(f'::warning::own_dependency_owners could not judge {text}')
            return 0
        print(f'::error::own_dependency_owners could not judge {text}')
        return 2
    command = 'error' if mode == 'refuse' else 'warning'
    for text in found:
        print(f'::{command}::{manifest}: {text}')
    if not found:
        print(f'==> {manifest}: every package of ours it takes from crates.io is ours: {", ".join(names) or "none"}')
        return 0
    return 1 if mode == 'refuse' else 0


def selftest():
    os.environ['CARGO_NET_OFFLINE'] = 'true'
    team = 'github:partsfoundry:crate-maintainers'
    ours = ['calef', team]
    git = 'git = "https://github.com/partsfoundry/byte_glob", rev = "' + '0' * 40 + '"'

    def check(case, cond, got):
        if not cond:
            raise AssertionError(f'{case}: got {got!r}')

    def broken(name):
        raise OSError(f'no answer for {name}')

    def dropped(name):
        raise http.client.IncompleteRead(b'')

    with tempfile.TemporaryDirectory() as d:
        def write(rel, text):
            path = os.path.join(d, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                f.write(text)
            return path

        write('member/src/lib.rs', '')
        write('member/Cargo.toml', '[package]\nname = "member"\nversion = "0.1.0"\n')
        write('crate/src/lib.rs', '')

        def run(deps, owners, mode='refuse', table='dependencies', environ=None):
            manifest = write('crate/Cargo.toml',
                             f'[package]\nname = "crate_here"\nversion = "0.1.0"\n[{table}]\n{deps}\n')
            asked = []

            def lookup(name):
                asked.append(name)
                return owners(name) if callable(owners) else owners
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([mode, manifest], lookup=lookup,
                            environ={} if environ is None else environ)
            return code, asked, out.getvalue()

        plain, path = 'byte_glob = "0.1"', 'member = { path = "../member", version = "0.1" }'
        for name, deps in (('byte_glob', plain), ('member', path),
                           ('byte_glob', 'renamed = { package = "byte_glob", version = "0.1" }')):
            for table in ('dependencies', 'build-dependencies', 'dev-dependencies',
                          "target.'cfg(unix)'.dependencies"):
                case = f'{table}: {deps}'
                got = run(deps, ours, table=table)
                check(f'{case}, ours', got[0] == 0 and got[1] == [name], got)
                got = run(deps, ['Calef'], table=table)
                check(f'{case}, one owner of ours', got[0] == 0, got)
                got = run(deps, ours + ['someone'], table=table)
                check(f'{case}, a stranger beside us', got[0] == 1 and 'not ours: someone' in got[2], got)
                got = run(deps, [], table=table)
                check(f'{case}, no such package', got[0] == 1 and f'Publish {name} first' in got[2], got)
        for case, owners in (('a stranger', ['someone']), ('no package', []), ('no answer', broken),
                             ('a dropped response', dropped)):
            got = run(plain, owners, mode='report')
            check(f'report, {case}', got[0] == 0 and got[2].startswith('::warning::'), got)
        for case, owners in (('no answer', broken), ('a dropped response', dropped)):
            got = run(plain, owners)
            check(f'refuse, {case}', got[0] == 2 and got[2].startswith('::error::'), got)
        for deps in ('serde = "1"', f'byte_glob = {{ {git} }}', 'member = { path = "../member" }'):
            got = run(deps, broken)
            check(f'{deps} is not looked up', got[0] == 0 and got[1] == [], got)
        got = run(plain, ours + ['extra'], environ={
            'CRATE_WORKFLOWS_CRATES_IO_OWNERS':
                'calef,github:partsfoundry:crate-maintainers,extra'})
        check('refuse uses the owners in CRATE_WORKFLOWS_CRATES_IO_OWNERS', got[0] == 0, got)
        got = run(plain, ours, environ={'GITHUB_REPOSITORY': 'example/x'})
        check('refuse with a missing owners variable returns 2 naming the variable, organization and docs page',
              (got[0], '::error::' in got[2], 'CRATE_WORKFLOWS_CRATES_IO_OWNERS' in got[2],
               'example' in got[2], 'docs/organization-variables.md' in got[2]),
              (2, True, True, True, True))
        got = run(plain, ours, mode='report', environ={'GITHUB_REPOSITORY': 'example/x'})
        check('report with a missing owners variable returns 0 with a warning naming them',
              (got[0], '::warning::' in got[2], 'CRATE_WORKFLOWS_CRATES_IO_OWNERS' in got[2],
               'example' in got[2], 'docs/organization-variables.md' in got[2]),
              (0, True, True, True, True))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(['refuse', os.path.join(d, 'absent', 'Cargo.toml')], lambda name: ours,
                        environ={})
        check('a manifest cargo cannot read', code == 2, (code, out.getvalue()))
        listed, organization.own_crate_names = organization.own_crate_names, dict
        try:
            got = run(plain, ours)
        finally:
            organization.own_crate_names = listed
        check('an empty list of our crates', got[0] == 2 and got[1] == [], got)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        check('usage', main(['held', 'x'], environ={}) == 2, err.getvalue())
    print('own_dependency_owners selftest: ok')
    return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    sys.exit(main(sys.argv[1:]))
