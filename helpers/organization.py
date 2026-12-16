#!/usr/bin/env python3
"""The template's own identity (name provisional): the organization, repository and trusted apps.

    python3 helpers/organization.py app-logins [--settings PATH]
    python3 helpers/organization.py --selftest

`settings/repository-settings.json` holds the template block this module reads: its `organization`,
the `repository` whose workflows callers pin, and `repositories_elsewhere`, the exact `owner/name`
pairs of our repositories that live in another organization. The module reads no file at import
time, so a helper that imports it can still fail cleanly when the file is absent.

A repository `owner/name` is ours for a repository owned by `judging` when `owner` is `judging`, or
`owner/name` is `template.repository`, or it is in `repositories_elsewhere`. The comparison is exact
on both halves after lowercasing: a look-alike or a pattern is never ours.

`app_logins(settings)` is `{slug}[bot]` for the shared `app.slug` and each `owners` entry's
`app.slug`, so the settings file names every trusted App once. A missing settings file, template
block or key is an `OrganizationError` naming the file and the key; a caller exits 2 on it.

Names here (`template`, `repositories_elsewhere`, `organization.py`, `owns`, `app_logins`) are
provisional until calef's naming pass.
"""

import json
import os
import re
import sys
import tempfile

SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'settings',
                        'repository-settings.json')
OWNER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
REPOSITORY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$')


class OrganizationError(ValueError):
    """The settings file cannot answer which organization this template serves."""


def read_settings(path=SETTINGS):
    """The parsed settings object at `path`; a missing file or bad JSON raises OrganizationError."""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except OSError as e:
        raise OrganizationError(f'{path}: cannot read settings: {e}') from None
    except ValueError as e:
        raise OrganizationError(f'{path}: settings are not JSON: {e}') from None


def template_from(settings, source=SETTINGS):
    """The validated `template` block of `settings`, refusing a missing or malformed key."""
    if not isinstance(settings, dict):
        raise OrganizationError(f'{source}: settings are not an object')
    block = settings.get('template')
    if not isinstance(block, dict):
        raise OrganizationError(f'{source}: template is missing or not an object')
    organization = block.get('organization')
    if not isinstance(organization, str) or not OWNER.fullmatch(organization):
        raise OrganizationError(
            f'{source}: template.organization is missing or not one organization name')
    repository = block.get('repository')
    if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
        raise OrganizationError(
            f'{source}: template.repository is missing or not an exact owner/name pair')
    elsewhere = block.get('repositories_elsewhere', [])
    if not isinstance(elsewhere, list):
        raise OrganizationError(f'{source}: template.repositories_elsewhere is not a list')
    for index, entry in enumerate(elsewhere):
        if not isinstance(entry, str) or not REPOSITORY.fullmatch(entry):
            raise OrganizationError(
                f'{source}: template.repositories_elsewhere[{index}] is {entry!r}, not an exact '
                f'owner/name pair; patterns are refused')
    out = dict(block)
    out['repositories_elsewhere'] = list(elsewhere)
    return out


def load(path=SETTINGS):
    """The validated template block at `path`; see template_from for the refusals."""
    return template_from(read_settings(path), path)


def owns(owner, name, judging, template):
    """True when repository `owner/name` is ours for a repository owned by `judging`."""
    if owner.lower() == judging.lower():
        return True
    full = f'{owner}/{name}'.lower()
    if full == template['repository'].lower():
        return True
    return any(full == entry.lower() for entry in template.get('repositories_elsewhere', []))


def app_logins(settings):
    """The trusted `{slug}[bot]` logins named by `app.slug` and every `owners` entry's `app.slug`."""
    if isinstance(settings, (str, os.PathLike)):
        settings = read_settings(settings)
    logins = set()
    if not isinstance(settings, dict):
        return frozenset()
    apps = []
    app = settings.get('app')
    if isinstance(app, dict):
        apps.append(app)
    owners = settings.get('owners')
    if isinstance(owners, dict):
        for key, entry in owners.items():
            if key.startswith('_') or not isinstance(entry, dict):
                continue
            if isinstance(entry.get('app'), dict):
                apps.append(entry['app'])
    for entry in apps:
        slug = entry.get('slug')
        if isinstance(slug, str) and slug:
            logins.add(f'{slug}[bot]')
    return frozenset(logins)


