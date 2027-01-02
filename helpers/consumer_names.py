#!/usr/bin/env python3
"""Refuse the retired settings tables and consumer repository names in tracked files.

    python3 consumer_names.py --check [ROOT]
    python3 consumer_names.py --selftest

Migration step 5 of #534: the settings file no longer carries the five retired tables (`kinds`,
`descriptions`, `extra_topics`, `own_sites` and `overrides`); a repository's own
`.github/repository-settings.toml` is the only source. `--check` reads
`settings/repository-settings.json` under ROOT (default `.`) and refuses any of those tables.

It also refuses any tracked file outside the changelog that names an `nifeos/<name>` or
`partsfoundry/<name>` repository that `helpers/consumer_names.toml` does not allow with a reason.
The changelog (`CHANGELOG*`, `changelog.d/`) and quoted stranger reports
(`docs/stranger-test-runs/`) are outside the rule. A team mention (`@owner/team`) and a GitHub API
path (`orgs/owner/...`) are not repositories and are skipped, and a `.git` suffix names the same
repository. Test data and examples use invented organizations, such as `example/...`, rather than
a real consumer repository.

`helpers/consumer_names.toml` is the allowlist: each `[[allow]]` entry needs a non-empty
`repository` and a non-empty `reason`. `--check` prints every finding to stderr and exits 1 when
there is one; otherwise it prints `==> consumer names: none outside helpers/consumer_names.toml`
and exits 0. Usage errors print this manual to stderr and exit 2.

Name: provisional, minted for partsfoundry/crate-workflows#670.
"""
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

RETIRED = ('kinds', 'descriptions', 'extra_topics', 'own_sites', 'overrides')
NAMES = re.compile(r'(?<![A-Za-z0-9_.-])(nifeos|partsfoundry)/([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)')
ALLOWLIST = Path(__file__).resolve().with_name('consumer_names.toml')
SKIPPED = ('CHANGELOG', 'changelog.d/', 'docs/stranger-test-runs/')


def parse_allowlist(data, label):
    """{repository: reason} from parsed allowlist data, refusing an entry missing either field."""
    allowed = {}
    for entry in data.get('allow', []):
        if (not isinstance(entry, dict)
                or not isinstance(entry.get('repository'), str)
                or not entry['repository']):
            raise SystemExit(f'consumer_names: {label}: an allow entry needs repository')
        if not isinstance(entry.get('reason'), str) or not entry['reason']:
            raise SystemExit(f'consumer_names: {label}: an allow entry needs reason')
        allowed[entry['repository']] = entry['reason']
    return allowed


def load_allowlist(path=ALLOWLIST):
    """The allowlist at `path`, as parse_allowlist returns it."""
    path = Path(path)
    data = tomllib.loads(path.read_text(encoding='utf-8'))
    return parse_allowlist(data, path.name)


def table_findings(settings):
    """One finding for each retired table present at the top level of `settings`."""
    return [
        f'settings/repository-settings.json: the retired table {name} returned; a repository\'s '
        'own .github/repository-settings.toml is the only source'
        for name in RETIRED if name in settings
    ]


def name_findings(path, text, allowed):
    """One finding for each repository name in `text` that `allowed` does not carry."""
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in NAMES.finditer(line):
            before = line[max(0, match.start() - 5):match.start()]
            if before.endswith('@') or before.endswith('orgs/'):
                continue
            name = match.group(0).removesuffix('.git')
            if name not in allowed:
                out.append(
                    f'{path}:{number}: {match.group(0)}: not in helpers/consumer_names.toml; '
                    'use an invented organization or add the repository with its reason')
    return out


def skipped(path):
    """True for the changelog and quoted stranger reports, which are outside the name rule."""
    return path.startswith(SKIPPED)


def check(root='.'):
    """Check `root`; print findings to stderr and return 1, or report clean and return 0."""
    allowed = load_allowlist()
    base = Path(root)
    with open(base / 'settings' / 'repository-settings.json', encoding='utf-8') as f:
        settings = json.load(f)
    findings = table_findings(settings)
    listing = subprocess.run(['git', '-C', str(base), 'ls-files', '-z'],
                             check=True, capture_output=True)
    for path in listing.stdout.decode('utf-8', errors='replace').split('\0'):
        if not path or skipped(path):
            continue
        try:
            text = (base / path).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        findings.extend(name_findings(path, text, allowed))
    for finding in findings:
        print(finding, file=sys.stderr)
    if findings:
        return 1
    print('==> consumer names: none outside helpers/consumer_names.toml')
    return 0


