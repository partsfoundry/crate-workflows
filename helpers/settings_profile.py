#!/usr/bin/env python3
"""Choose the profile a repository is judged by, and say what that profile declines to judge.

    python3 settings_profile.py --selftest

script/apply-settings and script/check-settings reach `for_repository` through
helpers/repository_settings.py before helpers/settings_owner.py. The file's `kinds` table maps a
repository's full name to one profile
name, and its `profiles` table holds the values that differ from the shared ones. An unlisted
repository raises `Unclassified`: the template judges a repository only after a person has said what
it delivers. Silence is not "crate". That default was measured wrong on 2026-12-19, when
`nifeos/ext4` carried a `crates-io` environment that no package in it can publish to.

The merge is helpers/settings_owner.py's: a dictionary key by key, `rulesets` by name, anything else
replaced. A profile's `declined` table names the sections it does not judge, each with the sentence
that says who does. check-settings prints those sentences, so a declined section cannot be mistaken
for a section that passed.

The four profiles, ruled 2026-12-19 (UTC):

- `published-crate` and `unpublished-crate` judge a Rust repository that delivers libraries. The
  second requires no `crates-io` environment and names one for removal, because a crate that never
  publishes has no use for it. A first release moves a repository's row in the same change that
  creates the environment.
- `program` judges a Rust repository that delivers a program: its description from a `description`
  key in `.github/repository-settings.toml` (fallback: its `descriptions` entry), its own topics,
  the actions reading, and the rulesets declined to the repository's own record.
- `not-rust` judges the description, the security toggles, the actions reading and the queue's
  labels, and declines the rest. It requires a `description` key in
  `.github/repository-settings.toml` (fallback: a `descriptions` entry): with no Cargo.toml to read,
  an absent entry would read as a description nobody checked.

The kinds table names public repositories only. A private repository is never named in this public
file; the census counts those and says how many it skipped.

An `overrides` table holds what one repository needs beyond its profile, keyed by full name and
merged after the profile. Nife's two own reusable workflows are the first entry: they are true of
that repository and of no other program.
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings_owner  # noqa: E402

PROFILES = ('published-crate', 'unpublished-crate', 'program', 'not-rust')
SECTIONS = ('features', 'merging', 'metadata', 'topics', 'security', 'actions',
            'environment', 'rulesets', 'labels')
TABLES = ('kinds', 'profiles', 'overrides')


class Unclassified(Exception):
    """A repository with no settings file and no row in `kinds`, so no profile says what it should
    be."""

    def __init__(self, repo, kinds=()):
        self.repo = repo
        self.kinds = tuple(kinds)
        names = ', '.join(self.kinds) if self.kinds else 'no profile'
        super().__init__(
            f'{repo} is unclassified: this template does not judge it, and no profile says what it '
            f'should be. Add `profile` to `.github/repository-settings.toml` (fallback: a row in '
            f'`kinds` in settings/repository-settings.json) naming one of {names}, with the reason. '
            f'A repository is judged only after a person says what it delivers.')


def tables(settings):
    """The two tables, without the `_readme` keys the file keeps beside their entries."""
    out = {}
    for name in TABLES:
        table = settings.get(name) or {}
        out[name] = {k: v for k, v in table.items() if not k.startswith('_')}
    return out


def merge_profile(settings, profile, where='profile'):
    """(profile name, settings with the profile merged, declined sections) for one profile name.

    The name `merge_profile` is provisional until calef's naming pass. `where` names the source
    that chose `profile` when it is refused, so `kinds: <repo>` keeps the table's own message and a
    repository file says the profile it holds. The shared values are every top-level key except
    `kinds`, `profiles` and `overrides`, so the `owners` table stays in and
    helpers/settings_owner.py still applies the organization's values after this. A profile entry
    may carry `declined`, which leaves here as the third item rather than staying in the settings,
    so no reader mistakes it for a value.
    """
    profiles = tables(settings)['profiles']
    if profile not in profiles:
        raise ValueError(f'{where} names profile {profile!r}, which `profiles` does not hold; '
                         f'it holds {", ".join(sorted(profiles))}')
    over = copy.deepcopy(profiles[profile])
    declined = over.pop('declined', {}) or {}
    base = {k: v for k, v in settings.items() if k not in TABLES}
    merged = settings_owner.merge(base, over)
    return profile, merged, declined


def for_repository(settings, repo):
    """(profile name, settings with the profile merged, declined sections) for `repo`.

    The shared values are every top-level key except `kinds` and `profiles`, so the `owners` table
    stays in and helpers/settings_owner.py still applies the organization's values after this.
    A profile entry may carry `declined`, which leaves here as the third item rather than staying
    in the settings, so no reader mistakes it for a value.
    """
    kind, profiles = tables(settings)['kinds'], tables(settings)['profiles']
    profile = kind.get(repo)
    if profile is None:
        raise Unclassified(repo, sorted(profiles) or PROFILES)
    profile, merged, declined = merge_profile(settings, profile, where=f'kinds: {repo}')
    extra = tables(settings)['overrides'].get(repo) or {}
    return profile, settings_owner.merge(merged, extra), declined


def judged(declined, section):
    """True when the profile judges `section`, false when its `declined` table names it."""
    return section not in (declined or {})


def judges_anything(declined):
    """True when at least one section is judged, so a profile that declines everything reads as
    "not judged" rather than as a match with nothing compared."""
    return any(judged(declined, s) for s in SECTIONS)


def selftest():
    good = {
        '_readme': 'the file',
        'metadata': {'topics': ['rust']},
        'actions': {'patterns_allowed': ['shared/.github/workflows/*@*']},
        'environment': {'name': 'crates-io', 'reviewers': ['someone']},
        'rulesets': [{'name': 'main', 'enforcement': 'active'}],
        'owners': {'nifeos': {'_readme': 'x', 'team': 'nifeos'}},
        'profiles': {
            '_readme': 'the profiles',
            'published-crate': {'_readme': 'publishes'},
            'unpublished-crate': {'_readme': 'does not', 'environment': None},
            'program': {'_readme': 'a program', 'environment': None,
                        'declined': {'rulesets': 'judged by the repository own record'}},
            'not-rust': {'_readme': 'no Rust', 'declined': {'rulesets': 'none'}},
        },
        'kinds': {'_readme': 'the kinds', 'o/pub': 'published-crate',
                  'o/unpub': 'unpublished-crate', 'o/prog': 'program', 'o/nr': 'not-rust'},
        'overrides': {'_readme': 'the overrides',
                      'o/prog': {'actions': {'patterns_allowed': ['o/prog/.github/workflows/*@*']}}},
    }
    ok = True
    cases = []

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    try:
        for_repository(good, 'o/missing')
        cases.append(('an unlisted repository raises', 'did not raise', 'Unclassified'))
    except Unclassified as e:
        cases.append(('an unlisted repository raises', 'Unclassified', 'Unclassified'))
        if 'unclassified' not in str(e) or 'kinds' not in str(e):
            ok = False
            print(f'FAIL the refusal does not name the table and the state: {e}')
    check('a listed repository', for_repository(good, 'o/pub')[0], 'published-crate')

    profile, merged, declined = for_repository(good, 'o/unpub')
    check('unpublished keeps the shared values', merged['metadata'], {'topics': ['rust']})
    check('unpublished expects no environment', merged['environment'], None)
    check('unpublished declines nothing', declined, {})
    check('published keeps the environment', for_repository(good, 'o/pub')[1]['environment'],
          {'name': 'crates-io', 'reviewers': ['someone']})

    profile, merged, declined = for_repository(good, 'o/prog')
    check('the profile name leaves', profile, 'program')
    check('declined leaves the settings', 'declined' in merged, False)
    check('program declines the rulesets', judged(declined, 'rulesets'), False)
    check('program judges the actions', judged(declined, 'actions'), True)
    check('the rulesets stay merged for a reader', merged['rulesets'][0]['name'], 'main')
    check('the org table stays for the next step', merged['owners']['nifeos']['team'], 'nifeos')
    check('no profile, kinds or overrides key reaches the settings',
          [k for k in TABLES if k in merged], [])
    check('an override merges after the profile',
          merged['actions']['patterns_allowed'], ['o/prog/.github/workflows/*@*'])
    check('an override leaves the other repository alone',
          for_repository(good, 'o/pub')[1]['actions']['patterns_allowed'],
          good['actions']['patterns_allowed'])

    bad = dict(good, kinds=dict(good['kinds'], **{'o/typo': 'published_crate'}))
    try:
        for_repository(bad, 'o/typo')
        ok = False
        print('FAIL a kind naming an absent profile did not raise')
    except ValueError as e:
        if 'published_crate' not in str(e) or 'profiles' not in str(e) or 'o/typo' not in str(e):
            ok = False
            print(f'FAIL the profile refusal does not name the profile, the table and the repository: {e}')

    check('a profile that judges something', judges_anything({}), True)
    check('a profile that declines one section still judges', judges_anything({'labels': 'x'}), True)
    check('a profile that declines every section judges nothing',
          judges_anything({s: 'x' for s in SECTIONS}), False)
    for name, got, want in cases:
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want}, got {got}')
    print('settings_profile selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__)
    sys.exit(2)
