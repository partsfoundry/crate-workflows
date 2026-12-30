#!/usr/bin/env python3
"""Read an organization's facts from GitHub Actions organization variables.

    python3 helpers/organization_variables.py --selftest

The six `CRATE_WORKFLOWS_*` variables are the one source of an organization's maintainer team slug,
release App slug, tag bypass actor ID, environment reviewers, crates.io owners and own
organizations. `resolve` prefers an explicit value, then a non-empty environment value, then a
repository variable read through the API, then an organization variable, then the legacy settings
values for the organizations those settings name. It raises `VariableError`, naming the variable,
organization and documentation page, for a missing, empty or malformed value. The documentation
page is `docs/organization-variables.md`. `parse_org_variable_options` reads repeated
`--org-variable NAME=VALUE` options into the explicit map and raises `VariableOptionError` for a
malformed option or an unknown name.

Name: provisional. `VariableOptionError` and `parse_org_variable_options` are provisional until
calef's naming pass.
"""

import collections
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organization  # noqa: E402
import settings_owner  # noqa: E402

DOCS_URL = 'https://github.com/partsfoundry/crate-workflows/blob/main/docs/organization-variables.md'
PREFIX = 'CRATE_WORKFLOWS_'
SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'settings',
                        'repository-settings.json')
OWNERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crates-io-owners.txt')

# The fact keys, their variable names, and their order.
VARIABLES = collections.OrderedDict((
    ('team_slug', 'CRATE_WORKFLOWS_MAINTAINER_TEAM'),
    ('app_slug', 'CRATE_WORKFLOWS_APP_SLUG'),
    ('tag_bypass_actor_id', 'CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID'),
    ('environment_reviewers', 'CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS'),
    ('crates_io_owners', 'CRATE_WORKFLOWS_CRATES_IO_OWNERS'),
    ('own_organizations', 'CRATE_WORKFLOWS_OWN_ORGANIZATIONS'),
))

SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
LOGIN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$')
CRATES_IO_TEAM = re.compile(
    r'^github:([A-Za-z0-9][A-Za-z0-9_.-]*):([A-Za-z0-9][A-Za-z0-9_.-]*)$')
DIGITS = re.compile(r'^[0-9]+$')
PAGE_SIZE = 30

Resolution = collections.namedtuple('Resolution', ('facts', 'overrides'))


class VariableError(ValueError):
    """An organization fact is missing, empty or malformed."""


class VariableReadError(RuntimeError):
    """The repository variables could not be read from the GitHub API."""


class VariableOptionError(ValueError):
    """An `--org-variable` option is malformed or names an unknown variable.

    Provisional name until calef's naming pass.
    """


def parse_org_variable_options(options, org):
    """The map of variable name to raw value from repeated `--org-variable NAME=VALUE` options.

    Provisional name until calef's naming pass. A missing `=`, an empty name or a name outside
    VARIABLES raises `VariableOptionError`. Values are not parsed here: `resolve` refuses an
    empty or malformed value.
    """
    out = {}
    for item in options:
        if '=' not in item:
            raise VariableOptionError(
                f'--org-variable {item!r} for organization {org} has no `=`; the form is '
                f'NAME=VALUE (see {DOCS_URL})')
        name, value = item.split('=', 1)
        if not name:
            raise VariableOptionError(
                f'--org-variable {item!r} for organization {org} has an empty name; the form is '
                f'NAME=VALUE (see {DOCS_URL})')
        if name not in VARIABLES.values():
            raise VariableOptionError(
                f'--org-variable {name!r} for organization {org} is not an organization variable '
                f'(see {DOCS_URL})')
        out[name] = value
    return out


def _single(text, pattern, reason):
    value = text.strip()
    if not value:
        raise VariableError('the value is empty')
    if not pattern.fullmatch(value):
        raise VariableError(reason.format(value=value))
    return value


def _tokens(text, label, check):
    value = text.strip()
    if not value:
        raise VariableError('the list is empty')
    tokens = [token.strip() for token in value.split(',')]
    seen = set()
    out = []
    for token in tokens:
        if not token:
            raise VariableError(f'a {label} list has an empty token')
        if token in seen:
            raise VariableError(f'the {label} list repeats {token!r}')
        if not check(token):
            raise VariableError(f'{token!r} is not a valid {label}')
        seen.add(token)
        out.append(token)
    return tuple(out)


