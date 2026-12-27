#!/usr/bin/env python3
"""Read a repository's own settings file, `.github/repository-settings.toml`, or its table row.

    python3 repository_settings.py --selftest

A repository's own values live in `.github/repository-settings.toml` on its default branch, read
through the GitHub API (`fetch`), and fall back to the repository's row in
`settings/repository-settings.json` when the file is absent (HTTP 404). `load` returns a
`Resolution` that says which source answered and what label names it; when both the file and the
table row exist they must resolve to the same values, or `load` raises `Disagreement` naming the
fields. `parse`, `resolve` and `from_text` refuse a file that is not TOML or not what the template
accepts with `Invalid` without naming the file, so `load` can prefix the label it would carry.

Name: provisional, from partsfoundry/crate-workflows#534. The module, its public names and the
`.github/repository-settings.toml` path are provisional until calef's naming pass.
"""

import collections
import copy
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


class Disagreement(Exception):
    """The file and the table row exist and resolve differently."""

    def __init__(self, repo, fields):
        self.repo = repo
        self.fields = list(fields)
        super().__init__(
            f'{repo}: the table row in settings/repository-settings.json and {SETTINGS_PATH} '
            f'differ in: {", ".join(self.fields)}')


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


def from_table(settings, repo):
    """(profile, merged settings, declined sections) for `repo`'s row in the table, narrowed to the
    repository's own entries in the per-repository tables."""
    profile, merged, declined = settings_profile.for_repository(settings, repo)
    name = repo.split('/')[-1]
    for key in OWN_TABLES:
        table = merged.get(key)
        entry = table.get(name) if isinstance(table, dict) else None
        if entry:
            merged[key] = {name: entry}
        else:
            merged.pop(key, None)
    return profile, merged, declined


def _strip_readme(value):
    """`value` without any key named `_readme`, at any depth."""
    if isinstance(value, dict):
        return {k: _strip_readme(v) for k, v in value.items() if k != '_readme'}
    if isinstance(value, list):
        return [_strip_readme(v) for v in value]
    return value


def _canonical(settings):
    """The merged settings with `_readme` removed and the unordered lists sorted."""
    value = _strip_readme(settings)
    if not isinstance(value, dict):
        return value
    actions = value.get('actions')
    if isinstance(actions, dict) and isinstance(actions.get('patterns_allowed'), list):
        value['actions'] = dict(actions, patterns_allowed=sorted(actions['patterns_allowed']))
    metadata = value.get('metadata')
    if isinstance(metadata, dict) and isinstance(metadata.get('topics'), list):
        value['metadata'] = dict(metadata, topics=sorted(metadata['topics']))
    extra = value.get('extra_topics')
    if isinstance(extra, dict):
        value['extra_topics'] = {
            key: sorted(topics) if isinstance(topics, list) else topics
            for key, topics in extra.items()}
    return value


def diff_fields(table, file):
    """The fields in which the table resolution `table` and the file resolution `file` differ."""
    table_profile, table_settings, table_declined = table
    file_profile, file_settings, file_declined = file
    if table_profile != file_profile:
        return ['profile']
    if _strip_readme(table_declined or {}) != _strip_readme(file_declined or {}):
        return ['declined']
    table_canonical = _canonical(table_settings)
    file_canonical = _canonical(file_settings)
    keys = sorted(set(table_canonical) | set(file_canonical))
    return [key for key in keys
            if key not in table_canonical or key not in file_canonical
            or table_canonical[key] != file_canonical[key]]


