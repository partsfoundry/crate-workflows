#!/usr/bin/env python3
"""Fit the shared settings to the organization that owns a crate repository.

    python3 settings_owner.py --selftest

script/apply-settings and script/check-settings call `for_owner(settings, owner, facts)` after
reading settings/repository-settings.json and before helpers/settings_members.py, so a repository
is applied and read back against the values of the organization that owns it. `facts` comes from
helpers/organization_variables.py. With `facts` None the present legacy merge is unchanged; with
`facts` the team slug, App slug, environment reviewers and tag ruleset bypass actor are set from
the facts after the legacy merge, on a deep copy so the input stays unchanged. The file's `owners`
entry remains the legacy fallback until the removal step.

The file's `owners` table maps an organization to the values that differ there. The shared values
answer for `template.organization`; the shipped file carries a `nifeos` entry because the release
App and its tag bypass actor differ there. A dictionary merges key by key, `rulesets` merges by
ruleset name, and any other value, a list included, replaces the shared one. An override for a
ruleset the file does not name is an error, never silently dropped. A third organization adds an
entry with its team, App slug and bypass actor, and changes nothing in a helper.
"""

import copy
import json
import os
import sys


def merge(base, over, path='settings'):
    """`over` merged into a deep copy of `base`."""
    if not isinstance(base, dict) or not isinstance(over, dict):
        return copy.deepcopy(over)
    out = copy.deepcopy(base)
    for key, value in over.items():
        if key == 'rulesets':
            out[key] = merge_rulesets(base.get(key) or [], value, f'{path}.{key}')
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            out[key] = merge(base[key], value, f'{path}.{key}')
        else:
            out[key] = copy.deepcopy(value)
    return out


def merge_rulesets(base, over, path):
    by_name = {rs['name']: i for i, rs in enumerate(base)}
    out = copy.deepcopy(base)
    for entry in over:
        name = entry.get('name')
        if name not in by_name:
            raise ValueError(f'{path}: an override names ruleset {name!r}, which the file does not hold')
        out[by_name[name]] = merge(base[by_name[name]], entry, f'{path}[{name}]')
    return out


def for_owner(settings, owner, facts=None):
    """The settings as they hold for a repository owned by `owner`, without the `owners` table."""
    owners = settings.get('owners') or {}
    shared = {k: v for k, v in settings.items() if k != 'owners'}
    if owner in owners:
        over = {k: v for k, v in owners[owner].items() if not k.startswith('_')}
        out = merge(shared, over)
    else:
        out = shared
    if facts is None:
        return out
    out = copy.deepcopy(out)
    team = out.get('team')
    permission = team.get('permission') if isinstance(team, dict) else None
    out['team'] = {'org': owner, 'slug': facts['team_slug'],
                   'permission': permission or 'maintain'}
    app = out.get('app')
    permission = app.get('permission') if isinstance(app, dict) else None
    out['app'] = {'slug': facts['app_slug'], 'permission': permission or 'write'}
    environment = out.get('environment')
    if isinstance(environment, dict):
        environment['reviewers'] = list(facts['environment_reviewers'])
    for ruleset in out.get('rulesets') or []:
        if isinstance(ruleset, dict) and ruleset.get('target') == 'tag':
            ruleset['bypass_actors'] = [{
                'actor_id': facts['tag_bypass_actor_id'],
                'actor_type': 'Integration',
                'bypass_mode': 'always',
            }]
    return out


