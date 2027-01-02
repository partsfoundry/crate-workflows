#!/usr/bin/env python3
"""Decide at run time whether a dependency is one of our own crates (names provisional).

    python3 helpers/own_crates.py --selftest

A dependency is one of our own crates only when all of these hold at run time:

  1. its repository belongs to one of our organizations: its owner is in
     `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` or `organization.owns` counts it (the judging owner,
     `template.repository` and `repositories_elsewhere`);
  2. that repository's own `.github/repository-settings.toml`, read on its default branch, parses
     and gives a crate profile: `published-crate` or `unpublished-crate`;
  3. for a plain crates.io requirement, crates.io has the package, its `repository` field names a
     GitHub repository that satisfies conditions 1 and 2, and crates.io lists at least one owner
     and every owner is in the organization's `CRATE_WORKFLOWS_CRATES_IO_OWNERS` value (compared
     without case).

A `git` entry without a `version` needs conditions 1 and 2 only. A `git` entry with a `version` is
approved when its repository passes conditions 1 and 2 and either crates.io has no package of that
name or the crates.io package passes the plain crates.io conditions. A `path` entry on a workspace
member with a `version` is approved when `versioned_package` is ok; the member is in the repository
being judged, so conditions 1 and 2 are not read for it. A dependency entry with a `path` that is
not a workspace member, or with `registry` or `registry-index`, is not approved as an own crate.

Any failed or missing answer is not approved: a network or API failure, a missing or invalid
settings file, a profile that is not a crate profile, a crates.io package whose repository field is
not ours, an owners read that fails, or no owners. The labeler prints one notice on standard error
for each new dependency held for a reason other than `NOT_OURS`:
`architect-label-rules: own crate <package>: <reason>`.

Name: provisional, from partsfoundry/crate-workflows#667. The module, its public names and its
members are provisional until calef's naming pass.
"""

import re
import sys

import crates_io_owners
import organization
import organization_variables
import repository_settings
import settings_homepage