def parse_team_slug(text):
    """One team slug as a string."""
    return _single(text, SLUG, '{value!r} is not one team slug')


def parse_app_slug(text):
    """One GitHub App slug as a string."""
    return _single(text, SLUG, '{value!r} is not one GitHub App slug')


def parse_tag_bypass_actor_id(text):
    """One positive decimal integer as an int."""
    value = text.strip()
    if not value:
        raise VariableError('the value is empty')
    if not DIGITS.fullmatch(value) or int(value) <= 0:
        raise VariableError(f'{value!r} is not a positive decimal integer')
    return int(value)


def parse_environment_reviewers(text):
    """Comma-separated GitHub user logins as a tuple of strings."""
    return _tokens(text, 'environment reviewer login', LOGIN.fullmatch)


def _crates_io_owner(token):
    return bool(LOGIN.fullmatch(token) or CRATES_IO_TEAM.fullmatch(token))


def parse_crates_io_owners(text):
    """Comma-separated crates.io owners as a tuple of strings."""
    return _tokens(text, 'crates.io owner', _crates_io_owner)


def parse_own_organizations(text):
    """Comma-separated GitHub organization names as a tuple of strings."""
    return _tokens(text, 'organization name', SLUG.fullmatch)


_PARSERS = {
    'team_slug': parse_team_slug,
    'app_slug': parse_app_slug,
    'tag_bypass_actor_id': parse_tag_bypass_actor_id,
    'environment_reviewers': parse_environment_reviewers,
    'crates_io_owners': parse_crates_io_owners,
    'own_organizations': parse_own_organizations,
}


def _not_set_message(variable, org):
    return (f'{variable} is not set for organization {org}; set it as an organization variable '
            f'(see {DOCS_URL})')


def _empty_message(variable, org):
    return (f'{variable} is empty for organization {org}; set it to a non-empty value '
            f'(see {DOCS_URL})')


def _malformed_message(variable, org, reason):
    return (f'{variable} for organization {org} is malformed: {reason} '
            f'(see {DOCS_URL})')


def _load_settings(settings_path, settings):
    if settings is not None:
        return settings
    return organization.read_settings(settings_path)


def _template_organization(settings, settings_path):
    block = settings.get('template') if isinstance(settings, dict) else None
    if not isinstance(block, dict):
        raise organization.OrganizationError(f'{settings_path}: template is missing or not an object')
    org = block.get('organization')
    if not isinstance(org, str) or not org:
        raise organization.OrganizationError(
            f'{settings_path}: template.organization is missing or not one organization name')
    return org


def org_from(environ=None, explicit_owner=None, settings_path=SETTINGS, settings=None):
    """The organization being judged: explicit owner, GITHUB_REPOSITORY owner, else legacy."""
    if explicit_owner:
        return explicit_owner
    env = os.environ if environ is None else environ
    repository = env.get('GITHUB_REPOSITORY', '')
    if repository:
        owner = repository.split('/', 1)[0]
        if owner:
            return owner
    return _template_organization(_load_settings(settings_path, settings), settings_path)


def _legacy_organization(settings, org):
    """The settings' own spelling when `org` is a legacy organization, else None."""
    if not isinstance(settings, dict):
        return None
    names = []
    block = settings.get('template')
    if isinstance(block, dict):
        name = block.get('organization')
        if isinstance(name, str) and name:
            names.append(name)
    owners = settings.get('owners')
    if isinstance(owners, dict):
        for key in owners:
            if not key.startswith('_'):
                names.append(key)
    for name in names:
        if name.lower() == str(org).lower():
            return name
    return None