def selftest():
    base = {
        'team': {'org': 'old', 'slug': 'maintainers'},
        'actions': {'patterns_allowed': ['a@*'], 'enabled': True},
        'rulesets': [{'name': 'branch', 'bypass_actors': []},
                     {'name': 'tags', 'bypass_actors': [{'actor_id': 1}], 'rules': {'creation': True}}],
        'owners': {'new': {
            '_readme': 'ignored',
            'team': {'org': 'new'},
            'actions': {'patterns_allowed': ['a@*', 'b@*']},
            'rulesets': [{'name': 'tags', 'bypass_actors': [{'actor_id': 2}]}]}},
    }
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    old = for_owner(base, 'old')
    expect('an owner with no entry keeps the shared values', old['team']['org'], 'old')
    expect('the owners table never reaches the caller', 'owners' in old, False)
    new = for_owner(base, 'new')
    expect('a dictionary merges key by key', new['team'], {'org': 'new', 'slug': 'maintainers'})
    expect('a list replaces', new['actions']['patterns_allowed'], ['a@*', 'b@*'])
    expect('a key the override leaves out stays', new['actions']['enabled'], True)
    expect('a ruleset merges by name', new['rulesets'][1],
           {'name': 'tags', 'bypass_actors': [{'actor_id': 2}], 'rules': {'creation': True}})
    expect('another ruleset is untouched', new['rulesets'][0], base['rulesets'][0])
    expect('a key starting with _ is a comment', '_readme' in new, False)
    expect('the input is unchanged', base['team']['org'], 'old')
    expect('the input ruleset is unchanged', base['rulesets'][1]['bypass_actors'], [{'actor_id': 1}])
    bad = copy.deepcopy(base)
    bad['owners']['new']['rulesets'] = [{'name': 'missing'}]
    try:
        for_owner(bad, 'new')
        ok = False
        print('FAIL an override of a ruleset the file does not hold was accepted')
    except ValueError:
        pass
    # Organization facts apply after the legacy merge, on a deep copy.
    facts = {'team_slug': 'fact-team', 'app_slug': 'fact-app',
             'tag_bypass_actor_id': 4242, 'environment_reviewers': ('fact-reviewer',)}
    fact_base = {
        'team': {'org': 'old', 'slug': 'old-team', 'permission': 'admin'},
        'app': {'slug': 'old-app', 'permission': 'admin'},
        'environment': {'name': 'crates-io', 'wait_timer': 5, 'reviewers': ['calef']},
        'actions': {'patterns_allowed': ['a@*']},
        'rulesets': [
            {'name': 'branch', 'target': 'branch', 'bypass_actors': []},
            {'name': 'tags', 'target': 'tag', 'bypass_actors': [{'actor_id': 1}],
             'rules': {'creation': True}},
        ],
        'owners': {'new': {
            'team': {'org': 'new', 'slug': 'legacy-team'},
            'app': {'slug': 'legacy-app'},
            'environment': {'reviewers': ['legacy-reviewer']},
            'rulesets': [{'name': 'tags', 'bypass_actors': [{'actor_id': 99}]}],
        }},
    }
    with_facts = for_owner(fact_base, 'new', facts)
    expect('facts set the team and keep its permission', with_facts['team'],
           {'org': 'new', 'slug': 'fact-team', 'permission': 'admin'})
    expect('facts set the app and keep its permission', with_facts['app'],
           {'slug': 'fact-app', 'permission': 'admin'})
    expect('facts set the environment reviewers and keep other keys', with_facts['environment'],
           {'name': 'crates-io', 'wait_timer': 5, 'reviewers': ['fact-reviewer']})
    expect('the tag ruleset bypass actor is the facts Integration actor', with_facts['rulesets'][1],
           {'name': 'tags', 'target': 'tag',
            'bypass_actors': [{'actor_id': 4242, 'actor_type': 'Integration',
                               'bypass_mode': 'always'}],
            'rules': {'creation': True}})
    expect('the branch ruleset is untouched', with_facts['rulesets'][0],
           fact_base['rulesets'][0])
    expect('actions is untouched', with_facts['actions'], fact_base['actions'])
    expect('owners is absent with facts', 'owners' in with_facts, False)
    expect('the input settings are unchanged', fact_base['team'],
           {'org': 'old', 'slug': 'old-team', 'permission': 'admin'})
    expect('the input environment is unchanged', fact_base['environment']['reviewers'],
           ['calef'])
    expect('the input tag ruleset is unchanged', fact_base['rulesets'][1]['bypass_actors'],
           [{'actor_id': 1}])
    no_permissions = copy.deepcopy(fact_base)
    no_permissions['team'].pop('permission')
    no_permissions['app'].pop('permission')
    defaulted = for_owner(no_permissions, 'new', facts)
    expect('team permission defaults to maintain', defaulted['team']['permission'], 'maintain')
    expect('app permission defaults to write', defaulted['app']['permission'], 'write')
    no_env = copy.deepcopy(fact_base)
    no_env.pop('environment')
    no_env['owners']['new'].pop('environment', None)
    expect('an absent environment stays absent',
           'environment' in for_owner(no_env, 'new', facts), False)
    # Every crate repository calls the reusable workflows, whichever organization owns it.
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, '..', 'settings', 'repository-settings.json'), encoding='utf-8') as f:
        real = json.load(f)
    for owner in ('nifeos', *(o for o in real['owners'] if not o.startswith('_'))):
        expect(f'{owner} may call the reusable workflows',
               'partsfoundry/crate-workflows/.github/workflows/*@*'
               in for_owner(real, owner)['actions']['patterns_allowed'], True)
    print('settings_owner selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
