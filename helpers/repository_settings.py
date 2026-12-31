#!/usr/bin/env python3
"""Read a repository's own settings file, `.github/repository-settings.toml`, the only source.

    python3 repository_settings.py --selftest

A repository's own values live in `.github/repository-settings.toml` on its default branch, read
through the GitHub API (`fetch`). `load` returns a `Resolution` that says which source answered
(the file) and what label names it. A repository with no file raises
`settings_profile.Unclassified`, because the settings tables no longer carry a row. `parse`,
`resolve` and `from_text` refuse a file that is not TOML or not what the template accepts with
`Invalid` without naming the file, so `load` can prefix the label it would carry.

Name: provisional, from partsfoundry/crate-workflows#534. The module, its public names and the
`.github/repository-settings.toml` path are provisional until calef's naming pass.
"""

import collections
import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings_description  # noqa: E402
import settings_homepage  # noqa: E402
import settings_profile  # noqa: E402
import settings_topics  # noqa: E402

SETTINGS_PATH = '.github/repository-settings.toml'
ALLOWED_KEYS = ('profile', 'description', 'topics', 'site', 'actions_allowed')
OWN_TABLES = ('descriptions', 'extra_topics', 'own_sites')


class Missing(Exception):
    """The repository has no `.github/repository-settings.toml` (HTTP 404)."""


class Unreadable(Exception):
    """The file could not be read: the API failed or a local read failed."""


class Invalid(Exception):
    """The file was read, but it is not TOML or not what the template accepts."""


Resolution = collections.namedtuple('Resolution', 'profile settings declined source label')


def fetch(repo, run=subprocess.run):
    """The text of `.github/repository-settings.toml` on `repo`'s default branch, through the
    GitHub API."""
    try:
        result = run(
            ['gh', 'api', '-H', 'Accept: application/vnd.github.raw',
             f'repos/{repo}/contents/{SETTINGS_PATH}'],
            capture_output=True, text=True)
    except (OSError, UnicodeDecodeError) as e:
        raise Unreadable(
            f'cannot read {SETTINGS_PATH} of {repo} on its default branch: {e}') from e
    if result.returncode == 0:
        return result.stdout
    stderr = (result.stderr or '').strip()
    if 'HTTP 404' in stderr:
        raise Missing(f'{repo} has no {SETTINGS_PATH} on its default branch')
    why = stderr.splitlines()[-1] if stderr else f'exit {result.returncode}'
    raise Unreadable(f'cannot read {SETTINGS_PATH} of {repo} on its default branch: {why}')


