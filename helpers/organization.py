#!/usr/bin/env python3
"""The template's own identity (name provisional): the organization, repository and trusted apps.

    python3 helpers/organization.py app-logins [--settings PATH]
    python3 helpers/organization.py app-login --owner OWNER [--settings PATH]
    python3 helpers/organization.py --selftest

`settings/repository-settings.json` holds the template block this module reads: its `organization`,
the `repository` whose workflows callers pin, and `repositories_elsewhere`, the exact `owner/name`
pairs of our repositories that live in another organization. The module reads no file at import
time, so a helper that imports it can still fail cleanly when the file is absent.

A repository `owner/name` is ours for a repository owned by `judging` when `owner` is `judging`, or
`owner/name` is `template.repository`, or it is in `repositories_elsewhere` (or in the
`own_repositories` list when `owns` is given one). The comparison is exact on both halves after
lowercasing: a look-alike or a pattern is never ours.

`app_logins(settings)` is `{slug}[bot]` for the shared `app.slug` and each `owners` entry's
`app.slug`, so the settings file names every trusted App once. `app_login(settings, owner)` is the
one App configured for a repository owned by `owner`: its `owners` entry's `app.slug` when one is
set, else the shared `app.slug`. When `facts` is given, `app_slug`, `app_login` and `app_logins`
use `facts['app_slug']` instead of the legacy settings. `facts_for(org)` reads the
`CRATE_WORKFLOWS_APP_SLUG` fact from `helpers/organization_variables.py`, falling back to the
legacy settings for a legacy organization. A missing settings file, template block or key is an
`OrganizationError` naming the file and the key; a caller exits 2 on it, and both CLI subcommands
validate the template block before they answer. The CLI uses `facts_for` when the repository owner
is known.

`own_crate_names()` reads `helpers/own-crates.txt`, the packages of our own crates, and says which the
list marks `published`.

Names here (`template`, `repositories_elsewhere`, `organization.py`, `owns`, `app_logins`) are
provisional until calef's naming pass.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile

SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'settings',
                        'repository-settings.json')
OWNER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
# The packages of the organizations' own crates, one per line, `#` begins a comment.
OWN_CRATES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'own-crates.txt')
REPOSITORY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$')


class OrganizationError(ValueError):
    """The settings file cannot answer which organization this template serves."""


def own_crate_names(path=OWN_CRATES_FILE):
    """{package name: True when the list marks it `published`}; empty when the file cannot be read."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return {}
    out = {}
    for name, *mark in filter(None, (line.split('#')[0].split() for line in lines)):
        if mark not in ([], ['published']):
            raise ValueError(f'{path}: {name} is marked {mark}, not published')
        out[name] = bool(mark)
    return out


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


def owns(owner, name, judging, template, own_repositories=None):
    """True when repository `owner/name` is ours for a repository owned by `judging`."""
    if owner.lower() == judging.lower():
        return True
    full = f'{owner}/{name}'.lower()
    if full == template['repository'].lower():
        return True
    if own_repositories is None:
        own_repositories = template.get('repositories_elsewhere', [])
    return any(full == entry.lower() for entry in own_repositories)


def app_logins(settings, facts=None):
    """The trusted `{slug}[bot]` logins named by `app.slug` and every `owners` entry's `app.slug`."""
    if facts is not None:
        slug = facts.get('app_slug')
        return frozenset({f'{slug}[bot]'}) if slug else frozenset()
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


def app_slug(settings, owner, facts=None):
    """The release App slug for a repository owned by `owner`: its owners override else shared."""
    if facts is not None:
        return facts.get('app_slug')
    slug = None
    owners = settings.get('owners') if isinstance(settings, dict) else None
    if isinstance(owners, dict):
        for key, entry in owners.items():
            if key.startswith('_') or key.lower() != str(owner).lower():
                continue
            if isinstance(entry, dict) and isinstance(entry.get('app'), dict):
                candidate = entry['app'].get('slug')
                if isinstance(candidate, str) and candidate:
                    slug = candidate
            break
    if slug is None and isinstance(settings, dict) and isinstance(settings.get('app'), dict):
        candidate = settings['app'].get('slug')
        if isinstance(candidate, str) and candidate:
            slug = candidate
    return slug


