#!/usr/bin/env python3
"""Choose the profile a repository is judged by, and say what that profile declines to judge.

    python3 settings_profile.py --selftest

script/apply-settings and script/check-settings reach `merge_profile` through
helpers/repository_settings.py before helpers/settings_owner.py. A repository's own
`.github/repository-settings.toml` names its profile in its `profile` key, and the `profiles` table
in settings/repository-settings.json holds the values that differ from the shared ones. A
repository with no file raises `Unclassified`: the template judges a repository only after a person
has said what it delivers. Silence is not "crate". That default was measured wrong on 2026-12-19,
when `nifeos/ext4` carried a `crates-io` environment that no package in it can publish to.

The merge is helpers/settings_owner.py's: a dictionary key by key, `rulesets` by name, anything else
replaced. A profile's `declined` table names the sections it does not judge, each with the sentence
that says who does. check-settings prints those sentences, so a declined section cannot be mistaken
for a section that passed.

The four profiles, ruled 2026-12-19 (UTC):

- `published-crate` and `unpublished-crate` judge a Rust repository that delivers libraries. The
  second requires no `crates-io` environment and names one for removal, because a crate that never
  publishes has no use for it. A first release moves a repository's `profile` in the same change
  that creates the environment.
- `program` judges a Rust repository that delivers a program: its description from a `description`
  key in `.github/repository-settings.toml`, its own topics, the actions reading, and the rulesets
  declined to the repository's own record.
- `not-rust` judges the description, the security toggles, the actions reading and the queue's
  labels, and declines the rest. It requires a `description` key in `.github/repository-settings.toml`:
  with no Cargo.toml to read, an absent entry would read as a description nobody checked.
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings_owner  # noqa: E402

PROFILES = ('published-crate', 'unpublished-crate', 'program', 'not-rust')
SECTIONS = ('features', 'merging', 'metadata', 'topics', 'security', 'actions',
            'environment', 'rulesets', 'labels')
TABLES = ('profiles',)


class Unclassified(Exception):
    """A repository with no settings file, so no profile says what it should be."""

    def __init__(self, repo, profiles=()):
        self.repo = repo
        self.profiles = tuple(profiles)
        names = ', '.join(self.profiles) if self.profiles else 'no profile'
        super().__init__(
            f'{repo} is unclassified: this template does not judge it, and no profile says what it '
            f'should be. Add `profile` to `.github/repository-settings.toml` naming one of {names}, '
            f'with the reason. A repository is judged only after a person says what it delivers.')


def tables(settings):
    """The table, without the `_readme` keys the file keeps beside its entries."""
    out = {}
    for name in TABLES:
        table = settings.get(name) or {}
        out[name] = {k: v for k, v in table.items() if not k.startswith('_')}
    return out


def merge_profile(settings, profile, where='profile'):
    """(profile name, settings with the profile merged, declined sections) for one profile name.

    The name `merge_profile` is provisional until calef's naming pass. `where` names the source
    that chose `profile` when it is refused, so a repository file says the profile it holds. The
    shared values are every top-level key except `profiles`, so the `owners` table stays in and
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
    }
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    check('the profiles table is the one table', sorted(tables(good)), ['profiles'])

    profile, merged, declined = merge_profile(good, 'published-crate')
    check('published-crate profile name', profile, 'published-crate')
    check('published-crate keeps the shared values', merged['metadata'], {'topics': ['rust']})
    check('published-crate keeps the environment',
          merged['environment'], {'name': 'crates-io', 'reviewers': ['someone']})
    check('published-crate declines nothing', declined, {})

    profile, merged, declined = merge_profile(good, 'unpublished-crate')
    check('unpublished-crate profile name', profile, 'unpublished-crate')
    check('unpublished keeps the shared values', merged['metadata'], {'topics': ['rust']})
    check('unpublished expects no environment', merged['environment'], None)
    check('unpublished declines nothing', declined, {})

    profile, merged, declined = merge_profile(good, 'program')
    check('the profile name leaves', profile, 'program')
    check('declined leaves the settings', 'declined' in merged, False)
    check('program declines the rulesets', judged(declined, 'rulesets'), False)
    check('program judges the actions', judged(declined, 'actions'), True)
    check('program expects no environment', merged['environment'], None)
    check('the rulesets stay merged for a reader', merged['rulesets'][0]['name'], 'main')
    check('the org table stays for the next step', merged['owners']['nifeos']['team'], 'nifeos')
    check('no profiles key reaches the settings',
          [k for k in TABLES if k in merged], [])

    profile, merged, declined = merge_profile(good, 'not-rust')
    check('not-rust profile name', profile, 'not-rust')
    check('not-rust declines the rulesets', judged(declined, 'rulesets'), False)
    check('not-rust judges the metadata', judged(declined, 'metadata'), True)

    try:
        merge_profile(good, 'published_crate')
        ok = False
        print('FAIL an absent profile did not raise')
    except ValueError as e:
        if 'published_crate' not in str(e) or 'profiles' not in str(e):
            ok = False
            print(f'FAIL the profile refusal does not name the profile and `profiles`: {e}')

    try:
        raise Unclassified('o/missing', ['not-rust', 'program'])
    except Unclassified as e:
        text = str(e)
        if ('unclassified' not in text or '.github/repository-settings.toml' not in text
                or 'not-rust' not in text or 'program' not in text):
            ok = False
            print(f'FAIL the Unclassified refusal does not name the file and the profiles: {e}')

    check('a profile that judges something', judges_anything({}), True)
    check('a profile that declines one section still judges', judges_anything({'labels': 'x'}), True)
    check('a profile that declines every section judges nothing',
          judges_anything({s: 'x' for s in SECTIONS}), False)
    print('settings_profile selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__)
    sys.exit(2)