def parse(text):
    """The top-level table of a repository settings file, checked for its keys and types."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Invalid(f'invalid TOML: {e}') from e
    unknown = [key for key in data if key not in ALLOWED_KEYS]
    if unknown:
        raise Invalid(f'unknown key {unknown[0]!r}; allowed keys are {", ".join(ALLOWED_KEYS)}')
    if 'profile' not in data:
        raise Invalid('missing required key `profile`')
    if not isinstance(data['profile'], str):
        raise Invalid(f'profile must be a string, not {type(data["profile"]).__name__}')
    for key in ('description', 'site'):
        if key in data and not isinstance(data[key], str):
            raise Invalid(f'{key} must be a string, not {type(data[key]).__name__}')
    if 'topics' in data and not isinstance(data['topics'], list):
        raise Invalid(f'topics must be a list, not {type(data["topics"]).__name__}')
    if 'actions_allowed' in data:
        entries = data['actions_allowed']
        if not isinstance(entries, list):
            raise Invalid(f'actions_allowed must be a list of tables, not '
                          f'{type(entries).__name__}')
        for entry in entries:
            if not isinstance(entry, dict):
                raise Invalid(f'actions_allowed entry must be a table, not '
                              f'{type(entry).__name__}')
            if set(entry) != {'pattern', 'reason'}:
                raise Invalid(f'actions_allowed entry has keys {sorted(entry)}; it takes exactly '
                              '`pattern` and `reason`')
            for key in ('pattern', 'reason'):
                value = entry[key]
                if not isinstance(value, str) or not value.strip():
                    raise Invalid(f'actions_allowed `{key}` must be a non-empty string: '
                                  f'{value!r}')
    return data


def resolve(settings, repo, data):
    """(profile, merged settings, declined sections) for one parsed repository settings file."""
    try:
        profile, merged, declined = settings_profile.merge_profile(
            settings, data['profile'], where='the file')
    except ValueError as e:
        raise Invalid(str(e)) from e
    for key in OWN_TABLES:
        merged.pop(key, None)
    name = repo.split('/')[-1]
    if 'description' in data:
        text = data['description']
        standalone = profile in ('published-crate', 'unpublished-crate')
        why = settings_description.refusal(text, standalone)
        if why:
            raise Invalid(f'description {why}: {text!r}')
        merged['descriptions'] = {name: text}
    if 'topics' in data:
        topics = data['topics']
        findings = settings_topics.list_findings(topics, merged['metadata']['topics'], 'topics')
        if findings:
            raise Invalid('; '.join(findings))
        if topics:
            merged['extra_topics'] = {name: topics}
    if 'site' in data:
        site = data['site']
        if not isinstance(site, str) or not settings_homepage.URL.fullmatch(site):
            raise Invalid(f'site {site!r} is not an https URL')
        merged['own_sites'] = {name: site}
    if 'actions_allowed' in data:
        actions = merged.setdefault('actions', {})
        patterns = list(actions.get('patterns_allowed') or [])
        for entry in data['actions_allowed']:
            if entry['pattern'] not in patterns:
                patterns.append(entry['pattern'])
        actions['patterns_allowed'] = patterns
    return profile, merged, declined


def from_text(settings, repo, text):
    """(profile, merged settings, declined sections) for the text of a repository settings file."""
    return resolve(settings, repo, parse(text))


def load(settings, repo, local=None, fetch_fn=None):
    """A `Resolution` for `repo` from its own file; `Unclassified` when it has no file."""
    if local is not None:
        label = f'{SETTINGS_PATH} (local {local})'
        try:
            text = Path(local).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as e:
            raise Unreadable(f'cannot read {local}: {e}') from e
    else:
        label = SETTINGS_PATH
        try:
            text = (fetch_fn or fetch)(repo)
        except Missing:
            profiles = settings_profile.tables(settings)['profiles']
            raise settings_profile.Unclassified(
                repo, sorted(profiles) or settings_profile.PROFILES) from None
    try:
        profile, merged, declined = from_text(settings, repo, text)
    except Invalid as e:
        raise Invalid(f'{label}: {e}') from e
    return Resolution(profile, merged, declined, 'file', label)


def selftest():
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    def raises(name, func, error, needle=None):
        nonlocal ok
        try:
            value = func()
        except error as e:
            if needle is not None and needle not in str(e):
                ok = False
                print(f'FAIL {name}: refused without {needle!r}: {e}')
            return e
        except Exception as e:
            ok = False
            print(f'FAIL {name}: raised {type(e).__name__}, not {error.__name__}: {e}')
            return None
        else:
            ok = False
            print(f'FAIL {name}: returned {value!r}, not {error.__name__}')
            return None

    def fixture():
        return {
            '_readme': 'the file',
            'template': {'organization': 'partsfoundry',
                         'repository': 'partsfoundry/crate-workflows'},
            'metadata': {'_readme': 'shared topics', 'topics': ['rust', 'kani']},
            'actions': {'_readme': 'patterns',
                        'patterns_allowed': ['taiki-e/install-action@*',
                                             'shared/.github/workflows/*@*']},
            'environment': {'name': 'crates-io', 'reviewers': ['someone']},
            'rulesets': [{'name': 'main', 'enforcement': 'active'}],
            'profiles': {
                '_readme': 'the profiles',
                'published-crate': {'_readme': 'publishes'},
                'unpublished-crate': {'_readme': 'no environment', 'environment': None},
                'program': {'_readme': 'a program', 'environment': None,
                            'declined': {'rulesets': 'the repository own record'}},
                'not-rust': {'_readme': 'no Rust', 'declined': {'rulesets': 'none'}},
            },
        }

    good_text = (
        'profile = "published-crate"\n'
        'description = "A crate with its own words"\n'
        'topics = ["embedded", "usb"]\n'
        'site = "https://crate.example"\n'
        '[[actions_allowed]]\n'
        'pattern = "o/crate/.github/workflows/*@*"\n'
        'reason = "its own workflows"\n'
    )
    settings = fixture()
    profile, merged, declined = from_text(settings, 'o/crate', good_text)
    expect('the minimal good file picks its profile', profile, 'published-crate')
    expect('the file description is carried', merged['descriptions'],
           {'crate': 'A crate with its own words'})
    expect('the file topics are carried', merged['extra_topics'],
           {'crate': ['embedded', 'usb']})
    expect('the file site is carried', merged['own_sites'],
           {'crate': 'https://crate.example'})
    expect('the actions add to the shared patterns', merged['actions']['patterns_allowed'],
           ['taiki-e/install-action@*', 'shared/.github/workflows/*@*',
            'o/crate/.github/workflows/*@*'])
    expect('the profile declines nothing', declined, {})

    Result = collections.namedtuple('Result', 'returncode stdout stderr')

    def fake_run(result=None, exc=None):
        seen = []

        def run(args, **kwargs):
            seen.append((args, kwargs))
            if exc is not None:
                raise exc
            return result
        return run, seen

    run, seen = fake_run(Result(0, good_text, ''))
    expect('fetch returns the file text', fetch('o/crate', run=run), good_text)
    expect('fetch reads the default branch path', seen[0][0][-1],
           'repos/o/crate/contents/.github/repository-settings.toml')

    run, _ = fake_run(Result(1, '', 'gh: Not Found (HTTP 404)\n'))
    raises('fetch finds no file on HTTP 404', lambda: fetch('o/crate', run=run), Missing)
    for name, stderr, why in (('HTTP 500', 'HTTP 500', 'HTTP 500'),
                              ('HTTP 403', 'HTTP 403', 'HTTP 403'),
                              ('empty stderr', '', 'exit 1')):
        run, _ = fake_run(Result(1, '', stderr))
        e = raises(f'fetch fails on {name}', lambda run=run: fetch('o/crate', run=run),
                   Unreadable)
        if e is not None and (SETTINGS_PATH not in str(e) or 'o/crate' not in str(e)
                              or why not in str(e)):
            ok = False
            print(f'FAIL fetch failure on {name} does not name path, repository and reason: {e}')
    run, _ = fake_run(Result(1, '', 'gh: Not Found'))
    raises('fetch does not read a bare not-found as Missing',
           lambda: fetch('o/crate', run=run), Unreadable, 'gh: Not Found')
    run, _ = fake_run(exc=OSError('no gh'))
    raises('fetch raises Unreadable on OSError', lambda: fetch('o/crate', run=run),
           Unreadable, SETTINGS_PATH)
    run, _ = fake_run(exc=UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte'))
    raises('fetch raises Unreadable on a decode error', lambda: fetch('o/crate', run=run),
           Unreadable, 'o/crate')

    def bad(name, text, needle, base=None):
        raises(name, lambda: from_text(base or fixture(), 'o/crate', text), Invalid, needle)

    bad('invalid TOML', 'profile = [\n', 'TOML')
    bad('an unknown top-level key', 'profile = "published-crate"\nbogus = 1\n', 'bogus')
    bad('an unknown entry key',
        'profile = "published-crate"\n[[actions_allowed]]\npattern = "x"\nreason = "y"\n'
        'unexpected = "z"\n', 'unexpected')
    bad('a missing profile', 'description = "A crate"\n', 'profile')
    bad('an unknown profile', 'profile = "mystery"\n', 'mystery')
    bad('an unknown profile names the file as the source', 'profile = "mystery"\n', 'the file names profile')
    bad('a _readme profile', 'profile = "_readme"\n', '_readme')
    bad('a bad topic', 'profile = "published-crate"\ntopics = ["Bad Topic"]\n', 'Bad Topic')
    bad('a repeated shared topic', 'profile = "published-crate"\ntopics = ["rust"]\n', 'rust')
    bad('a bad site', 'profile = "published-crate"\nsite = "http://crate.example"\n', 'site')
    bad('an empty description', 'profile = "published-crate"\ndescription = " "\n', 'description')
    bad('an empty site', 'profile = "published-crate"\nsite = ""\n', 'site')
    bad('a crate description naming nife',
        'profile = "published-crate"\ndescription = "A nife crate"\n', 'nife')
    bad('a non-list topics', 'profile = "published-crate"\ntopics = "usb"\n', 'topics')
    bad('a non-string description',
        'profile = "published-crate"\ndescription = 3\n', 'description')
    bad('a non-list actions_allowed',
        'profile = "published-crate"\nactions_allowed = "x"\n', 'actions_allowed')
    bad('an empty actions_allowed pattern',
        'profile = "published-crate"\n[[actions_allowed]]\npattern = ""\nreason = "r"\n',
        'pattern')
    bad('an empty actions_allowed reason',
        'profile = "published-crate"\n[[actions_allowed]]\npattern = "p"\nreason = " "\n',
        'reason')

    _, program_merged, _ = from_text(
        fixture(), 'o/prog', 'profile = "program"\ndescription = "The nife kernel"\n')
    expect('a program description may name nife', program_merged['descriptions'],
           {'prog': 'The nife kernel'})

    def missing(_repo):
        raise Missing('no file')

    resolution = load(fixture(), 'o/crate', fetch_fn=lambda repo: good_text)
    expect('load reads the file when fetch returns it', resolution.source, 'file')
    expect('the file resolution carries the file label', resolution.label, SETTINGS_PATH)
    expect('the file resolution carries the profile', resolution.profile, 'published-crate')
    e = raises('load raises Unclassified when there is no file',
               lambda: load(fixture(), 'o/missing', fetch_fn=missing),
               settings_profile.Unclassified, 'o/missing')
    if e is not None and '.github/repository-settings.toml' not in str(e):
        ok = False
        print(f'FAIL the Unclassified refusal does not name the file: {e}')

    def unreadable(_repo):
        raise Unreadable('the API failed')

    raises('load propagates Unreadable',
           lambda: load(fixture(), 'o/crate', fetch_fn=unreadable),
           Unreadable, 'the API failed')
    invalid = 'profile = "missing-profile"\n'
    e = raises('load wraps an invalid file with the label',
               lambda: load(fixture(), 'o/crate', fetch_fn=lambda repo: invalid), Invalid)
    if e is not None:
        expect('an Invalid message starts with the label and a colon',
               str(e).startswith(f'{SETTINGS_PATH}: '), True)

    def never(_repo):
        raise AssertionError('fetch_fn was called for a local read')

    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / 'repository-settings.toml'
        path.write_text(good_text, encoding='utf-8')
        resolution = load(fixture(), 'o/crate', local=str(path), fetch_fn=never)
        expect('a local load reads the file', resolution.source, 'file')
        expect('a local load carries the local label', resolution.label,
               f'{SETTINGS_PATH} (local {path})')
        raises('a local load raises Unreadable for a missing path',
               lambda: load(fixture(), 'o/crate', local=str(path) + '.missing',
                            fetch_fn=never), Unreadable)
        bad_path = Path(scratch) / 'bad.toml'
        bad_path.write_text(invalid, encoding='utf-8')
        e = raises('a local invalid file raises Invalid with the local label',
                   lambda: load(fixture(), 'o/crate', local=str(bad_path), fetch_fn=never),
                   Invalid)
        if e is not None and not str(e).startswith(
                f'{SETTINGS_PATH} (local {bad_path}): '):
            ok = False
            print(f'FAIL local Invalid does not start with the label and a colon: {e}')

    bad('a description of no characters', 'profile = "published-crate"\ndescription = ""\n',
        'description')
    bad('an unpublished crate description naming nife',
        'profile = "unpublished-crate"\ndescription = "A nife crate"\n', 'nife')
    bad('a non-string profile', 'profile = 3\n', 'profile must be a string')
    bad('a non-string site', 'profile = "published-crate"\nsite = 3\n', 'site must be a string')
    bad('an actions_allowed entry that is no table',
        'profile = "published-crate"\nactions_allowed = ["x"]\n', 'must be a table')
    bad('a site that ends in a newline',
        'profile = "published-crate"\nsite = "https://crate.example\\n"\n', 'site')
    entry = '[[actions_allowed]]\npattern = "shared/.github/workflows/*@*"\nreason = "r"\n'
    _, repeated, _ = from_text(fixture(), 'o/crate', 'profile = "published-crate"\n' + entry)
    expect('a repeated pattern collapses', repeated['actions']['patterns_allowed'],
           fixture()['actions']['patterns_allowed'])
    expect('fetch asks for the raw file', 'Accept: application/vnd.github.raw' in seen[0][0], True)
    resolution = load(fixture(), 'o/new', fetch_fn=lambda repo: good_text)
    expect('a file needs no table row', (resolution.source, resolution.profile),
           ('file', 'published-crate'))

    real = json.loads((Path(__file__).resolve().parent.parent / 'settings' /
                       'repository-settings.json').read_text(encoding='utf-8'))
    for retired in ('own_sites', 'descriptions', 'extra_topics', 'kinds', 'overrides'):
        expect(f'the shipped settings file has no {retired} table', retired in real, False)

    print('repository_settings selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__)
    sys.exit(2)