def app_login(settings, owner, facts=None):
    """The `{slug}[bot]` login for a repository owned by `owner`, or None when no App is named."""
    slug = app_slug(settings, owner, facts)
    return f'{slug}[bot]' if slug else None


def facts_for(org, settings=None, environ=None):
    """The `CRATE_WORKFLOWS_APP_SLUG` fact for `org`, falling back to the legacy settings."""
    import organization_variables
    settings_path = SETTINGS
    settings_dict = None
    if isinstance(settings, (str, os.PathLike)):
        settings_path = settings
    elif settings is not None:
        settings_dict = settings
    return organization_variables.resolve(
        org, keys=('app_slug',), settings_path=settings_path, settings=settings_dict,
        environ=environ).facts


def mismatch_notice(prefix, owner, template):
    """One line when the running repository's owner differs from template.organization, else None."""
    served = template['organization']
    if owner.lower() == served.lower():
        return None
    return (f'{prefix}: this repository is owned by {owner}, and template.organization names '
            f'{served}: judging for {owner}')


def main(argv, environ=None):
    import organization_variables
    environ = os.environ if environ is None else environ
    if argv[1:] == ['--selftest']:
        return selftest()
    args = argv[1:]
    if not args or args[0] not in ('app-logins', 'app-login'):
        print(__doc__, file=sys.stderr)
        return 2
    command = args[0]
    path = SETTINGS
    settings_given = False
    owner = None
    rest = args[1:]
    while rest:
        if len(rest) < 2 or rest[0] not in ('--settings', '--owner'):
            print(__doc__, file=sys.stderr)
            return 2
        if rest[0] == '--settings' and not settings_given:
            path = rest[1]
            settings_given = True
        elif rest[0] == '--owner' and owner is None and command == 'app-login':
            owner = rest[1]
        else:
            print(__doc__, file=sys.stderr)
            return 2
        rest = rest[2:]
    if command == 'app-login' and not owner:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        settings = read_settings(path)
        template = template_from(settings, path)
    except OrganizationError as e:
        print(f'organization: {e}', file=sys.stderr)
        return 2
    if owner is None:
        repository = environ.get('GITHUB_REPOSITORY', '')
        if repository:
            candidate = repository.split('/', 1)[0]
            if candidate:
                owner = candidate
    try:
        if owner is not None:
            facts = facts_for(owner, settings=settings, environ=environ)
            if command == 'app-logins':
                logins = app_logins(settings, facts)
            else:
                one = app_login(settings, owner, facts)
                if one is None:
                    print(f'organization: {path}: app.slug is missing or empty for {owner}',
                          file=sys.stderr)
                    return 2
                logins = frozenset({one})
        elif settings_given:
            if command == 'app-logins':
                logins = app_logins(settings)
            else:
                one = app_login(settings, owner)
                if one is None:
                    print(f'organization: {path}: app.slug is missing or empty for {owner}',
                          file=sys.stderr)
                    return 2
                logins = frozenset({one})
        else:
            facts = facts_for(template['organization'], settings=settings, environ=environ)
            one = app_login(settings, template['organization'], facts)
            if one is None:
                print(f'organization: {path}: app.slug is missing or empty for '
                      f"{template['organization']}", file=sys.stderr)
                return 2
            logins = frozenset({one})
    except (organization_variables.VariableError, OrganizationError) as e:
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
    expect('the shared app slug is the login for a repository with no owner entry',
           app_login(settings, 'partsfoundry'), 'partsfoundry-smelter[bot]')
    expect('an owner entry selects its own app login',
           app_login(settings, 'nifeos'), 'nife-smelter[bot]')
    expect('an adopter owner entry selects its own app login',
           app_login({'app': {'slug': 'shared'}, 'owners': {'acme': {'app': {'slug': 'acme'}}}},
                     'acme'), 'acme[bot]')
    expect('no app slug means no login', app_login({}, 'acme'), None)
    expect('facts override the app slug',
           app_slug(settings, 'acme', {'app_slug': 'acme-smelter'}), 'acme-smelter')
    expect('facts override the app login',
           app_login(settings, 'acme', {'app_slug': 'acme-smelter'}), 'acme-smelter[bot]')
    expect('facts override the app logins',
           app_logins(settings, {'app_slug': 'acme-smelter'}), {'acme-smelter[bot]'})
    expect('own_repositories empty excludes a repository elsewhere',
           owns('nifeos', 'moho_abi', 'partsfoundry', template, own_repositories=[]), False)
    expect('own_repositories absent keeps repositories elsewhere',
           owns('nifeos', 'moho_abi', 'partsfoundry', template), True)
    expect('facts_for falls back to the legacy app slug',
           facts_for('partsfoundry', settings=settings, environ={})['app_slug'],
           'partsfoundry-smelter')
    expect('facts_for prefers the variable over the legacy app slug',
           facts_for('partsfoundry', settings=settings,
                     environ={'CRATE_WORKFLOWS_APP_SLUG': 'variable-smelter'})['app_slug'],
           'variable-smelter')
    import organization_variables
    try:
        facts_for('example', settings=settings, environ={})
        ok = False
        print('FAIL facts_for accepts an outside organization with no variable', file=sys.stderr)
    except organization_variables.VariableError as e:
        text = str(e)
        missing = [name for name in ('CRATE_WORKFLOWS_APP_SLUG', 'example',
                                     'docs/organization-variables.md') if name not in text]
        if missing:
            ok = False
            print(f'FAIL facts_for outside organization error does not name {missing}: {text}',
                  file=sys.stderr)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['organization.py', 'app-logins'],
                    environ={'GITHUB_REPOSITORY': 'o/r',
                             'CRATE_WORKFLOWS_APP_SLUG': 'o-smelter'})
    expect('the app-logins CLI reads the variable for the repository owner', code, 0)
    expect('the app-logins CLI prints the variable app login', out.getvalue(),
           'o-smelter[bot]\n')
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['organization.py', 'app-logins'], environ={})
    expect('the app-logins CLI prints the legacy login with no owner', code, 0)
    expect('the app-logins CLI legacy output', out.getvalue(), 'partsfoundry-smelter[bot]\n')
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['organization.py', 'app-logins', '--settings',
                     'settings/repository-settings.json'], environ={})
    expect('the app-logins CLI with --settings prints both legacy logins', code, 0)
    expect('the app-logins CLI legacy output with --settings', out.getvalue(),
           'nife-smelter[bot]\npartsfoundry-smelter[bot]\n')
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['organization.py', 'app-logins'],
                    environ={'GITHUB_REPOSITORY': 'example/other'})
    expect('the app-logins CLI refuses an outside organization with exit 2', code, 2)
    expect('the app-logins CLI prints nothing on a missing variable', out.getvalue(), '')
    expect('the app-logins CLI missing variable names the variable, org and page',
           all(name in err.getvalue() for name in ('CRATE_WORKFLOWS_APP_SLUG', 'example',
                                                   'docs/organization-variables.md')), True)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['organization.py', 'app-login', '--owner', 'partsfoundry'], environ={})
    expect('the app-login CLI prints the legacy login for its owner', code, 0)
    expect('the app-login CLI legacy output', out.getvalue(), 'partsfoundry-smelter[bot]\n')
    # The CLI validates the template block and refuses malformed settings before printing logins.
    with tempfile.TemporaryDirectory() as d:
        bad = os.path.join(d, 'no-template.json')
        with open(bad, 'w') as f:
            f.write('{"app": {"slug": "x-smelter"}}')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['organization.py', 'app-logins', '--settings', bad])
        expect('the app-logins CLI refuses missing template with exit 2', code, 2)
        expect('the app-logins CLI prints no login on refusal', out.getvalue(), '')
        expect('the app-logins CLI names the file and key',
               bad in err.getvalue() and 'template' in err.getvalue(), True)
        glob_file = os.path.join(d, 'glob.json')
        with open(glob_file, 'w') as f:
            f.write(json.dumps({'template': {'organization': 'acme',
                                             'repository': 'acme/template',
                                             'repositories_elsewhere': ['nifeos/*']},
                                'app': {'slug': 'x-smelter'}}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['organization.py', 'app-logins', '--settings', glob_file])
        expect('the app-logins CLI refuses a glob in repositories_elsewhere',
               code, 2)
        expect('the glob refusal names the key and entry',
               'repositories_elsewhere' in err.getvalue() and 'nifeos/*' in err.getvalue(), True)
    print('organization selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