# A git dependency URL on GitHub. The whole URL must match, and organization.owns judges the two
# halves exactly, so a look-alike organization or repository is not ours.
GITHUB_GIT_URL = re.compile(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?')
# The keys that leave a dependency a plain crates.io requirement.
PLAIN_REQUIREMENT_KEYS = frozenset({'version', 'features', 'default-features', 'default_features',
                                    'optional'})

CRATE_PROFILES = ('published-crate', 'unpublished-crate')
NOT_OURS = 'not one of our organizations'
_UNREADABLE = 'cannot read its settings file: '


class OwnCrates:
    """The run-time own-crate check, with its repository, package and answer caches."""

    def __init__(self, judging, template, own_organizations, owners, owners_error=None,
                 fetch_settings=repository_settings.fetch, fetch_crate=settings_homepage.crates_io,
                 fetch_owners=None):
        self.judging = judging
        self.template = template
        self.own_organizations = tuple(own_organizations)
        self.owners = owners
        self.owners_error = owners_error
        self.fetch_settings = fetch_settings
        self.fetch_crate = fetch_crate
        if fetch_owners is None:
            fetch_owners = lambda name: crates_io_owners.current_owners(
                name, attempts=2, wait_seconds=2)
        self.fetch_owners = fetch_owners
        self.notes = {}
        self._repositories = {}
        self._package_states = {}
        self._named_repositories = {}
        self._packages = {}
        self._versioned_packages = {}

    def repository(self, owner, name):
        """(ok, reason) for conditions 1 and 2 on the repository `owner/name`."""
        key = (str(owner), str(name))
        if key in self._repositories:
            return self._repositories[key]
        if not (any(str(owner).lower() == str(org).lower() for org in self.own_organizations)
                or organization.owns(owner, name, self.judging, self.template)):
            result = (False, NOT_OURS)
        else:
            try:
                text = self.fetch_settings(f'{owner}/{name}')
                data = repository_settings.parse(text)
                profile = data['profile']
            except Exception as e:  # noqa: BLE001 (any failed read holds the dependency)
                result = (False, f'{_UNREADABLE}{e}')
            else:
                if profile not in CRATE_PROFILES:
                    result = (False, f'profile is {profile!r}, not a crate profile')
                else:
                    result = (True, '')
        self._repositories[key] = result
        return result

    def package_state(self, package):
        """(state, reason): state is 'ours', 'missing', 'third-party' or 'unavailable'."""
        if package in self._package_states:
            return self._package_states[package]
        try:
            present, repository = self.fetch_crate(package)
        except Exception as e:  # noqa: BLE001 (any failed lookup holds the dependency)
            result = ('unavailable', f'crates.io could not answer about {package}: {e}')
        else:
            if not present:
                result = ('missing', f'crates.io has no package {package}')
            else:
                slug = settings_homepage.github_slug(repository)
                if slug is None:
                    result = ('third-party', NOT_OURS)
                else:
                    owner, name = slug.split('/', 1)
                    ok, reason = self.repository(owner, name)
                    if ok:
                        result = ('ours', '')
                    elif reason.startswith(_UNREADABLE):
                        result = ('unavailable', reason)
                    else:
                        result = ('third-party', reason)
        self._package_states[package] = result
        return result

    def named_repository(self, package):
        """True when one of our organizations has a repository named `package` with a crate
        profile. A failed settings read raises RuntimeError."""
        if package in self._named_repositories:
            return self._named_repositories[package]
        candidates = []
        for org in (*self.own_organizations, self.judging):
            if str(org).lower() not in {str(seen).lower() for seen in candidates}:
                candidates.append(org)
        for org in candidates:
            repo = f'{org}/{package}'
            try:
                text = self.fetch_settings(repo)
            except repository_settings.Missing:
                continue
            except Exception as e:  # noqa: BLE001 (a failed read raises RuntimeError below)
                raise RuntimeError(f'{repo}: {_UNREADABLE}{e}') from e
            try:
                data = repository_settings.parse(text)
            except Exception as e:  # noqa: BLE001 (a parse failure raises RuntimeError below)
                raise RuntimeError(f'{repo}: {_UNREADABLE}{e}') from e
            if data['profile'] in CRATE_PROFILES:
                self._named_repositories[package] = True
                return True
        self._named_repositories[package] = False
        return False

    def package(self, package):
        """(ok, reason) for a plain crates.io requirement on `package`."""
        if package in self._packages:
            return self._packages[package]
        state, reason = self.package_state(package)
        if state != 'ours':
            result = (False, reason)
        elif self.owners is None:
            result = (False, f'CRATE_WORKFLOWS_CRATES_IO_OWNERS could not be read: '
                             f'{self.owners_error}')
        else:
            try:
                present = self.fetch_owners(package)
            except Exception as e:  # noqa: BLE001 (a failed owners read holds the dependency)
                result = (False, f'crates.io owners could not be read: {e}')
            else:
                if not present:
                    result = (False, 'crates.io lists no owners')
                else:
                    strangers = crates_io_owners.missing(present, self.owners)
                    if strangers:
                        result = (False, f'crates.io owners not ours: {", ".join(strangers)}')
                    else:
                        result = (True, '')
        self._packages[package] = result
        return result

    def versioned_package(self, package):
        """(ok, reason) for a package that a published crate would take from crates.io: approved
        when crates.io has no package of that name, else the plain crates.io answer."""
        if package in self._versioned_packages:
            return self._versioned_packages[package]
        state, _ = self.package_state(package)
        if state == 'missing':
            result = (True, '')
        else:
            result = self.package(package)
        if not result[0] and result[1] != NOT_OURS:
            self.notes[package] = result[1]
        self._versioned_packages[package] = result
        return result

    def _approves(self, spec, package):
        if isinstance(spec, str):
            return self.package(package)
        if not isinstance(spec, dict) or 'path' in spec:
            return (False, NOT_OURS)
        git_url = spec.get('git')
        if git_url is not None:
            if not isinstance(git_url, str):
                return (False, NOT_OURS)
            match = GITHUB_GIT_URL.fullmatch(git_url)
            if match is None or {'registry', 'registry-index'} & set(spec):
                return (False, NOT_OURS)
            ok, reason = self.repository(match.group(1), match.group(2))
            if not ok:
                return (False, reason)
            if 'version' in spec:
                return self.versioned_package(package)
            return (True, '')
        if set(spec) - {'package'} <= PLAIN_REQUIREMENT_KEYS:
            return self.package(package)
        return (False, NOT_OURS)

    def approves(self, spec, package):
        """True when `spec` on `package` is one of our own crates, recording a hold note for any
        refusal other than `NOT_OURS`."""
        ok, reason = self._approves(spec, package)
        if not ok and reason != NOT_OURS:
            self.notes[package] = reason
        return ok


def selftest():
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    template = {'organization': 'partsfoundry', 'repository': 'partsfoundry/crate-workflows',
                'repositories_elsewhere': ['nifeos/moho_abi']}
    team = 'github:partsfoundry:crate-maintainers'
    our_owners = ('calef', team)
    missing = object()

    def profile(name):
        return f'profile = "{name}"\n'

    def build(judging='partsfoundry', own_organizations=('partsfoundry', 'nifeos'),
              owners=our_owners, owners_error=None, settings=None, crates=None,
              crate_owners=None):
        settings = {} if settings is None else settings
        crates = {} if crates is None else crates
        crate_owners = {} if crate_owners is None else crate_owners
        calls = {'settings': [], 'crate': [], 'owners': []}

        def fetch_settings(repo):
            calls['settings'].append(repo)
            value = settings.get(repo, missing)
            if value is missing:
                raise repository_settings.Missing(f'{repo} has no settings file')
            if isinstance(value, Exception):
                raise value
            return value

        def fetch_crate(name):
            calls['crate'].append(name)
            value = crates.get(name, (False, None))
            if isinstance(value, Exception):
                raise value
            return value

        def fetch_owners(name):
            calls['owners'].append(name)
            value = crate_owners.get(name, [])
            if isinstance(value, Exception):
                raise value
            return value

        own = OwnCrates(judging, template, own_organizations, owners, owners_error,
                        fetch_settings=fetch_settings, fetch_crate=fetch_crate,
                        fetch_owners=fetch_owners)
        return own, calls

    git_byte_glob = {'git': 'https://github.com/partsfoundry/byte_glob', 'rev': 'a'}
    git_byte_glob_version = dict(git_byte_glob, version='0.1')
    git_static_elf = {'git': 'https://github.com/partsfoundry/static_elf', 'rev': 'a'}
    git_static_elf_version = dict(git_static_elf, version='0.1')
    base_settings = {
        'partsfoundry/byte_glob': profile('unpublished-crate'),
        'partsfoundry/static_elf': profile('published-crate'),
        'example/byte_glob': profile('unpublished-crate'),
    }

    # Approved cases.
    own, calls = build(settings=base_settings)
    expect('a git dependency without a version on an unpublished own repository is approved',
           own.approves(git_byte_glob, 'byte_glob'), True)
    expect('and its repository is cached', calls['settings'].count('partsfoundry/byte_glob'), 1)
    expect('a git dependency with a version on a package crates.io lacks is approved',
           own.approves(git_byte_glob_version, 'byte_glob'), True)
    expect('a git dependency with a version on a published own package is approved',
           own.approves(git_static_elf_version, 'static_elf'), True)
    own_static, calls_static = build(
        settings=base_settings,
        crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
        crate_owners={'static_elf': ['calef', team]})
    expect('a plain crates.io requirement on a published own package is approved',
           own_static.approves('0.1', 'static_elf'), True)
    expect('the same package named again costs one read',
           (own_static.approves({'version': '0.2'}, 'static_elf'),
            calls_static['crate'].count('static_elf'), calls_static['owners'].count('static_elf')),
           (True, 1, 1))
    own_case, _ = build(
        settings=base_settings,
        crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
        crate_owners={'static_elf': ['CALEF', 'github:PartsFoundry:Crate-Maintainers']})
    expect('owners are compared without case',
           own_case.approves('0.1', 'static_elf'), True)
    own_adopter, calls_adopter = build(
        judging='example', own_organizations=('example',),
        settings={'example/byte_glob': profile('unpublished-crate'),
                  'partsfoundry/byte_glob': profile('unpublished-crate')})
    expect('an adopter approves its own organization repository',
           own_adopter.approves({'git': 'https://github.com/example/byte_glob', 'rev': 'a',
                                 'version': '0.1'}, 'byte_glob'), True)
    expect('an adopter refuses the template organization repository',
           own_adopter.approves(git_byte_glob, 'byte_glob'), False)
    expect('a NOT_OURS refusal leaves no note', own_adopter.notes, {})

    # Refused cases.
    own, _ = build(settings={'calef/rsext4': profile('published-crate')})
    expect('an owner outside our organizations is not ours',
           own.approves({'git': 'https://github.com/calef/rsext4', 'rev': 'a'}, 'rsext4'), False)
    expect('and it leaves no note', own.notes, {})
    for bad_profile in ('program', 'not-rust'):
        own, _ = build(settings={'partsfoundry/thing': profile(bad_profile)})
        expect(f'a settings profile {bad_profile} is refused',
               own.approves({'git': 'https://github.com/partsfoundry/thing', 'rev': 'a'},
                            'thing'), False)
        expect(f'a settings profile {bad_profile} leaves a note',
               own.notes.get('thing'), f"profile is {bad_profile!r}, not a crate profile")
    own, _ = build(settings=base_settings,
                   crates={'rsext4': (True, 'https://github.com/Starry-OS/rsext4')})
    expect('a crates.io package whose repository field is not ours is refused',
           own.approves('0.1', 'rsext4'), False)
    expect('and it leaves no note', own.notes, {})
    own, _ = build(settings=base_settings,
                   crates={'rsext4': (True, 'https://github.com/Starry-OS/rsext4')})
    expect('a git entry with a version whose crates.io package is another repository is refused',
           own.approves(git_static_elf_version, 'rsext4'), False)
    own, _ = build(settings=base_settings,
                   crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
                   crate_owners={'static_elf': ['calef', team, 'someone']})
    expect('a crates.io package with a stranger owner is refused',
           own.approves('0.1', 'static_elf'), False)
    expect('and the stranger is named', own.notes.get('static_elf'),
           'crates.io owners not ours: someone')
    own, _ = build(settings=base_settings,
                   crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
                   crate_owners={'static_elf': []})
    expect('a crates.io package with no owners is refused',
           own.approves('0.1', 'static_elf'), False)
    expect('and no owners is named', own.notes.get('static_elf'), 'crates.io lists no owners')
    own, _ = build(settings=base_settings,
                   crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
                   crate_owners={'static_elf': ['someone']})
    expect('a git entry with a version and a stranger owner is refused',
           own.approves(git_static_elf_version, 'static_elf'), False)
    expect('and the stranger is named', own.notes.get('static_elf'),
           'crates.io owners not ours: someone')
    for label, spec in (
            ('a path entry', {'path': '../vendor/static_elf', 'version': '0.1'}),
            ('a registry entry', {'version': '0.1', 'registry': 'other'}),
            ('a registry-index entry', {'version': '0.1', 'registry-index': 'https://x'}),
            ('a look-alike organization',
             {'git': 'https://github.com/partsfoundry-fork/static_elf', 'rev': 'a'}),
            ('a non-GitHub URL',
             {'git': 'https://gitlab.com/partsfoundry/static_elf', 'rev': 'a'})):
        own, _ = build(settings=base_settings)
        expect(f'{label} is refused', own.approves(spec, 'static_elf'), False)
        expect(f'{label} leaves no note', own.notes, {})

    # Missing answers.
    own, _ = build(settings={})
    expect('a missing settings file is refused',
           own.approves({'git': 'https://github.com/partsfoundry/thing', 'rev': 'a'}, 'thing'),
           False)
    expect('and the missing settings file leaves a note',
           own.notes.get('thing', '').startswith('cannot read its settings file:'), True)
    own, _ = build(settings={'partsfoundry/thing': repository_settings.Unreadable('API failed')})
    expect('an unreadable settings file is refused',
           own.approves({'git': 'https://github.com/partsfoundry/thing', 'rev': 'a'}, 'thing'),
           False)
    expect('and the unreadable settings file leaves a note',
           own.notes.get('thing', '').startswith('cannot read its settings file: API failed'), True)
    for label, text in (('invalid TOML', 'profile = ['), ('a missing profile', 'description = "x"\n')):
        own, _ = build(settings={'partsfoundry/thing': text})
        expect(f'{label} is refused',
               own.approves({'git': 'https://github.com/partsfoundry/thing', 'rev': 'a'}, 'thing'),
               False)
        expect(f'{label} leaves a note',
               own.notes.get('thing', '').startswith('cannot read its settings file:'), True)
    own, _ = build(settings=base_settings,
                   crates={'thing': settings_homepage.LookupUnavailable('HTTP 500')})
    expect('a crates.io lookup that fails is refused', own.approves('0.1', 'thing'), False)
    expect('and names crates.io', own.notes.get('thing'),
           'crates.io could not answer about thing: HTTP 500')
    own, _ = build(settings=base_settings,
                   crates={'static_elf': settings_homepage.LookupUnavailable('HTTP 500')})
    expect('a git entry with a version whose crates.io lookup fails is refused',
           own.approves(git_static_elf_version, 'static_elf'), False)
    expect('and the lookup failure leaves a note',
           own.notes.get('static_elf', '').startswith('crates.io could not answer about'), True)
    own, _ = build(settings=base_settings)
    expect('a 404 package for a plain crates.io requirement is refused',
           own.approves('0.1', 'thing'), False)
    expect('and the missing package leaves a note', own.notes.get('thing'),
           'crates.io has no package thing')
    own, _ = build(settings=base_settings,
                   crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')},
                   crate_owners={'static_elf': OSError('owners failed')})
    expect('a failed owners read is refused', own.approves('0.1', 'static_elf'), False)
    expect('and the owners failure leaves a note', own.notes.get('static_elf'),
           'crates.io owners could not be read: owners failed')
    own, calls = build(settings=base_settings, owners=None,
                       owners_error='CRATE_WORKFLOWS_CRATES_IO_OWNERS is not set for organization x',
                       crates={'static_elf': (True, 'https://github.com/partsfoundry/static_elf')})
    expect('owners None refuses a plain crates.io requirement',
           own.approves('0.1', 'static_elf'), False)
    expect('and names the owners variable', own.notes.get('static_elf'),
           'CRATE_WORKFLOWS_CRATES_IO_OWNERS could not be read: CRATE_WORKFLOWS_CRATES_IO_OWNERS '
           'is not set for organization x')
    expect('and asks crates.io for no owners', calls['owners'], [])
    own, _ = build(settings=base_settings,
                   crates={'thing': (True, None)})
    expect('a crates.io package naming no repository is refused',
           own.approves('0.1', 'thing'), False)
    expect('and it leaves no note', own.notes, {})

    # named_repository.
    own, calls = build(settings={'partsfoundry/byte_glob': profile('unpublished-crate')})
    expect('named_repository finds an own repository named as the package',
           own.named_repository('byte_glob'), True)
    expect('and caches it', (own.named_repository('byte_glob'),
                             calls['settings'].count('partsfoundry/byte_glob')), (True, 1))
    own, calls = build(settings={})
    expect('named_repository is false when every candidate is missing',
           own.named_repository('ghost'), False)
    expect('and it tries the judging organization once',
           sorted(calls['settings']), ['nifeos/ghost', 'partsfoundry/ghost'])
    own, _ = build(settings={'partsfoundry/byte_glob': repository_settings.Unreadable('API failed')})
    try:
        own.named_repository('byte_glob')
        got = 'returned'
    except RuntimeError as e:
        got = str(e)
    expect('named_repository raises on a failed settings read',
           'partsfoundry/byte_glob: cannot read its settings file: API failed' in got, True)
    own, _ = build(settings={'partsfoundry/byte_glob': 'profile = ['})
    try:
        own.named_repository('byte_glob')
        got = 'returned'
    except RuntimeError as e:
        got = str(e)
    expect('named_repository raises on a settings parse failure',
           'partsfoundry/byte_glob: cannot read its settings file: invalid TOML' in got, True)
    own, _ = build(settings={'partsfoundry/byte_glob': profile('program')})
    expect('named_repository is false for a profile that is not a crate profile',
           own.named_repository('byte_glob'), False)

    print('own_crates selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__, file=sys.stderr)
    sys.exit(2)
