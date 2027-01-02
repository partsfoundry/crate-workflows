#!/usr/bin/env python3
"""Apply an approved list of settings differences.

    python3 helpers/settings_approved.py --selftest

This helper holds the apply logic, its command-line entry point and its selftest. The manual is
`script/apply-approved-settings`. Every new name here is provisional until calef's naming pass:
`script/apply-approved-settings`, `helpers/settings_approved.py`, the `--ruleset-backup` option,
`GitHub.dispatch`, the backup file's keys `repo`, `list` and `details`, and the report lines.
"""

import datetime
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organization  # noqa: E402
import settings_list  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TAG = re.compile(r'^v[1-9][0-9]*$')
SHA = re.compile(r'^[0-9a-fA-F]{40}$')


class ListError(ValueError):
    """A malformed or untrusted approved list (exit 2)."""


def validate(document, template):
    """Raise ListError unless `document` is a valid approved list for `template`."""
    if not isinstance(document, dict):
        raise ListError('approved list document must be a JSON object')
    version = document.get('version')
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise ListError('version must be the integer 1')
    named = document.get('template')
    if not isinstance(named, str):
        raise ListError(f'template must be a string, not {named!r}')
    if named != template:
        raise ListError(f'template is {named!r}, not the trusted {template!r}')
    repositories = document.get('repositories')
    if not isinstance(repositories, list):
        raise ListError('repositories must be a list')
    if 'apart' in document and not isinstance(document['apart'], list):
        raise ListError('apart must be a list')
    seen = set()
    for index, entry in enumerate(repositories):
        if not isinstance(entry, dict):
            raise ListError(f'repositories[{index}] must be an object')
        repo = entry.get('repo')
        if not isinstance(repo, str) or not settings_list.REPOSITORY.fullmatch(repo):
            raise ListError(f'repositories[{index}].repo is {repo!r}, not an owner/name pair')
        if repo in seen:
            raise ListError(f'repository {repo} appears twice in repositories')
        seen.add(repo)
        tag = entry.get('tag')
        if not isinstance(tag, str) or not TAG.fullmatch(tag):
            raise ListError(f'{repo}: tag is {tag!r}, not a release tag')
        sha = entry.get('sha')
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise ListError(f'{repo}: sha is {sha!r}, not 40 hexadecimal digits')
        members = entry.get('members')
        if not isinstance(members, list):
            raise ListError(f'{repo}: members must be a list')
        for member_index, member in enumerate(members):
            if not isinstance(member, str) or not member:
                raise ListError(
                    f'{repo}: members[{member_index}] is {member!r}, not a non-empty string')
        differences = entry.get('differences')
        if not isinstance(differences, list):
            raise ListError(f'{repo}: differences must be a list')
        for difference_index, difference in enumerate(differences):
            if not isinstance(difference, str):
                raise ListError(
                    f'{repo}: differences[{difference_index}] is {difference!r}, not a string')
    return document