def _legacy_texts(settings, org, owners_path):
    """The legacy fact texts for a legacy organization; a missing value is omitted."""
    legacy_org = _legacy_organization(settings, org)
    if legacy_org is None:
        return None
    merged = settings_owner.for_owner(settings, legacy_org)
    texts = {}
    team = merged.get('team')
    if isinstance(team, dict):
        slug = team.get('slug')
        if isinstance(slug, str) and slug:
            texts['team_slug'] = slug
    app = merged.get('app')
    if isinstance(app, dict):
        slug = app.get('slug')
        if isinstance(slug, str) and slug:
            texts['app_slug'] = slug
    rulesets = merged.get('rulesets')
    if isinstance(rulesets, list):
        for ruleset in rulesets:
            if isinstance(ruleset, dict) and ruleset.get('target') == 'tag':
                actors = ruleset.get('bypass_actors')
                if isinstance(actors, list):
                    for actor in actors:
                        if isinstance(actor, dict) and 'actor_id' in actor:
                            texts['tag_bypass_actor_id'] = str(actor['actor_id'])
                            break
                break
    environment = merged.get('environment')
    if isinstance(environment, dict):
        reviewers = environment.get('reviewers')
        if isinstance(reviewers, list) and reviewers:
            texts['environment_reviewers'] = ','.join(str(r) for r in reviewers)
    try:
        with open(owners_path, encoding='utf-8') as f:
            owners = [line.strip() for line in f
                      if line.strip() and not line.strip().startswith('#')]
    except OSError:
        owners = []
    if owners:
        texts['crates_io_owners'] = ','.join(owners)
    texts['own_organizations'] = 'nifeos,partsfoundry'
    return texts


def _read_variables(repo, endpoint, run):
    variables = {}
    page = 1
    seen = 0
    while True:
        url = f'{endpoint}?per_page={PAGE_SIZE}&page={page}'
        command = ['gh', 'api', '--method', 'GET', url]
        try:
            done = run(command, capture_output=True, text=True)
        except OSError as e:
            raise VariableReadError(
                f'{url}: gh did not start: {e}; the token needs the repository '
                f'`Variables: read` permission') from None
        if done.returncode != 0:
            message = (done.stderr or done.stdout or 'no output').strip().splitlines()
            detail = message[0] if message else 'no output'
            raise VariableReadError(
                f'{url}: gh api failed: {detail}; the token needs the repository '
                f'`Variables: read` permission')
        try:
            data = json.loads(done.stdout)
        except ValueError as e:
            raise VariableReadError(
                f'{url}: the answer is not JSON: {e}; the token needs the repository '
                f'`Variables: read` permission') from None
        if not isinstance(data, dict):
            raise VariableReadError(
                f'{url}: the answer is not a JSON object; the token needs the repository '
                f'`Variables: read` permission')
        entries = data.get('variables', [])
        if not isinstance(entries, list):
            raise VariableReadError(
                f'{url}: variables is not a list; the token needs the repository '
                f'`Variables: read` permission')
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
                raise VariableReadError(
                    f'{url}: a variable has no name; the token needs the repository '
                    f'`Variables: read` permission')
            variables[entry['name']] = entry.get('value', '')
        seen += len(entries)
        total = data.get('total_count')
        if isinstance(total, int) and seen >= total:
            break
        if len(entries) < PAGE_SIZE:
            break
        page += 1
    return variables


def read_repo_variables(repo, run=subprocess.run):
    """The (organization_map, repository_map) for `repo` read through `gh api`."""
    base = f'repos/{repo}/actions'
    organization_values = _read_variables(
        repo, f'{base}/organization-variables', run)
    repository_values = _read_variables(repo, f'{base}/variables', run)
    return organization_values, repository_values


def resolve(org, keys=None, settings_path=SETTINGS, owners_path=OWNERS_FILE, explicit=None,
            environ=None, organization_values=None, repository_values=None, settings=None):
    """The requested facts for `org` and the variable names that both maps hold."""
    keys = tuple(VARIABLES) if keys is None else tuple(keys)
    for key in keys:
        if key not in VARIABLES:
            raise ValueError(f'{key!r} is not an organization fact')
    env = os.environ if environ is None else environ
    explicit_map = explicit or {}
    org_map = organization_values or {}
    repo_map = repository_values or {}
    overrides = sorted(
        variable for variable in VARIABLES.values()
        if variable in org_map and variable in repo_map)
    legacy = None
    facts = {}
    for key in keys:
        variable = VARIABLES[key]
        text = None
        found = False
        if variable in explicit_map:
            text, found = explicit_map[variable], True
        elif env.get(variable, '').strip():
            text, found = env[variable], True
        elif variable in repo_map:
            text, found = repo_map[variable], True
        elif variable in org_map:
            text, found = org_map[variable], True
        else:
            if legacy is None:
                current = _load_settings(settings_path, settings)
                legacy = _legacy_texts(current, org, owners_path) or {}
            if key in legacy:
                text, found = legacy[key], True
        if not found:
            raise VariableError(_not_set_message(variable, org))
        if not str(text).strip():
            raise VariableError(_empty_message(variable, org))
        try:
            facts[key] = _PARSERS[key](str(text))
        except VariableError as e:
            raise VariableError(_malformed_message(variable, org, str(e))) from None
    return Resolution(facts, overrides)