def mismatch_notice(prefix, owner, template):
    """One line when the running repository's owner differs from template.organization, else None."""
    served = template['organization']
    if owner.lower() == served.lower():
        return None
    return (f'{prefix}: this repository is owned by {owner}, and template.organization names '
            f'{served}: judging for {owner}')


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    args = argv[1:]
    if not args or args[0] != 'app-logins':
        print(__doc__, file=sys.stderr)
        return 2
    path = SETTINGS
    rest = args[1:]
    while rest:
        if len(rest) < 2 or rest[0] != '--settings' or len(rest) != 2:
            print(__doc__, file=sys.stderr)
            return 2
        path = rest[1]
        rest = []
    try:
        logins = app_logins(read_settings(path))
    except OrganizationError as e:
        print(f'organization: {e}', file=sys.stderr)
        return 2
    for login in sorted(logins):
        print(login)
    return 0


def selftest():
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def refused(label, action, *names):
        nonlocal ok
        try:
            action()
        except OrganizationError as e:
            text = str(e)
            missing = [name for name in names if name not in text]
            if missing:
                ok = False
                print(f'FAIL {label}: error does not name {missing}: {text}', file=sys.stderr)
            return
        ok = False
        print(f'FAIL {label}: no OrganizationError', file=sys.stderr)

    settings = read_settings()
    template = template_from(settings)
    expect('the shipped organization', template['organization'], 'partsfoundry')
    expect('the shipped repository', template['repository'], 'partsfoundry/crate-workflows')
    expect('the shipped repositories elsewhere', template['repositories_elsewhere'],
           ['nifeos/moho_abi'])
    expect('the shipped template matches team.org', template['organization'],
           settings['team']['org'])
    expect('the shipped app logins',
           app_logins(settings), {'nife-smelter[bot]', 'partsfoundry-smelter[bot]'})
    expect('a repository in the judging organization is ours',
           owns('partsfoundry', 'rsext4', 'partsfoundry', template), True)
    expect('a look-alike organization is not ours',
           owns('partsfoundry-fork', 'rsext4', 'partsfoundry', template), False)
    expect('a listed repository elsewhere is ours',
           owns('nifeos', 'moho_abi', 'partsfoundry', template), True)
    expect('another repository elsewhere is not ours',
           owns('nifeos', 'nife', 'partsfoundry', template), False)
    expect('template.repository is ours from another judging organization',
           owns('partsfoundry', 'crate-workflows', 'acme', template), True)
    expect('the template organization is third-party from another judging organization',
           owns('partsfoundry', 'byte_glob', 'acme', template), False)
    expect('the judging organization is ours from another judging organization',
           owns('acme', 'byte_glob', 'acme', template), True)
    expect('a mismatched owner prints one notice',
           mismatch_notice('organization', 'acme', template),
           'organization: this repository is owned by acme, and template.organization names '
           'partsfoundry: judging for acme')
    expect('a matching owner prints no notice',
           mismatch_notice('organization', 'partsfoundry', template), None)
    expect('settings with no app slug trust no app', app_logins({}), frozenset())
    expect('settings with only a shared app slug trust one app',
           app_logins({'app': {'slug': 'a'}, 'owners': {'_readme': 'x', 'o': {'app': {'slug': 'b'}}}}),
           {'a[bot]', 'b[bot]'})

    base = {'template': {'organization': 'acme', 'repository': 'acme/template',
                         'repositories_elsewhere': []}}
    expect('an adopter template block validates', template_from(base)['organization'], 'acme')
    refused('a missing template block', lambda: template_from({}), 'template')
    missing_org = {'template': {'repository': 'acme/template'}}
    refused('a missing organization', lambda: template_from(missing_org), 'organization')
    bad_repo = {'template': {'organization': 'acme', 'repository': 'no-slash'}}
    refused('a repository that is not owner/name', lambda: template_from(bad_repo), 'repository')
    glob = {'template': {'organization': 'acme', 'repository': 'acme/template',
                         'repositories_elsewhere': ['nifeos/*']}}
    refused('a glob in repositories_elsewhere', lambda: template_from(glob),
            'repositories_elsewhere', 'nifeos/*')
    not_list = {'template': {'organization': 'acme', 'repository': 'acme/template',
                             'repositories_elsewhere': 'nifeos/moho_abi'}}
    refused('repositories_elsewhere that is not a list', lambda: template_from(not_list),
            'repositories_elsewhere')
    with tempfile.TemporaryDirectory() as d:
        missing = os.path.join(d, 'missing.json')
        refused('a missing settings file', lambda: load(missing), missing)
        broken = os.path.join(d, 'broken.json')
        with open(broken, 'w') as f:
            f.write('{')
        refused('malformed settings JSON', lambda: load(broken), broken)
    expect('an adopter template judges for its own organization',
           [owns('acme', 'x', 'acme', template_from(base)),
            owns('partsfoundry', 'byte_glob', 'acme', template_from(base))], [True, False])
    print('organization selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