def run_release_apply(release_dir, repo, members):
    """Run the pinned release's own `script/apply-settings` for `repo` and `members`."""
    args = []
    for member in members:
        args += ['--member', member]
    result = subprocess.run(
        [sys.executable, str(Path(release_dir) / 'script' / 'apply-settings'), repo, *args],
        capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def read_rulesets(repo, gh):
    """The repository's ruleset listing and every ruleset detail, in order."""
    listing = gh.json(f'repos/{repo}/rulesets?per_page=100')
    if not isinstance(listing, list):
        raise settings_list.ApiError(f'rulesets listing for {repo} is not a list')
    details = []
    for item in listing:
        ruleset_id = item.get('id') if isinstance(item, dict) else None
        details.append(gh.json(f'repos/{repo}/rulesets/{ruleset_id}'))
    return {'repo': repo, 'list': listing, 'details': details}


def backup_file(backup_dir, repo):
    """The backup path for `repo` inside `backup_dir`."""
    return Path(backup_dir) / (repo.replace('/', '__') + '.json')


def write_backup(path, backup):
    """Write the backup JSON, refusing an existing file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as handle:
        handle.write((json.dumps(backup, indent=2) + '\n').encode('utf-8'))


def last_line(out, err):
    """The last non-empty line of `out`, else of `err`, else the empty string."""
    for text in (out, err):
        lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return ''


def apply_entry(entry, template, gh, cache, backup_dir, fetch_release):
    """Process one approved entry and return its outcome."""
    repo = entry['repo']
    try:
        _, has_glob = settings_list.manifest_members(gh, repo)
    except settings_list.ApiError as e:
        return {'repo': repo, 'outcome': 'refused', 'reason': str(e), 'workflows': []}
    members_override = list(entry['members']) if has_glob else None

    def fetch_approved(template_name, tag, sha, dest):
        if template_name != template or (tag, sha) != (entry['tag'], entry['sha']):
            raise RuntimeError(
                f'{repo} pins {tag} {sha}, not the approved {entry["tag"]} {entry["sha"]}')
        return fetch_release(template_name, tag, sha, dest)

    result = settings_list.check_repository(
        repo, gh, template, cache, members_override=members_override,
        fetch_release=fetch_approved)

    def refused(reason):
        return {'repo': repo, 'outcome': 'refused', 'reason': reason, 'workflows': []}

    def failed(reason):
        return {'repo': repo, 'outcome': 'failed', 'reason': reason, 'workflows': []}

    if result['state'] == 'clean':
        return refused('now clean')
    if result['state'] != 'list':
        return refused('; '.join(result['reasons']) or 'apart')
    if result['tag'] != entry['tag'] or result['sha'].lower() != entry['sha'].lower():
        return refused(
            f"pinned release is {result['tag']} {result['sha']}, approved "
            f"{entry['tag']} {entry['sha']}")
    if result['members'] != entry['members']:
        return refused(f"members are {result['members']}, approved {entry['members']}")
    if sorted(result['differences']) != sorted(entry['differences']):
        return refused('differences changed since approval: ' +
                       '; '.join(sorted(result['differences'])))

    release_dir = cache[(result['tag'], result['sha'])]

    path = backup_file(backup_dir, repo)
    try:
        backup = read_rulesets(repo, gh)
    except settings_list.ApiError as e:
        return failed(f'rulesets backup read failed: {e}')
    try:
        write_backup(path, backup)
    except OSError as e:
        return failed(f'cannot write ruleset backup {path}: {e}')

    rc, out, err = run_release_apply(release_dir, repo, result['members'])
    sys.stdout.write(out or '')
    sys.stdout.flush()
    sys.stderr.write(err or '')
    sys.stderr.flush()
    if rc != 0:
        return failed(f'apply-settings exited {rc}: {last_line(out, err)}')

    rc, out, err = settings_list.run_release_check(release_dir, repo, result['members'])
    sys.stdout.write(out or '')
    sys.stdout.flush()
    sys.stderr.write(err or '')
    sys.stderr.flush()
    if rc != 0:
        return failed(f'check-settings after apply exited {rc}: {last_line(out, err)}')

    dispatched = []
    for workflow in result['workflow_files']:
        try:
            gh.dispatch(repo, workflow)
        except settings_list.ApiError as e:
            reason = f'dispatch {workflow} failed: {e}'
            if dispatched:
                reason += f'; dispatched {", ".join(dispatched)}'
            return failed(reason)
        dispatched.append(workflow)
    if not result['workflow_files']:
        return failed('no weekly workflow file pins the release')
    return {'repo': repo, 'outcome': 'applied', 'reason': 'check-settings clean',
            'workflows': list(result['workflow_files'])}


def apply_list(document, template, gh, cache, backup_dir, fetch_release, report):
    """Apply each entry in order, reporting each outcome as soon as it is done."""
    outcomes = []
    for entry in document['repositories']:
        outcome = apply_entry(entry, template, gh, cache, backup_dir, fetch_release)
        report(outcome)
        outcomes.append(outcome)
    return outcomes


def report_line(outcome):
    """One report line for an outcome."""
    repo = outcome['repo']
    if outcome['outcome'] == 'applied':
        workflows = ', '.join(outcome['workflows'])
        return (f"apply-approved-settings: {repo}: applied; {outcome['reason']}; "
                f"dispatched {workflows}")
    if outcome['outcome'] == 'refused':
        return f"apply-approved-settings: {repo}: refused: {outcome['reason']}"
    return f"apply-approved-settings: {repo}: failed: {outcome['reason']}"


def usage():
    return ('usage: script/apply-approved-settings <list.json> [--ruleset-backup DIR]\n'
            '       script/apply-approved-settings --selftest')


def main(argv, gh=None, fetch_release=settings_list.fetch_release, cache=None):
    """The command-line entry point."""
    args = list(argv[1:])
    if args == ['--selftest']:
        return selftest()
    list_path = None
    ruleset_backup = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--ruleset-backup':
            if index + 1 >= len(args) or ruleset_backup is not None:
                print(usage(), file=sys.stderr, flush=True)
                return 2
            ruleset_backup = args[index + 1]
            index += 2
        elif arg.startswith('-'):
            print(usage(), file=sys.stderr, flush=True)
            return 2
        else:
            if list_path is not None:
                print(usage(), file=sys.stderr, flush=True)
                return 2
            list_path = arg
            index += 1
    if list_path is None:
        print(usage(), file=sys.stderr, flush=True)
        return 2
    try:
        data = Path(list_path).read_bytes()
    except OSError as e:
        print(f'apply-approved-settings: cannot read {list_path}: {e}', file=sys.stderr,
              flush=True)
        return 2
    digest = hashlib.sha256(data).hexdigest()
    try:
        document = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        print(f'apply-approved-settings: {list_path}: malformed list: {e}', file=sys.stderr,
              flush=True)
        return 2
    try:
        template = organization.load()['repository']
    except organization.OrganizationError as e:
        print(f'apply-approved-settings: {e}', file=sys.stderr, flush=True)
        return 2
    try:
        validate(document, template)
    except ListError as e:
        print(f'apply-approved-settings: {e}', file=sys.stderr, flush=True)
        return 2
    if ruleset_backup is not None:
        backup_dir = Path(ruleset_backup)
    else:
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup_dir = Path.cwd() / 'ruleset-backups' / stamp
    print(f'Approved list sha256 {digest}', flush=True)
    print(f'apply-approved-settings: ruleset backups in {backup_dir}', flush=True)
    github = gh if gh is not None else settings_list.GitHub()
    if cache is not None:
        outcomes = apply_list(document, template, github, cache, backup_dir, fetch_release,
                              lambda outcome: print(report_line(outcome), flush=True))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            outcomes = apply_list(document, template, github,
                                  {settings_list.ROOT_KEY: Path(tmp)}, backup_dir,
                                  fetch_release,
                                  lambda outcome: print(report_line(outcome), flush=True))
    return 1 if any(o['outcome'] in ('refused', 'failed') for o in outcomes) else 0


def selftest():
    """The offline selftest, with a fake GitHub and fixture release directories."""
    import contextlib
    import io
    import os
    import shutil

    ok = True

    def check(condition, name, detail=''):
        nonlocal ok
        if not condition:
            ok = False
            print(f'FAIL {name}' + (f': {detail}' if detail else ''))

    class NoGitHub:
        def __init__(self):
            self.calls = []

        def __getattr__(self, name):
            def fail(*args, **kwargs):
                self.calls.append(name)
                raise AssertionError(f'GitHub.{name} called')
            return fail

    class FakeGitHub:
        def __init__(self, workflow_files=None, tags=None, manifests=None, rulesets=None,
                     ruleset_details=None, dispatch_error=None):
            self.workflow_files_map = workflow_files or {}
            self.tags_map = tags or {}
            self.manifest_map = manifests or {}
            self.ruleset_map = rulesets or {}
            self.ruleset_detail_map = ruleset_details or {}
            self.dispatch_error = dispatch_error
            self.dispatch_calls = []
            self.json_calls = []
            self.stdout_at_first_call = None

        def default_branch(self, repo):
            if self.stdout_at_first_call is None:
                self.stdout_at_first_call = sys.stdout.getvalue()
            return 'main'

        def workflow_files(self, repo, branch):
            value = self.workflow_files_map.get(repo, [])
            if isinstance(value, Exception):
                raise value
            return value

        def tags(self, template_name):
            value = self.tags_map.get(template_name, {})
            if isinstance(value, Exception):
                raise value
            return value

        def raw(self, path):
            if path.endswith('/contents/Cargo.toml'):
                repo = path[len('repos/'):-len('/contents/Cargo.toml')]
                value = self.manifest_map.get(
                    repo, settings_list.ApiError('gh: Not Found (HTTP 404)'))
            elif path.endswith('/contents/.github/repository-settings.toml'):
                value = 'profile = "published-crate"\n'
            else:
                value = settings_list.ApiError('gh: Not Found (HTTP 404)')
            if isinstance(value, Exception):
                raise value
            return value

        def last_run_jobs(self, repo, branch, workflow_key):
            return None, f'no run of workflow {workflow_key!r}'

        def json(self, path):
            self.json_calls.append(path)
            match = re.fullmatch(r'repos/(.+)/rulesets\?per_page=100', path)
            if match:
                value = self.ruleset_map.get(match.group(1), [])
            else:
                match = re.fullmatch(r'repos/(.+)/rulesets/([^/?]+)', path)
                if match:
                    value = self.ruleset_detail_map.get((match.group(1), match.group(2)))
                    if value is None:
                        value = settings_list.ApiError(f'gh: Not Found (HTTP 404) for {path}')
                else:
                    value = settings_list.ApiError(f'gh: unexpected {path}')
            if isinstance(value, Exception):
                raise value
            return value

        def dispatch(self, repo, workflow):
            self.dispatch_calls.append((repo, workflow))
            error = self.dispatch_error
            if isinstance(error, dict):
                error = error.get(workflow)
            if error is not None:
                raise error

    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        log = scratch / 'log.jsonl'
        log.write_text('', encoding='utf-8')
        template = organization.load()['repository']
        sha38 = 'a' * 40
        sha41 = 'b' * 40
        diff = "metadata.description: file says 'a', repository has 'b'"
        diff2 = "metadata.description: file says 'c', repository has 'd'"
        pin38 = f'{template}/.github/workflows/weekly.yml@{sha38}'
        pin41 = f'{template}/.github/workflows/weekly.yml@{sha41}'

        def weekly_text(pin):
            return f'jobs:\n  weekly:\n    uses: {pin}\n'

        def workflow_map(pins):
            return {repo: [('weekly.yml', weekly_text(pin))] for repo, pin in pins.items()}

        def header(repo, differences):
            lines = [
                f'check-settings: {len(differences)} difference(s) between the template and '
                f'{repo}:']
            lines += [f'  - {difference}' for difference in differences]
            return '\n'.join(lines) + '\n'

        def base_settings():
            return {
                'template': {'organization': 'partsfoundry', 'repository': template,
                             'repositories_elsewhere': []},
                'metadata': {'topics': []},
                'actions': {'patterns_allowed': []},
                'environment': {'name': 'crates-io', 'reviewers': ['someone']},
                'rulesets': [
                    {'name': 'main', 'enforcement': 'active',
                     'rules': {'required_status_checks': {
                         'required_status_checks': []}}},
                    {'name': 'tags', 'enforcement': 'active',
                     'rules': {'creation': True}},
                ],
                'profiles': {'published-crate': {}},
            }

        release_counter = [0]

        def make_release(responses, apply_answers):
            release_counter[0] += 1
            directory = scratch / 'releases' / f'r{release_counter[0]}'
            (directory / 'script').mkdir(parents=True)
            (directory / 'settings').mkdir()
            (directory / 'responses.json').write_text(
                json.dumps(responses), encoding='utf-8')
            (directory / 'apply.json').write_text(
                json.dumps(apply_answers), encoding='utf-8')
            check_script = (
                '#!/usr/bin/env python3\n'
                'import json, sys\n'
                'from pathlib import Path\n'
                f'log = Path({str(log)!r})\n'
                'here = Path(__file__).resolve().parent.parent\n'
                'with log.open("a") as f:\n'
                '    f.write(json.dumps({"script": "check-settings", '
                '"argv": sys.argv[1:]}) + "\\n")\n'
                'responses = json.loads((here / "responses.json").read_text())\n'
                'repo = sys.argv[1]\n'
                'answers = responses.get(repo, responses.get("*", [{"rc": 0}]))\n'
                'counts_path = here / ".counts.json"\n'
                'counts = json.loads(counts_path.read_text()) if counts_path.exists() else {}\n'
                'n = counts.get(repo, 0)\n'
                'counts[repo] = n + 1\n'
                'counts_path.write_text(json.dumps(counts))\n'
                'answer = answers[min(n, len(answers) - 1)]\n'
                'sys.stdout.write(answer.get("stdout", ""))\n'
                'sys.stderr.write(answer.get("stderr", ""))\n'
                'sys.exit(answer.get("rc", 0))\n')
            apply_script = (
                '#!/usr/bin/env python3\n'
                'import json, sys\n'
                'from pathlib import Path\n'
                f'log = Path({str(log)!r})\n'
                'here = Path(__file__).resolve().parent.parent\n'
                'repo = sys.argv[1]\n'
                'answers = json.loads((here / "apply.json").read_text())\n'
                'answer = answers.get(repo, answers.get("*", {"rc": 0}))\n'
                'probe = answer.get("backup_probe")\n'
                'exists = Path(probe).exists() if probe else None\n'
                'with log.open("a") as f:\n'
                '    f.write(json.dumps({"script": "apply-settings", '
                '"argv": sys.argv[1:], "backup_exists": exists}) + "\\n")\n'
                'sys.stdout.write(answer.get("stdout", ""))\n'
                'sys.stderr.write(answer.get("stderr", ""))\n'
                'sys.exit(answer.get("rc", 0))\n')
            for name, text in (('check-settings', check_script), ('apply-settings', apply_script)):
                path = directory / 'script' / name
                path.write_text(text, encoding='utf-8')
                path.chmod(0o755)
            (directory / 'settings' / 'repository-settings.json').write_text(
                json.dumps(base_settings()), encoding='utf-8')
            return directory

        def log_count():
            return len(log.read_text(encoding='utf-8').splitlines())

        def log_since(start):
            lines = log.read_text(encoding='utf-8').splitlines()
            return [json.loads(line) for line in lines[start:]]

        def entry(repo, tag='v38', sha=None, members=None, differences=None):
            return {'repo': repo, 'tag': tag, 'sha': sha or sha38,
                    'members': list(members or []),
                    'differences': list(differences if differences is not None else [diff])}

        def document(entries, apart=None, template_name=None):
            out = {'version': 1, 'template': template_name or template,
                   'repositories': entries}
            if apart is not None:
                out['apart'] = apart
            return out

        def write_list(name, doc=None, raw=None):
            path = scratch / name
            if raw is not None:
                data = raw if isinstance(raw, bytes) else raw.encode('utf-8')
            else:
                data = (json.dumps(doc, indent=2) + '\n').encode('utf-8')
            path.write_bytes(data)
            return path

        def never_fetch():
            calls = []

            def fetch(template_name, tag, sha, dest):
                calls.append((template_name, tag, sha, dest))
                raise RuntimeError('fetch_release must not be called')

            return fetch, calls

        def copy_fetch(source):
            calls = []

            def fetch(template_name, tag, sha, dest):
                calls.append((template_name, tag, sha, dest))
                shutil.copytree(source, dest)

            return fetch, calls

        def run_cli(args, gh, fetch, cache=None, cwd=None):
            stdout, stderr = io.StringIO(), io.StringIO()
            saved = os.getcwd()
            try:
                if cwd is not None:
                    os.chdir(cwd)
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    code = main(['apply-approved-settings', *args], gh=gh,
                                fetch_release=fetch, cache=cache)
            finally:
                os.chdir(saved)
            return code, stdout.getvalue(), stderr.getvalue()

        cache_root = scratch / 'cache-root'
        cache_root.mkdir()

        def seeded_cache(release_dir, tag='v38', sha=None):
            sha = sha or sha38
            return {settings_list.ROOT_KEY: cache_root, (tag, sha): release_dir}

        # Case 1: malformed lists and usage errors exit 2 with no GitHub call or write.
        no_gh = NoGitHub()
        fetch, fetch_calls = never_fetch()
        bad_backup = scratch / 'case1-backup'
        offset = log_count()
        valid_path = write_list('case1-valid.json', document([entry('o/a')]))
        malformed = [
            ('invalid JSON', 'not json', 'malformed list'),
            ('non-object', json.dumps([]), 'object'),
            ('missing repositories',
             json.dumps({'version': 1, 'template': template}), 'repositories'),
            ('bad tag v0', json.dumps(document([entry('o/a', tag='v0')])), 'tag'),
            ('bad tag v01', json.dumps(document([entry('o/a', tag='v01')])), 'tag'),
            ('bad tag main', json.dumps(document([entry('o/a', tag='main')])), 'tag'),
            ('bad sha 39', json.dumps(document([entry('o/a', sha='a' * 39)])), 'sha'),
            ('bad sha non-hex', json.dumps(document([entry('o/a', sha='g' * 40)])), 'sha'),
            ('non-string member', json.dumps(document([entry('o/a', members=[1])])), 'members'),
            ('duplicate repository',
             json.dumps(document([entry('o/a'), entry('o/a')])), 'o/a'),
            ('version true',
             json.dumps({'version': True, 'template': template, 'repositories': []}), 'version'),
            ('bad apart',
             json.dumps({'version': 1, 'template': template, 'repositories': [],
                         'apart': 'nope'}), 'apart'),
        ]
        for index, (name, raw, expected) in enumerate(malformed):
            path = write_list(f'case1-{index}.json', raw=raw)
            code, out, err = run_cli(
                [str(path), '--ruleset-backup', str(bad_backup)], gh=no_gh, fetch=fetch)
            check(code == 2 and expected in err,
                  f'malformed list ({name}) exits 2 naming the field',
                  f'code {code}, stderr {err!r}')
        usage_cases = [
            ('missing list path', []),
            ('missing --ruleset-backup value', [str(valid_path), '--ruleset-backup']),
            ('unknown option', ['--unknown']),
            ('extra positional', [str(valid_path), str(valid_path)]),
            ('missing list file', [str(scratch / 'no-such-list.json')]),
        ]
        for name, args in usage_cases:
            code, out, err = run_cli(args, gh=no_gh, fetch=fetch)
            check(code == 2 and err.strip() != '',
                  f'{name} exits 2 with a message on standard error',
                  f'code {code}, stderr {err!r}')
        check(not no_gh.calls and not fetch_calls and not bad_backup.exists() and
              log_since(offset) == [],
              'malformed lists and usage errors make no GitHub call, clone, backup or apply',
              f'gh {no_gh.calls!r}, fetch {fetch_calls!r}, backup {bad_backup.exists()}')

        # Case 2: a list naming another template exits 2 and names the trusted template.
        bad_template = write_list(
            'case2.json', document([entry('o/a')], template_name='other/template'))
        offset = log_count()
        backup = scratch / 'case2-backup'
        code, out, err = run_cli(
            [str(bad_template), '--ruleset-backup', str(backup)], gh=no_gh, fetch=fetch)
        check(code == 2 and template in err and 'other/template' in err,
              'a list whose template differs exits 2 naming both templates',
              f'code {code}, stderr {err!r}')
        check(not no_gh.calls and not fetch_calls and not backup.exists() and
              log_since(offset) == [],
              'a template mismatch makes no GitHub call, clone, backup or apply')

        # Case 3: changed differences are refused with no clone, backup or apply.
        release = make_release(
            {'o/diff': [{'rc': 1, 'stdout': header('o/diff', [diff])}]},
            {'*': {'rc': 0}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/diff': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case3.json', document([
            entry('o/diff', differences=["metadata.description: file says 'x', repository has 'y'"])]))
        backup = scratch / 'case3-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'differences changed since approval' in out and
              'o/diff: refused' in out,
              'changed differences are refused', f'code {code}, stdout {out!r}')
        check(not fetch_calls and not backup.exists() and
              [item['script'] for item in entries] == ['check-settings'] and
              not gh.dispatch_calls,
              'changed differences make no clone, backup, apply or dispatch',
              f'fetch {fetch_calls!r}, entries {entries!r}, backup {backup.exists()}')

        # Case 4: a moved pin is refused with no clone, backup or apply.
        release = make_release(
            {'o/moved': [{'rc': 1, 'stdout': header('o/moved', [diff])}]},
            {'*': {'rc': 0}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/moved': pin41}),
                        tags={template: {'v38': sha38, 'v41': sha41}})
        path = write_list('case4.json', document([entry('o/moved')]))
        backup = scratch / 'case4-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'refused' in out and 'v41' in out and sha41 in out,
              'a moved pin is refused naming the moved pin', f'code {code}, stdout {out!r}')
        check(not fetch_calls and not backup.exists() and
              not any(item['script'] == 'apply-settings' for item in entries) and
              not gh.dispatch_calls,
              'a moved pin makes no clone, backup, apply or dispatch',
              f'fetch {fetch_calls!r}, entries {entries!r}')

        # Case 5: a repository that is now clean is refused.
        release = make_release(
            {'o/clean': [{'rc': 0, 'stdout': '==> check-settings: o/clean matches\n'}]},
            {'*': {'rc': 0}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/clean': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case5.json', document([entry('o/clean')]))
        backup = scratch / 'case5-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'now clean' in out and 'refused' in out,
              'a repository that is now clean is refused', f'code {code}, stdout {out!r}')
        check(not fetch_calls and not backup.exists() and
              [item['script'] for item in entries] == ['check-settings'] and
              not gh.dispatch_calls,
              'a clean repository makes no clone, backup, apply or dispatch')

        # Case 6: a repository that is now apart is refused.
        release = make_release(
            {'o/apart': [{'rc': 1, 'stdout': header(
                'o/apart', ['label batching: not in the palette'])}]},
            {'*': {'rc': 0}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/apart': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case6.json', document([
            entry('o/apart', differences=['label batching: not in the palette'])]))
        backup = scratch / 'case6-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'refused' in out and 'label batching' in out,
              'a repository that is now apart is refused', f'code {code}, stdout {out!r}')
        check(not backup.exists() and
              not any(item['script'] == 'apply-settings' for item in entries),
              'an apart repository makes no backup or apply',
              f'entries {entries!r}, backup {backup.exists()}')

        # Case 7: a non-glob repository whose members changed is refused.
        release = make_release(
            {'o/ws': [{'rc': 1, 'stdout': header('o/ws', [diff])}]},
            {'*': {'rc': 0}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/ws': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/ws': '[package]\nname = "a"\n[workspace]\nmembers = ["oracle"]\n'})
        path = write_list('case7.json', document([entry('o/ws', members=[])]))
        backup = scratch / 'case7-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and "members are ['oracle', 'a'], approved []" in out,
              'a non-glob repository whose members changed is refused',
              f'code {code}, stdout {out!r}')
        check(entries and entries[0]['argv'] ==
              ['o/ws', '--member', 'oracle', '--member', 'a'] and
              not backup.exists() and
              not any(item['script'] == 'apply-settings' for item in entries),
              'changed members make no backup or apply',
              f'entries {entries!r}, backup {backup.exists()}')

        # Case 8: differences compare sorted, so a reversed approved list is applied.
        release = make_release(
            {'o/sorted': [
                {'rc': 1, 'stdout': header('o/sorted', [diff, diff2])},
                {'rc': 0, 'stdout': '==> check-settings: o/sorted matches\n'},
            ]},
            {'o/sorted': {'rc': 0, 'stdout': 'applied\n', 'stderr': ''}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/sorted': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case8.json', document([
            entry('o/sorted', differences=[diff2, diff])]))
        backup = scratch / 'case8-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 0 and 'o/sorted: applied; check-settings clean; dispatched weekly.yml' in out,
              'differences compare sorted and the entry is applied',
              f'code {code}, stdout {out!r}')
        check([item['script'] for item in entries] ==
              ['check-settings', 'apply-settings', 'check-settings'] and
              gh.dispatch_calls == [('o/sorted', 'weekly.yml')] and
              (backup / 'o__sorted.json').exists(),
              'sorted differences run apply, recheck and dispatch',
              f'entries {entries!r}, dispatch {gh.dispatch_calls!r}')

        # Case 9: a glob workspace listed with --members is applied.
        release = make_release(
            {'o/glob': [
                {'rc': 1, 'stdout': header('o/glob', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/glob matches\n'},
            ]},
            {'o/glob': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/glob': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/glob': '[workspace]\nmembers = ["crates/*"]\n'})
        path = write_list('case9.json', document([
            entry('o/glob', members=['pkg_b', 'pkg_a'])]))
        backup = scratch / 'case9-backup'
        cache_glob = scratch / 'cache-glob'
        cache_glob.mkdir()
        offset = log_count()
        fetch, fetch_calls = copy_fetch(release)
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache={settings_list.ROOT_KEY: cache_glob})
        entries = log_since(offset)
        expected_argv = ['o/glob', '--member', 'pkg_b', '--member', 'pkg_a']
        check(code == 0 and
              'apply-approved-settings: o/glob: applied; check-settings clean; '
              'dispatched weekly.yml' in out,
              'a glob workspace listed with --members is applied',
              f'code {code}, stdout {out!r}, stderr {err!r}')
        check(len(fetch_calls) == 1 and fetch_calls[0][:3] == (template, 'v38', sha38) and
              str(fetch_calls[0][3]) == str(cache_glob / f'v38-{sha38}'),
              'the approved release is fetched once under its key',
              repr(fetch_calls))
        check([item['script'] for item in entries] ==
              ['check-settings', 'apply-settings', 'check-settings'] and
              all(item['argv'] == expected_argv for item in entries),
              'compare, apply and recheck receive the approved members',
              repr(entries))
        check(gh.dispatch_calls == [('o/glob', 'weekly.yml')],
              'the weekly workflow is dispatched after the clean recheck',
              repr(gh.dispatch_calls))

        # Case 10: the backup holds the listing and every detail, written before apply.
        backup = scratch / 'case10-backup'
        backup_path = backup / 'o__glob.json'
        release = make_release(
            {'o/glob': [
                {'rc': 1, 'stdout': header('o/glob', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/glob matches\n'},
            ]},
            {'o/glob': {'rc': 0, 'stdout': '', 'stderr': '',
                        'backup_probe': str(backup_path)}})
        listing = [{'id': 1, 'name': 'main'}, {'id': 2, 'name': 'tags'}]
        detail1 = {'id': 1, 'name': 'main', 'rules': [{'type': 'creation'}]}
        detail2 = {'id': 2, 'name': 'tags', 'rules': []}
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/glob': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/glob': '[workspace]\nmembers = ["crates/*"]\n'},
            rulesets={'o/glob': listing},
            ruleset_details={('o/glob', '1'): detail1, ('o/glob', '2'): detail2})
        path = write_list('case10.json', document([
            entry('o/glob', members=['pkg_a'])]))
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 0 and backup_path.exists(),
              'the ruleset backup file is written', f'code {code}, stdout {out!r}')
        if backup_path.exists():
            parsed = json.loads(backup_path.read_text(encoding='utf-8'))
            check(parsed == {'repo': 'o/glob', 'list': listing,
                             'details': [detail1, detail2]} and
                  backup_path.read_text(encoding='utf-8').endswith('\n'),
                  'the backup holds the listing and every detail in order', repr(parsed))
        check(gh.json_calls == [
            'repos/o/glob/rulesets?per_page=100',
            'repos/o/glob/rulesets/1',
            'repos/o/glob/rulesets/2'],
            'the listing is read before each ruleset detail', repr(gh.json_calls))
        apply_entries = [item for item in entries if item['script'] == 'apply-settings']
        check(len(apply_entries) == 1 and apply_entries[0]['backup_exists'] is True,
              'the backup exists when apply runs', repr(apply_entries))

        # Case 11: the default backup directory and --ruleset-backup.
        cwd1 = scratch / 'cwd1'
        cwd1.mkdir()
        release = make_release(
            {'o/glob': [
                {'rc': 1, 'stdout': header('o/glob', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/glob matches\n'},
            ]},
            {'o/glob': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/glob': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/glob': '[workspace]\nmembers = ["crates/*"]\n'})
        path = write_list('case11a.json', document([
            entry('o/glob', members=['pkg_a'])]))
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli([str(path)], gh=gh, fetch=fetch,
                                 cache=seeded_cache(release), cwd=cwd1)
        found = list(cwd1.glob('ruleset-backups/*/o__glob.json'))
        check(code == 0 and len(found) == 1 and
              re.fullmatch(r'\d{8}T\d{6}Z', found[0].parent.name) is not None,
              'the default backup directory is ruleset-backups/<UTC stamp> under cwd',
              f'code {code}, found {found!r}')
        cwd2 = scratch / 'cwd2'
        cwd2.mkdir()
        custom = scratch / 'custom-backup'
        release = make_release(
            {'o/glob': [
                {'rc': 1, 'stdout': header('o/glob', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/glob matches\n'},
            ]},
            {'o/glob': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/glob': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/glob': '[workspace]\nmembers = ["crates/*"]\n'})
        path = write_list('case11b.json', document([
            entry('o/glob', members=['pkg_a'])]))
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(custom)], gh=gh, fetch=fetch,
            cache=seeded_cache(release), cwd=cwd2)
        check(code == 0 and (custom / 'o__glob.json').exists() and
              not (cwd2 / 'ruleset-backups').exists(),
              '--ruleset-backup names the backup directory',
              f'code {code}, custom {custom}')

        # Case 12: the digest line is printed before applying anything.
        release = make_release(
            {'o/digest': [
                {'rc': 1, 'stdout': header('o/digest', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/digest matches\n'},
            ]},
            {'o/digest': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/digest': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case12.json', document([entry('o/digest')]))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        backup = scratch / 'case12-backup'
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        lines = out.splitlines()
        check(code == 0 and len(lines) >= 2 and
              lines[0] == f'Approved list sha256 {digest}' and
              lines[1] == f'apply-approved-settings: ruleset backups in {backup}',
              'the digest line and backup line come first',
              f'code {code}, lines {lines!r}')
        check(gh.stdout_at_first_call is not None and
              gh.stdout_at_first_call.startswith(f'Approved list sha256 {digest}'),
              'the digest line precedes every GitHub call',
              repr(gh.stdout_at_first_call))

        # Case 13: a failed apply dispatches nothing.
        release = make_release(
            {'o/applyfail': [{'rc': 1, 'stdout': header('o/applyfail', [diff])}]},
            {'o/applyfail': {'rc': 1, 'stdout': 'apply failed line\n',
                             'stderr': 'apply stderr\n'}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/applyfail': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case13.json', document([entry('o/applyfail')]))
        backup = scratch / 'case13-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'failed: apply-settings exited 1' in out and
              'apply failed line' in out and 'apply stderr' in err,
              'a failed apply is reported with its output',
              f'code {code}, stdout {out!r}, stderr {err!r}')
        check([item['script'] for item in entries] == ['check-settings', 'apply-settings'] and
              not gh.dispatch_calls and (backup / 'o__applyfail.json').exists(),
              'a failed apply runs no recheck and dispatches nothing',
              f'entries {entries!r}, dispatch {gh.dispatch_calls!r}')

        # Case 14: a failed recheck after apply dispatches nothing.
        release = make_release(
            {'o/recheck': [
                {'rc': 1, 'stdout': header('o/recheck', [diff])},
                {'rc': 1, 'stdout': header('o/recheck', [diff]), 'stderr': 'recheck stderr\n'},
            ]},
            {'o/recheck': {'rc': 0, 'stdout': 'applied\n', 'stderr': ''}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/recheck': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case14.json', document([entry('o/recheck')]))
        backup = scratch / 'case14-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'failed: check-settings after apply exited 1' in out,
              'a failed recheck is reported', f'code {code}, stdout {out!r}')
        check([item['script'] for item in entries] ==
              ['check-settings', 'apply-settings', 'check-settings'] and
              not gh.dispatch_calls and (backup / 'o__recheck.json').exists(),
              'a failed recheck dispatches nothing',
              f'entries {entries!r}, dispatch {gh.dispatch_calls!r}')

        # Case 15: a failed dispatch exits 1 and reports failed.
        release = make_release(
            {'o/dispatchfail': [
                {'rc': 1, 'stdout': header('o/dispatchfail', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/dispatchfail matches\n'},
            ]},
            {'o/dispatchfail': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/dispatchfail': pin38}),
            tags={template: {'v38': sha38}},
            dispatch_error=settings_list.ApiError('HTTP 422'))
        path = write_list('case15.json', document([entry('o/dispatchfail')]))
        backup = scratch / 'case15-backup'
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        check(code == 1 and 'failed: dispatch weekly.yml failed: HTTP 422' in out,
              'a failed dispatch exits 1 and reports failed',
              f'code {code}, stdout {out!r}')
        check(gh.dispatch_calls == [('o/dispatchfail', 'weekly.yml')] and
              (backup / 'o__dispatchfail.json').exists(),
              'the dispatch failure follows an applied repository')

        # Case 16: one refused and one applied repository both report, and the exit is 1.
        release = make_release(
            {'o/refused': [{'rc': 0, 'stdout': '==> check-settings: o/refused matches\n'}],
             'o/applied': [
                 {'rc': 1, 'stdout': header('o/applied', [diff])},
                 {'rc': 0, 'stdout': '==> check-settings: o/applied matches\n'},
             ]},
            {'o/applied': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/refused': pin38, 'o/applied': pin38}),
            tags={template: {'v38': sha38}})
        path = write_list('case16.json', document([
            entry('o/refused'), entry('o/applied')]))
        backup = scratch / 'case16-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        refused_line = 'apply-approved-settings: o/refused: refused: now clean'
        applied_line = ('apply-approved-settings: o/applied: applied; check-settings clean; '
                        'dispatched weekly.yml')
        check(code == 1 and refused_line in out and applied_line in out and
              out.index(refused_line) < out.index(applied_line),
              'two repositories report both outcomes in order and exit 1',
              f'code {code}, stdout {out!r}')
        check(gh.dispatch_calls == [('o/applied', 'weekly.yml')] and
              (backup / 'o__applied.json').exists() and
              not (backup / 'o__refused.json').exists(),
              'a refusal does not stop the following repository',
              f'dispatch {gh.dispatch_calls!r}, entries {entries!r}')

        # Case 17: an existing backup file is left unchanged and no apply runs.
        release = make_release(
            {'o/existing': [
                {'rc': 1, 'stdout': header('o/existing', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/existing matches\n'},
            ]},
            {'o/existing': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(workflow_files=workflow_map({'o/existing': pin38}),
                        tags={template: {'v38': sha38}})
        path = write_list('case17.json', document([entry('o/existing')]))
        backup = scratch / 'case17-backup'
        backup.mkdir(parents=True)
        backup_path = backup / 'o__existing.json'
        known = b'{"repo": "o/existing", "keep": true}\n'
        backup_path.write_bytes(known)
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        entries = log_since(offset)
        check(code == 1 and 'failed: cannot write ruleset backup' in out,
              'an existing backup file fails the repository',
              f'code {code}, stdout {out!r}')
        check(backup_path.read_bytes() == known and
              [item['script'] for item in entries] == ['check-settings'] and
              not gh.dispatch_calls,
              'an existing backup file is unchanged and no apply runs',
              f'bytes {backup_path.read_bytes()!r}, entries {entries!r}')

        # Case 18: the Linux guard runs first, also before --selftest.
        fake_bin = scratch / 'bin'
        fake_bin.mkdir()
        uname = fake_bin / 'uname'
        uname.write_text('#!/bin/sh\necho Darwin\n', encoding='utf-8')
        uname.chmod(0o755)
        env = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ['PATH'])
        guard_run = subprocess.run(
            [str(ROOT / 'script' / 'apply-approved-settings'), '--selftest'],
            capture_output=True, text=True, env=env)
        check(guard_run.returncode == 1 and 'requires_linux:' in guard_run.stderr,
              'script/apply-approved-settings --selftest exits 1 with requires_linux',
              f'code {guard_run.returncode}, stderr {guard_run.stderr!r}')

        # Case 20: a cached moved release still refuses a pin that differs from approval.
        release = make_release(
            {'o/first': [
                {'rc': 1, 'stdout': header('o/first', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/first matches\n'},
            ],
             'o/moved': [{'rc': 1, 'stdout': header('o/moved', [diff])}]},
            {'o/first': {'rc': 0, 'stdout': '', 'stderr': ''},
             'o/moved': {'rc': 0, 'stdout': '', 'stderr': ''}})
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/first': pin41, 'o/moved': pin41}),
            tags={template: {'v38': sha38, 'v41': sha41}})
        path = write_list('case20.json', document([
            entry('o/first', tag='v41', sha=sha41),
            entry('o/moved', tag='v38', sha=sha38),
        ]))
        backup = scratch / 'case20-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        cache20 = {settings_list.ROOT_KEY: cache_root, ('v41', sha41): release}
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch, cache=cache20)
        entries = log_since(offset)
        check(code == 1 and
              'o/first: applied; check-settings clean; dispatched weekly.yml' in out and
              'o/moved: refused: pinned release is v41' in out,
              'a cached moved release refuses the pin that differs from approval',
              f'code {code}, stdout {out!r}')
        check(not fetch_calls and
              (backup / 'o__first.json').exists() and
              not (backup / 'o__moved.json').exists() and
              not any(item['script'] == 'apply-settings' and item['argv'][0] == 'o/moved'
                      for item in entries) and
              all(repo != 'o/moved' for repo, _ in gh.dispatch_calls),
              'the moved entry is refused with no backup, apply or dispatch',
              f'fetch {fetch_calls!r}, entries {entries!r}, dispatch {gh.dispatch_calls!r}')

        # Case 21: a failed rulesets read stops the repository before any write.
        release = make_release(
            {'o/listfail': [{'rc': 1, 'stdout': header('o/listfail', [diff])}],
             'o/detailfail': [{'rc': 1, 'stdout': header('o/detailfail', [diff])}]},
            {'*': {'rc': 0}})
        for name, rulesets, details in (
                ('o/listfail',
                 {'o/listfail': settings_list.ApiError('gh: HTTP 500')}, {}),
                ('o/detailfail',
                 {'o/detailfail': [{'id': 1}]},
                 {('o/detailfail', '1'): settings_list.ApiError('gh: HTTP 500')})):
            gh = FakeGitHub(workflow_files=workflow_map({name: pin38}),
                            tags={template: {'v38': sha38}},
                            rulesets=rulesets, ruleset_details=details)
            slug = name.split('/')[1]
            path = write_list(f'case21-{slug}.json', document([entry(name)]))
            backup = scratch / f'case21-{slug}-backup'
            offset = log_count()
            fetch, fetch_calls = never_fetch()
            code, out, err = run_cli(
                [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
                cache=seeded_cache(release))
            entries = log_since(offset)
            check(code == 1 and 'failed: rulesets backup read failed' in out and
                  not backup.exists() and
                  not any(item['script'] == 'apply-settings' for item in entries) and
                  not gh.dispatch_calls,
                  f'a failed rulesets read ({name}) stops before any write',
                  f'code {code}, stdout {out!r}, entries {entries!r}')

        # Case 22: a manifest read failure is refused with no write.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/manifestfail': pin38}),
            tags={template: {'v38': sha38}},
            manifests={'o/manifestfail': settings_list.ApiError('gh: HTTP 403')})
        path = write_list('case22.json', document([entry('o/manifestfail')]))
        backup = scratch / 'case22-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache={settings_list.ROOT_KEY: cache_root})
        entries = log_since(offset)
        check(code == 1 and 'refused:' in out and 'gh: HTTP 403' in out and
              not backup.exists() and
              not any(item['script'] == 'apply-settings' for item in entries) and
              not gh.dispatch_calls,
              'a failed manifest read is refused with no write',
              f'code {code}, stdout {out!r}, entries {entries!r}')

        # Case 23: a dispatch failure names the workflows already dispatched.
        release = make_release(
            {'o/twodispatch': [
                {'rc': 1, 'stdout': header('o/twodispatch', [diff])},
                {'rc': 0, 'stdout': '==> check-settings: o/twodispatch matches\n'},
            ]},
            {'o/twodispatch': {'rc': 0, 'stdout': '', 'stderr': ''}})
        two_files = [
            ('weekly.yml', weekly_text(pin38)),
            ('weekly2.yml', weekly_text(pin38)),
        ]
        gh = FakeGitHub(
            workflow_files={'o/twodispatch': two_files},
            tags={template: {'v38': sha38}},
            dispatch_error={'weekly2.yml': settings_list.ApiError('HTTP 403')})
        path = write_list('case23.json', document([entry('o/twodispatch')]))
        backup = scratch / 'case23-backup'
        offset = log_count()
        fetch, fetch_calls = never_fetch()
        code, out, err = run_cli(
            [str(path), '--ruleset-backup', str(backup)], gh=gh, fetch=fetch,
            cache=seeded_cache(release))
        check(code == 1 and
              'apply-approved-settings: o/twodispatch: failed: dispatch weekly2.yml failed: '
              'HTTP 403; dispatched weekly.yml' in out,
              'a dispatch failure names the workflows already dispatched',
              f'code {code}, stdout {out!r}')
        check(gh.dispatch_calls == [('o/twodispatch', 'weekly.yml'),
                                    ('o/twodispatch', 'weekly2.yml')],
              'both dispatch calls happen before the failure is reported',
              repr(gh.dispatch_calls))

    print('settings_approved selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