def selftest():
    failed = 0

    def fail(message):
        nonlocal failed
        failed += 1
        print(f'FAIL {message}', file=sys.stderr)

    for name in RETIRED:
        got = table_findings({name: {}})
        want = [f'settings/repository-settings.json: the retired table {name} returned; '
                "a repository's own .github/repository-settings.toml is the only source"]
        if got != want:
            fail(f'table_findings({name!r}) gave {got!r}, wanted {want!r}')
    for settings in ({}, {'template': {}, 'profiles': {}}):
        got = table_findings(settings)
        if got:
            fail(f'table_findings({settings!r}) gave {got!r}, wanted none')

    allowed = {'partsfoundry/crate-workflows': 'the template'}
    bad_name = 'partsfoundry/' + 'example_thing'
    got = name_findings('a.md', 'see partsfoundry/' + 'example_thing here\n', allowed)
    if len(got) != 1 or bad_name not in got[0] or ':1:' not in got[0]:
        fail(f'a refused name gave {got!r}, wanted one finding naming {bad_name!r} at :1:')
    for text, want in (
            ('uses partsfoundry/crate-workflows here\n', 0),
            ('uses partsfoundry/crate-workflows.git here\n', 0),
            ('uses nifeos/record here\n', 1),
            ('not-nifeos/x partsfoundry-fork/x nifeos/..\n', 0),
            ('* @partsfoundry/crate-maintainers\norgs/partsfoundry/teams/opt-team\n', 0)):
        got = name_findings('a.md', text, allowed)
        if len(got) != want:
            fail(f'{text!r} gave {got!r}, wanted {want} finding(s)')
    got = name_findings('a.md', 'nifeos/moho_abi.\n', {'nifeos/moho_abi': 'x'})
    if got:
        fail(f'an allowed name with a trailing dot gave {got!r}, wanted none')

    for path in ('CHANGELOG.md', 'CHANGELOG-archive.md', 'changelog.d/606-x.md',
                 'docs/stranger-test-runs/r.md'):
        if not skipped(path):
            fail(f'skipped({path!r}) is false')
    if skipped('README.md'):
        fail("skipped('README.md') is true")

    mapping = parse_allowlist(
        {'allow': [{'repository': 'partsfoundry/crate-workflows', 'reason': 'the template'}]}, 'x')
    if mapping != {'partsfoundry/crate-workflows': 'the template'}:
        fail(f'parse_allowlist gave {mapping!r}')
    for entry, missing in (({'repository': 'partsfoundry/crate-workflows'}, 'reason'),
                           ({'repository': '', 'reason': 'x'}, 'repository'),
                           ({'reason': 'the template'}, 'repository'),
                           ({'repository': 'partsfoundry/crate-workflows', 'reason': ''}, 'reason')):
        want = f'consumer_names: x: an allow entry needs {missing}'
        try:
            parse_allowlist({'allow': [entry]}, 'x')
        except SystemExit as error:
            if str(error) != want:
                fail(f'the allowlist error gave {str(error)!r}, wanted {want!r}')
        else:
            fail(f'parse_allowlist accepted an entry missing {missing}')

    import contextlib
    import io
    import tempfile

    def git(root, *args):
        subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        git(root, 'init', '-q')
        (root / 'settings').mkdir()
        (root / 'changelog.d').mkdir()
        settings = root / 'settings' / 'repository-settings.json'
        tracked = root / 'note.md'
        settings.write_text('{}', encoding='utf-8')
        tracked.write_text('clean\n', encoding='utf-8')
        git(root, 'add', 'settings/repository-settings.json', 'note.md')

        def run_check():
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return check(root)

        if run_check() != 0:
            fail('check(root) refused a clean tree')
        settings.write_text('{"kinds": {}}', encoding='utf-8')
        if run_check() != 1:
            fail('check(root) passed a retired settings table')
        settings.write_text('{}', encoding='utf-8')
        tracked.write_text('see ' + 'partsfoundry/' + 'example_thing here\n', encoding='utf-8')
        if run_check() != 1:
            fail('check(root) passed a tracked file naming an un-allowlisted repository')
        tracked.write_text('clean\n', encoding='utf-8')
        fragment = root / 'changelog.d' / '670-x.md'
        fragment.write_text('see ' + 'partsfoundry/' + 'example_thing here\n', encoding='utf-8')
        git(root, 'add', 'changelog.d/670-x.md')
        if run_check() != 0:
            fail('check(root) refused a name in changelog.d/')

    print('consumer_names selftest: %s' % ('FAILED' if failed else 'ok'))
    return 1 if failed else 0


def main(argv):
    args = argv[1:]
    if args == ['--selftest']:
        return selftest()
    if args[:1] == ['--check'] and len(args) <= 2:
        return check(args[1] if len(args) == 2 else '.')
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