def selftest():
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want!r}, got {got!r}')

    def raises(label, call, *names, error=VariableError):
        nonlocal ok
        try:
            call()
        except error as e:
            text = str(e)
            missing = [name for name in names if name not in text]
            if missing:
                ok = False
                print(f'FAIL {label}: error does not name {missing}: {text}')
            return
        ok = False
        print(f'FAIL {label}: no error raised')

    def refused_variable(label, key, bad, org='example'):
        variable = VARIABLES[key]
        raises(label, lambda: resolve(org, keys=(key,), explicit={variable: bad},
                                      environ={}),
               variable, org, DOCS_URL)

    expect('the fact keys are the six keys', list(VARIABLES),
           ['team_slug', 'app_slug', 'tag_bypass_actor_id', 'environment_reviewers',
            'crates_io_owners', 'own_organizations'])
    expect('the fact variables are the six names', list(VARIABLES.values()),
           ['CRATE_WORKFLOWS_MAINTAINER_TEAM', 'CRATE_WORKFLOWS_APP_SLUG',
            'CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID',
            'CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS', 'CRATE_WORKFLOWS_CRATES_IO_OWNERS',
            'CRATE_WORKFLOWS_OWN_ORGANIZATIONS'])
    expect('team_slug reads the maintainer team variable',
           resolve('example', keys=('team_slug',),
                   explicit={'CRATE_WORKFLOWS_MAINTAINER_TEAM': 'crate-maintainers'},
                   environ={}).facts['team_slug'], 'crate-maintainers')
    raises('the old team variable name is not read',
           lambda: resolve('example', keys=('team_slug',),
                           explicit={'CRATE_WORKFLOWS_TEAM': 'crate-maintainers'}, environ={}),
           'CRATE_WORKFLOWS_MAINTAINER_TEAM is not set for organization example', DOCS_URL)
    raises('own_repositories is not a fact',
           lambda: resolve('example', keys=('own_repositories',), environ={}),
           "'own_repositories' is not an organization fact", error=ValueError)

    # Every format accepts its valid value.
    expect('team_slug parses', parse_team_slug(' crate-maintainers '), 'crate-maintainers')
    expect('app_slug parses', parse_app_slug('partsfoundry-smelter'), 'partsfoundry-smelter')
    expect('tag_bypass_actor_id parses', parse_tag_bypass_actor_id(' 5911990 '), 5911990)
    expect('environment_reviewers parses', parse_environment_reviewers('calef, other-user'),
           ('calef', 'other-user'))
    expect('crates_io_owners parses',
           parse_crates_io_owners('calef, github:partsfoundry:crate-maintainers'),
           ('calef', 'github:partsfoundry:crate-maintainers'))
    expect('own_organizations parses', parse_own_organizations('nifeos, partsfoundry'),
           ('nifeos', 'partsfoundry'))

    # Every format refuses its bad shapes through resolve, with the full message.
    refused_variable('team_slug refuses a bad slug', 'team_slug', '-bad')
    refused_variable('team_slug refuses an empty value', 'team_slug', '')
    refused_variable('app_slug refuses a bad slug', 'app_slug', 'bad slug')
    refused_variable('app_slug refuses an empty value', 'app_slug', '')
    refused_variable('actor id refuses zero', 'tag_bypass_actor_id', '0')
    refused_variable('actor id refuses negative', 'tag_bypass_actor_id', '-1')
    refused_variable('actor id refuses empty', 'tag_bypass_actor_id', '')
    refused_variable('reviewers refuse an empty token', 'environment_reviewers', 'calef,,bob')
    refused_variable('reviewers refuse a duplicate', 'environment_reviewers', 'calef, calef')
    refused_variable('reviewers refuse a bad login', 'environment_reviewers', 'bad-')
    refused_variable('reviewers refuse an empty value', 'environment_reviewers', '')
    refused_variable('crates.io owners refuse an empty token', 'crates_io_owners', 'calef,')
    refused_variable('crates.io owners refuse a duplicate', 'crates_io_owners',
                     'calef,calef')
    refused_variable('crates.io owners refuse a bad login', 'crates_io_owners', '-bad')
    refused_variable('crates.io owners refuse a bad team form', 'crates_io_owners',
                     'github:bad org:team')
    refused_variable('crates.io owners refuse an empty value', 'crates_io_owners', '')
    refused_variable('own organizations refuse an empty token', 'own_organizations',
                     'nifeos,')
    refused_variable('own organizations refuse a duplicate', 'own_organizations',
                     'nifeos, nifeos')
    refused_variable('own organizations refuse a bad name', 'own_organizations', '-nifeos')
    refused_variable('own organizations refuse an empty value', 'own_organizations', '')

    # parse_<key> messages are the reason alone.
    try:
        parse_own_organizations('-nifeos')
        ok = False
        print('FAIL parse_own_organizations accepted -nifeos')
    except VariableError as e:
        expect('parse reason names no variable', 'CRATE_WORKFLOWS_' in str(e), False)
        expect('parse reason names no docs URL', DOCS_URL in str(e), False)

    # --org-variable options parse to a name-to-raw-value map.
    expect('two valid options give the map',
           parse_org_variable_options([
               'CRATE_WORKFLOWS_APP_SLUG=example-smelter',
               'CRATE_WORKFLOWS_MAINTAINER_TEAM=crate-maintainers'], 'example'),
           {'CRATE_WORKFLOWS_APP_SLUG': 'example-smelter',
            'CRATE_WORKFLOWS_MAINTAINER_TEAM': 'crate-maintainers'})
    expect('a repeated option keeps the last value',
           parse_org_variable_options(['CRATE_WORKFLOWS_APP_SLUG=one',
                                       'CRATE_WORKFLOWS_APP_SLUG=two'], 'example'),
           {'CRATE_WORKFLOWS_APP_SLUG': 'two'})
    raises('an unknown option name raises',
           lambda: parse_org_variable_options(['CRATE_WORKFLOWS_NOPE=x'], 'example'),
           'CRATE_WORKFLOWS_NOPE', 'example', DOCS_URL, error=VariableOptionError)
    raises('a missing = raises',
           lambda: parse_org_variable_options(['CRATE_WORKFLOWS_APP_SLUG'], 'example'),
           'example', DOCS_URL, 'NAME=VALUE', error=VariableOptionError)
    raises('an empty option name raises',
           lambda: parse_org_variable_options(['=value'], 'example'),
           'example', DOCS_URL, 'NAME=VALUE', error=VariableOptionError)
    for variable, bad in (('CRATE_WORKFLOWS_APP_SLUG', ''),
                          ('CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID', '0'),
                          ('CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS', 'calef,,bob')):
        key = next(k for k, name in VARIABLES.items() if name == variable)
        raises('an explicit malformed option value raises through resolve',
               lambda v=variable, b=bad, k=key: resolve(
                   'example', keys=(k,),
                   explicit=parse_org_variable_options([f'{v}={b}'], 'example'),
                   environ={}),
               variable, 'example', DOCS_URL)

    # resolve reads and returns only the requested key.
    only = resolve('example', keys=('app_slug',),
                   explicit={'CRATE_WORKFLOWS_APP_SLUG': 'example-smelter'}, environ={})
    expect('resolve returns only the requested key', only.facts,
           {'app_slug': 'example-smelter'})

    # Legacy fallback and its refusals.
    raises('an outside organization has no legacy fallback',
           lambda: resolve('example', keys=('app_slug',), environ={}),
           'CRATE_WORKFLOWS_APP_SLUG is not set for organization example',
           f'set it as an organization variable (see {DOCS_URL})')
    for org, app in (('partsfoundry', 'partsfoundry-smelter'), ('nifeos', 'nife-smelter')):
        got = resolve(org, environ={})
        expect(f'{org} team slug from legacy', got.facts['team_slug'], 'crate-maintainers')
        expect(f'{org} app slug from legacy', got.facts['app_slug'], app)
        expect(f'{org} reviewers from legacy', got.facts['environment_reviewers'], ('calef',))
        expect(f'{org} crates.io owners from legacy', got.facts['crates_io_owners'],
               ('calef', 'github:partsfoundry:crate-maintainers'))
        expect(f'{org} own organizations from legacy', got.facts['own_organizations'],
               ('nifeos', 'partsfoundry'))
        expect(f'{org} tag actor from legacy', got.facts['tag_bypass_actor_id'],
               5911990 if org == 'partsfoundry' else 5053502)
        expect(f'{org} facts are the six keys', list(got.facts),
               ['team_slug', 'app_slug', 'tag_bypass_actor_id', 'environment_reviewers',
                'crates_io_owners', 'own_organizations'])
    raises('a malformed variable still fails for partsfoundry',
           lambda: resolve('partsfoundry', keys=('app_slug',),
                           organization_values={'CRATE_WORKFLOWS_APP_SLUG': 'bad slug'},
                           environ={}),
           'CRATE_WORKFLOWS_APP_SLUG for organization partsfoundry is malformed:',
           DOCS_URL)
    raises('a malformed variable still fails for nifeos',
           lambda: resolve('nifeos', keys=('app_slug',),
                           organization_values={'CRATE_WORKFLOWS_APP_SLUG': 'bad slug'},
                           environ={}),
           'CRATE_WORKFLOWS_APP_SLUG for organization nifeos is malformed:',
           DOCS_URL)
    try:
        resolve('example', keys=('app_slug',),
                explicit={'CRATE_WORKFLOWS_APP_SLUG': ''}, environ={})
        ok = False
        print('FAIL an empty explicit value was accepted')
    except VariableError as e:
        expect('the empty form names the variable, org and page', str(e),
               f'CRATE_WORKFLOWS_APP_SLUG is empty for organization example; set it to a '
               f'non-empty value (see {DOCS_URL})')
    empty_env = resolve('partsfoundry', keys=('app_slug',),
                        environ={'CRATE_WORKFLOWS_APP_SLUG': ''})
    expect('an empty environment value is unset', empty_env.facts['app_slug'],
           'partsfoundry-smelter')
    raises('a malformed environment value fails even with legacy',
           lambda: resolve('partsfoundry', keys=('app_slug',),
                           environ={'CRATE_WORKFLOWS_APP_SLUG': 'bad slug'}),
           'CRATE_WORKFLOWS_APP_SLUG for organization partsfoundry is malformed:', DOCS_URL)
    raises('an empty map value raises the empty error',
           lambda: resolve('partsfoundry', keys=('app_slug',),
                           repository_values={'CRATE_WORKFLOWS_APP_SLUG': ''},
                           environ={}),
           'CRATE_WORKFLOWS_APP_SLUG is empty for organization partsfoundry;', DOCS_URL)

    # org_from picks the explicit owner, then GITHUB_REPOSITORY, then legacy template.organization.
    expect('org_from explicit wins',
           org_from({'GITHUB_REPOSITORY': 'nifeos/moho_abi'}, explicit_owner='acme'), 'acme')
    expect('org_from GITHUB_REPOSITORY owner',
           org_from({'GITHUB_REPOSITORY': 'nifeos/moho_abi'}), 'nifeos')
    expect('org_from legacy template organization', org_from({}), 'partsfoundry')

    # read_repo_variables follows pages, reads both maps, and treats {} as empty.
    calls = []

    def paged(command, **kwargs):
        calls.append(command)
        url = command[-1]
        if 'organization-variables' in url:
            if 'page=1' in url:
                body = {'total_count': 31,
                        'variables': [{'name': f'ORG_{i}', 'value': f'v{i}'}
                                      for i in range(30)]}
            else:
                body = {'total_count': 31,
                        'variables': [{'name': 'ORG_30', 'value': 'v30'}]}
        else:
            body = {'total_count': 1,
                    'variables': [{'name': 'REPO', 'value': 'x'}]}
        return subprocess.CompletedProcess(command, 0, json.dumps(body), '')

    org_vars, repo_vars = read_repo_variables('o/r', run=paged)
    expect('read_repo_variables reads every organization page', len(org_vars), 31)
    expect('read_repo_variables reads the repository map', repo_vars, {'REPO': 'x'})
    expect('read_repo_variables builds the gh command',
           calls[0], ['gh', 'api', '--method', 'GET',
                      'repos/o/r/actions/organization-variables?per_page=30&page=1'])
    expect('read_repo_variables follows to page 2',
           any('page=2' in c[-1] for c in calls), True)

    empty_pages = lambda command, **kwargs: subprocess.CompletedProcess(command, 0, '{}', '')
    expect('a {} answer is an empty map', read_repo_variables('o/r', run=empty_pages), ({}, {}))

    fails = lambda command, **kwargs: subprocess.CompletedProcess(
        command, 1, '', 'HTTP 403: Resource not accessible by integration')
    raises('read_repo_variables names the endpoint and permission on failure',
           lambda: read_repo_variables('o/r', run=fails),
           'repos/o/r/actions/organization-variables', 'Variables: read',
           error=VariableReadError)
    raises('read_repo_variables names a non-JSON answer',
           lambda: read_repo_variables(
               'o/r', run=lambda command, **kw: subprocess.CompletedProcess(
                   command, 0, 'not json', '')),
           'repos/o/r/actions/organization-variables', 'Variables: read',
           error=VariableReadError)

    def missing_gh(command, **kwargs):
        raise FileNotFoundError('gh')
    raises('read_repo_variables names a missing gh',
           lambda: read_repo_variables('o/r', run=missing_gh),
           'repos/o/r/actions/organization-variables', 'Variables: read',
           error=VariableReadError)

    # Repository variables beat organization variables, and both maps name overrides.
    org_map = {'CRATE_WORKFLOWS_APP_SLUG': 'org-app',
               'CRATE_WORKFLOWS_MAINTAINER_TEAM': 'org-team',
               'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'org-one'}
    repo_map = {'CRATE_WORKFLOWS_APP_SLUG': 'repo-app',
                'CRATE_WORKFLOWS_MAINTAINER_TEAM': 'repo-team'}
    over = resolve('example', keys=('app_slug',), organization_values=org_map,
                   repository_values=repo_map, environ={})
    expect('a repository variable beats the organization variable', over.facts['app_slug'],
           'repo-app')
    expect('overrides names each overlapping variable',
           over.overrides,
           ['CRATE_WORKFLOWS_APP_SLUG', 'CRATE_WORKFLOWS_MAINTAINER_TEAM'])
    env_beat = resolve('example', keys=('app_slug',),
                       environ={'CRATE_WORKFLOWS_APP_SLUG': 'env-app'},
                       organization_values=org_map, repository_values=repo_map)
    expect('an environment value beats both API maps', env_beat.facts['app_slug'],
           'env-app')
    # Explicit beats every other source.
    beat = resolve('example', keys=('app_slug',),
                   explicit={'CRATE_WORKFLOWS_APP_SLUG': 'explicit-app'},
                   environ={'CRATE_WORKFLOWS_APP_SLUG': 'env-app'},
                   organization_values=org_map, repository_values=repo_map)
    expect('an explicit value beats environment and API values', beat.facts['app_slug'],
           'explicit-app')

    # Case does not matter when matching a legacy organization.
    nifeos = resolve('NifeOS', keys=('app_slug', 'tag_bypass_actor_id'), environ={})
    expect('a mixed-case legacy organization gets its app', nifeos.facts['app_slug'],
           'nife-smelter')
    expect('a mixed-case legacy organization gets its actor id',
           nifeos.facts['tag_bypass_actor_id'], 5053502)

    # A custom settings file and owners file are read when supplied as paths.
    with tempfile.TemporaryDirectory() as d:
        settings_path = os.path.join(d, 'settings.json')
        owners_path = os.path.join(d, 'owners.txt')
        with open(settings_path, 'w', encoding='utf-8') as f:
            json.dump({'template': {'organization': 'acme', 'repository': 'acme/template'},
                       'team': {'slug': 'acme-team'}, 'app': {'slug': 'acme-app'},
                       'environment': {'reviewers': ['calef']},
                       'rulesets': [{'target': 'tag',
                                     'bypass_actors': [{'actor_id': 123}]}],
                       'owners': {}}, f)
        with open(owners_path, 'w', encoding='utf-8') as f:
            f.write('# comment\n\ncalef\n')
        custom = resolve('Acme', keys=('team_slug', 'tag_bypass_actor_id'),
                         settings_path=settings_path, owners_path=owners_path, environ={})
        expect('a custom legacy organization reads its team', custom.facts['team_slug'],
               'acme-team')
        expect('a custom legacy organization reads its actor',
               custom.facts['tag_bypass_actor_id'], 123)

    print('organization_variables selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