def load(settings, repo, local=None, fetch_fn=None):
    """A `Resolution` for `repo`: from its own file when one exists, else from its table row."""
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
            profile, merged, declined = from_table(settings, repo)
            return Resolution(profile, merged, declined, 'table',
                              'settings/repository-settings.json (table row)')
    try:
        profile, merged, declined = from_text(settings, repo, text)
    except Invalid as e:
        raise Invalid(f'{label}: {e}') from e
    try:
        table = from_table(settings, repo)
    except settings_profile.Unclassified:
        table = None
    if table is not None:
        fields = diff_fields(table, (profile, merged, declined))
        if fields:
            raise Disagreement(repo, fields)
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
            'kinds': {'_readme': 'the kinds', 'o/crate': 'published-crate',
                      'o/prog': 'program', 'o/nr': 'not-rust'},
            'overrides': {'_readme': 'the overrides'},
            'descriptions': {'_readme': 'the descriptions', 'other': 'Another crate'},
            'extra_topics': {'_readme': 'the topics', 'other': ['other']},
            'own_sites': {'_readme': 'the sites', 'other': 'https://other.example'},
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
    expect('the file description replaces the table', merged['descriptions'],
           {'crate': 'A crate with its own words'})
    expect('the file topics replace the table', merged['extra_topics'],
           {'crate': ['embedded', 'usb']})
    expect('the file site replaces the table', merged['own_sites'],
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

    good_table = fixture()
    good_table['descriptions']['crate'] = 'A crate with its own words'
    good_table['extra_topics']['crate'] = ['embedded', 'usb']
    good_table['own_sites']['crate'] = 'https://crate.example'
    good_table['overrides']['o/crate'] = {
        'actions': {'patterns_allowed': [
            'o/crate/.github/workflows/*@*',
            'shared/.github/workflows/*@*',
            'taiki-e/install-action@*',
        ]}}
    table_triple = from_table(good_table, 'o/crate')
    file_triple = from_text(fixture(), 'o/crate', good_text)
    expect('the file resolution equals the table resolution', diff_fields(table_triple,
                                                                          file_triple), [])
    _, narrowed, _ = from_table(fixture(), 'o/prog')
    for key in OWN_TABLES:
        expect(f'from_table omits an absent {key} entry', key in narrowed, False)
    empty = fixture()
    empty['extra_topics']['prog'] = []
    _, empty_narrowed, _ = from_table(empty, 'o/prog')
    expect('from_table omits an empty entry', 'extra_topics' in empty_narrowed, False)

    changed = copy.deepcopy(file_triple)
    changed[1]['_readme'] = 'another readme'
    expect('a profile difference answers profile alone',
           diff_fields(copy.deepcopy(table_triple),
                       ('program', changed[1], {'rulesets': 'another sentence'})), ['profile'])
    changed = copy.deepcopy(file_triple)
    expect('a declined difference answers declined',
           diff_fields(copy.deepcopy(table_triple),
                       (changed[0], changed[1], {'labels': 'judged elsewhere'})), ['declined'])
    changed = copy.deepcopy(file_triple)
    changed[1]['extra_topics']['crate'].append('extra')
    expect('a topics difference answers extra_topics',
           diff_fields(copy.deepcopy(table_triple), changed), ['extra_topics'])
    expect('no field is named topics', 'topics' in diff_fields(copy.deepcopy(table_triple),
                                                               changed), False)
    changed = copy.deepcopy(file_triple)
    changed[1]['descriptions'] = {'crate': 'Changed'}
    expect('a description difference answers descriptions',
           diff_fields(copy.deepcopy(table_triple), changed), ['descriptions'])
    changed = copy.deepcopy(file_triple)
    changed[1]['own_sites'] = {'crate': 'https://changed.example'}
    expect('an own-site difference answers own_sites',
           diff_fields(copy.deepcopy(table_triple), changed), ['own_sites'])
    changed = copy.deepcopy(file_triple)
    changed[1]['actions']['patterns_allowed'].append('other/action@*')
    expect('an actions difference answers actions',
           diff_fields(copy.deepcopy(table_triple), changed), ['actions'])
    changed = copy.deepcopy(file_triple)
    changed[1]['metadata']['_readme'] = 'different'
    changed[2]['_readme'] = 'different'
    expect('_readme differences are ignored',
           diff_fields(copy.deepcopy(table_triple), changed), [])
    changed = copy.deepcopy(file_triple)
    changed[1]['own_sites'] = {'crate': 'https://changed.example'}
    changed[1]['_readme'] = 'changed'
    changed[1]['metadata']['_readme'] = 'changed'
    expect('a _readme never names a field',
           diff_fields(copy.deepcopy(table_triple), changed), ['own_sites'])
    changed = copy.deepcopy(file_triple)
    changed[1]['metadata']['topics'] = list(reversed(changed[1]['metadata']['topics']))
    changed[1]['extra_topics']['crate'] = list(reversed(changed[1]['extra_topics']['crate']))
    expect('unordered topic lists sort before comparison',
           diff_fields(copy.deepcopy(table_triple), changed), [])
    changed = copy.deepcopy(file_triple)
    del changed[1]['actions']
    expect('a key only one side holds differs',
           diff_fields(copy.deepcopy(table_triple), changed), ['actions'])

    def missing(_repo):
        raise Missing('no file')

    resolution = load(good_table, 'o/crate', fetch_fn=lambda repo: good_text)
    expect('load reads the file when fetch returns it', resolution.source, 'file')
    expect('the file resolution carries the file label', resolution.label, SETTINGS_PATH)
    expect('the file resolution carries the profile', resolution.profile, 'published-crate')
    resolution = load(good_table, 'o/crate', fetch_fn=missing)
    expect('load falls back to the table row', resolution.source, 'table')
    expect('the table resolution carries the table label', resolution.label,
           'settings/repository-settings.json (table row)')
    expect('the table resolution carries the profile', resolution.profile, 'published-crate')
    raises('load raises Unclassified when no row exists',
           lambda: load(good_table, 'o/missing', fetch_fn=missing),
           settings_profile.Unclassified, 'o/missing')
    differing = good_text.replace('A crate with its own words', 'Another description')
    e = raises('load complains when both exist and differ',
               lambda: load(good_table, 'o/crate', fetch_fn=lambda repo: differing),
               Disagreement, 'descriptions')
    if e is not None:
        expect('Disagreement names the repository', e.repo, 'o/crate')
        expect('Disagreement names the field', e.fields, ['descriptions'])
        expect('Disagreement message names both sources', str(e),
               'o/crate: the table row in settings/repository-settings.json and '
               '.github/repository-settings.toml differ in: descriptions')

    def unreadable(_repo):
        raise Unreadable('the API failed')

    raises('load propagates Unreadable',
           lambda: load(good_table, 'o/crate', fetch_fn=unreadable),
           Unreadable, 'the API failed')
    invalid = 'profile = "missing-profile"\n'
    e = raises('load wraps an invalid file with the label',
               lambda: load(good_table, 'o/crate', fetch_fn=lambda repo: invalid), Invalid)
    if e is not None:
        expect('an Invalid message starts with the label and a colon',
               str(e).startswith(f'{SETTINGS_PATH}: '), True)

    def never(_repo):
        raise AssertionError('fetch_fn was called for a local read')

    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / 'repository-settings.toml'
        path.write_text(good_text, encoding='utf-8')
        resolution = load(good_table, 'o/crate', local=str(path), fetch_fn=never)
        expect('a local load reads the file', resolution.source, 'file')
        expect('a local load carries the local label', resolution.label,
               f'{SETTINGS_PATH} (local {path})')
        raises('a local load raises Unreadable for a missing path',
               lambda: load(good_table, 'o/crate', local=str(path) + '.missing',
                            fetch_fn=never), Unreadable)
        bad_path = Path(scratch) / 'bad.toml'
        bad_path.write_text(invalid, encoding='utf-8')
        e = raises('a local invalid file raises Invalid with the local label',
                   lambda: load(good_table, 'o/crate', local=str(bad_path), fetch_fn=never),
                   Invalid)
        if e is not None and not str(e).startswith(
                f'{SETTINGS_PATH} (local {bad_path}): '):
            ok = False
            print(f'FAIL local Invalid does not start with the label and a colon: {e}')

    _, bare, _ = from_text(good_table, 'o/crate', 'profile = "published-crate"\ntopics = []\n')
    for key in OWN_TABLES:
        expect(f'a file that omits {key} takes none from the table', key in bare, False)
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
    resolution = load(real, 'nifeos/nife', fetch_fn=missing)
    expect('nifeos/nife resolves from its table row', resolution.source, 'table')
    expect('nifeos/nife admits Swatinem/rust-cache',
           'Swatinem/rust-cache@*' in resolution.settings['actions']['patterns_allowed'], True)

    print('repository_settings selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__)
    sys.exit(2)
