#!/usr/bin/env python3
"""Check the settings of every public repository without a weekly settings check.

    python3 settings_watch.py --repository OWNER/NAME --org OWNER [--org OWNER]...
        [--settings PATH] [--dry-run]
    python3 settings_watch.py --selftest

Only a repository that carries its own active weekly settings check runs `script/check-settings`
on a schedule. This watch reads every public unarchived repository of each named organization and
judges the ones without such a check. A repository with no `.github/repository-settings.toml` is
listed as unclassified; a repository whose settings file or workflows cannot be read is listed as
unread. The watch keeps one `settings-drift` issue in `--repository`, opened or updated while any
difference or unread row remains and closed with a comment when none does. A dry run writes
nothing.

Each organization uses the environment variable `SETTINGS_WATCH_TOKEN_` followed by the
organization name in upper case, with `-` and `.` turned into `_`. A missing variable is an error
naming it, never a skip. The tokens are used for reads; the issue is filed with the ambient
`GH_TOKEN`. A rewrite keeps triage text above the marker and moves text between the marker and the
rendered paragraph above it. A change to the rows or unread lines adds one comment naming
repositories newly listed and no longer listed; an unchanged issue is left alone.

Exit 0 when the run did its work with no unread repository or organization, 1 when any repository
or organization was unread or an issue action failed, and 2 on a usage or settings error.

Name: provisional, from partsfoundry/crate-workflows#643. The helper, its workflow, the label and
the marker are provisional until calef's naming pass.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organization  # noqa: E402
import repository_settings  # noqa: E402
import settings_list  # noqa: E402
import settings_members  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'script' / 'check-settings'
SETTINGS = ROOT / 'settings' / 'repository-settings.json'

LABEL = 'settings-drift'
LABEL_COLOR = '7f3fbf'
LABEL_DESCRIPTION = 'The settings check found a difference between a repository and the template (helpers/settings_watch.py)'
MARKER = '<!-- settings-watch -->'
TITLE = 'The settings check found differences'
PARAGRAPH_START = 'The settings check found'
TEMPLATE_DIFF_PREFIXES = ('actions:', 'actions approval_policy:', 'actions allowlist')


class ApiError(Exception):
    """A call to the API that did not succeed."""


class MissingToken(Exception):
    """An organization's watch token environment variable is unset or empty."""


def is_404(message):
    text = str(message)
    return 'HTTP 404' in text or 'Not Found' in text


def api(method, path, body=None, raw=False, token=None):
    """One `gh api` call. `token` is `GH_TOKEN` for a read; None keeps the ambient token."""
    cmd = ['gh', 'api', '-X', method]
    if raw:
        cmd += ['-H', 'Accept: application/vnd.github.raw']
    cmd.append(path)
    if body is not None:
        cmd += ['--input', '-']
    env = dict(os.environ)
    if token is not None:
        env['GH_TOKEN'] = token
    try:
        done = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                              capture_output=True, text=True, check=False, env=env)
    except OSError as e:
        raise ApiError(f'gh did not start: {e}') from e
    if done.returncode != 0:
        lines = (done.stderr or done.stdout or 'no output').strip().splitlines() or ['no output']
        raise ApiError(f'{method} {path}: {lines[0]}')
    if raw:
        return done.stdout
    return json.loads(done.stdout) if done.stdout.strip() else None


def token_var(org):
    """The environment variable holding `org`'s read token."""
    return 'SETTINGS_WATCH_TOKEN_' + org.upper().replace('-', '_').replace('.', '_')


def resolve_tokens(orgs, environ):
    """{org: token} for every organization, refusing a missing or empty variable."""
    tokens = {}
    for org in orgs:
        name = token_var(org)
        value = (environ.get(name) or '').strip()
        if not value:
            raise MissingToken(
                f'{name} is not set; settings_watch.py needs one token for organization {org}')
        tokens[org] = value
    return tokens


def list_repos(api_fn, org, token):
    """Every repository the organization listing returns, following pages until a short page."""
    out, page = [], 1
    while True:
        batch = api_fn('GET', f'orgs/{org}/repos?per_page=100&type=public&page={page}',
                       token=token)
        if not isinstance(batch, list):
            raise ApiError(f'GET orgs/{org}/repos: unexpected answer')
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def _uses_value(rest):
    rest = rest.strip()
    if rest[:1] in ('"', "'"):
        quote = rest[0]
        end = rest.find(quote, 1)
        return rest[1:end] if end != -1 else None
    return re.split(r'[\s#]', rest, maxsplit=1)[0] if rest else None


def job_blocks(text):
    """[(job id, [lines])] for top-level jobs in a workflow, read by indentation."""
    blocks, in_jobs, current = [], False, None
    for line in text.splitlines():
        if not in_jobs:
            if re.match(r'^jobs:\s*(?:#.*)?$', line):
                in_jobs = True
            continue
        if line and not line[0].isspace() and not line.lstrip().startswith('#'):
            break
        if line.lstrip().startswith('#'):
            continue
        match = re.match(r'^  ([A-Za-z0-9_-]+):\s*(?:#.*)?$', line)
        if match:
            if current is not None:
                blocks.append(current)
            current = (match.group(1), [])
        elif current is not None:
            current[1].append(line)
    if current is not None:
        blocks.append(current)
    return blocks


def job_calls_weekly(lines, template_repo):
    """True when this job block calls the template weekly workflow with neither switch off."""
    prefix = f'{template_repo}/.github/workflows/weekly.yml@'
    called, disabled = False, False
    for line in lines:
        if line.lstrip().startswith('#'):
            continue
        match = re.match(r'^\s*(?:-\s+)?uses:\s*(.*)$', line)
        if match:
            value = _uses_value(match.group(1))
            if value is not None and value.startswith(prefix):
                called = True
        if re.match(r'^\s*(settings-drift|caller-checks)\s*:\s*'
                    r'(?:false|"false"|\'false\')\s*(?:#.*)?$', line, re.IGNORECASE):
            disabled = True
    return called and not disabled


def has_weekly_check(api_fn, repo, token, template_repo):
    """True when an active workflow has a job calling the template weekly check turned on."""
    workflows, page = [], 1
    while True:
        answer = api_fn('GET', f'repos/{repo}/actions/workflows?per_page=100&page={page}',
                        token=token) or {}
        batch = answer.get('workflows') or []
        workflows += batch
        if len(batch) < 100:
            break
        page += 1
    for item in workflows:
        path = item.get('path') or ''
        if not path.startswith('.github/workflows/'):
            continue
        if not (path.endswith('.yml') or path.endswith('.yaml')):
            continue
        if item.get('state') != 'active':
            continue
        try:
            text = api_fn('GET', f'repos/{repo}/contents/{path}', raw=True, token=token)
        except ApiError as e:
            if is_404(e):
                continue
            raise
        for _job, block in job_blocks(text):
            if job_calls_weekly(block, template_repo):
                return True
    return False


def root_members(api_fn, repo, token):
    """(member names, has_glob) for the root Cargo.toml; a 404 is no workspace."""
    try:
        text = api_fn('GET', f'repos/{repo}/contents/Cargo.toml', raw=True, token=token)
    except ApiError as e:
        if is_404(e):
            return [], False
        raise
    names = list(settings_members.workspace_members(text))
    try:
        doc = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, TypeError):
        doc = {}
    package = doc.get('package')
    workspace = doc.get('workspace')
    if isinstance(package, dict) and isinstance(workspace, dict):
        name = package.get('name')
        if isinstance(name, str) and name not in names:
            names.append(name)
    has_glob = any(any(mark in name for mark in '*?[') for name in names)
    return names, has_glob


def run_check_settings(repo, members, token, settings_path):
    cmd = [sys.executable, str(SCRIPT), repo]
    for member in members:
        cmd += ['--member', member]
    cmd += ['--settings', str(settings_path)]
    env = dict(os.environ, GH_TOKEN=token)
    done = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return done.returncode, done.stdout, done.stderr


def last_line(out, err):
    text = err if (err or '').strip() else (out or '')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ''


def judge(api_fn, check, repo, token, settings_path):
    """(differences, unread reason) for one judged repository."""
    try:
        names, has_glob = root_members(api_fn, repo, token)
    except ApiError as e:
        return [], f'{repo}: could not read the root Cargo.toml: {e}'
    if has_glob:
        globs = [name for name in names if any(mark in name for mark in '*?[')]
        return [], (f'{repo}: workspace member {", ".join(globs)} is a glob; '
                    'settings_watch cannot name its members')
    members = names if len(names) >= 2 else []
    rc, out, err = check(repo, members, token, settings_path)
    if rc == 0:
        return [], None
    tail = last_line(out, err)
    if rc == 1:
        try:
            differences = settings_list.parse_differences(out)
        except ValueError:
            return [], f'{repo}: check-settings exited 1: malformed output: {tail}'
        return differences, None
    return [], f'{repo}: check-settings exited {rc}: {tail}'


def collect(api_fn, orgs, tokens, template_repo, settings_path, check):
    """(differences by repository, unread by repository or organization)."""
    differences, unread, repos = {}, {}, []
    for org in orgs:
        token = tokens[org]
        try:
            listed = list_repos(api_fn, org, token)
        except ApiError as e:
            unread[org] = f'could not list repositories: {e}'
            continue
        for repo in listed:
            if repo.get('archived') or repo.get('private'):
                continue
            full = repo.get('full_name') or f'{org}/{repo.get("name", "")}'
            repos.append((full, token))
    for full, token in sorted(repos, key=lambda item: item[0]):
        try:
            api_fn('GET', f'repos/{full}/contents/{repository_settings.SETTINGS_PATH}',
                   raw=True, token=token)
        except ApiError as e:
            if is_404(e):
                differences[full] = [
                    f'{repository_settings.SETTINGS_PATH} is missing; the repository is unclassified']
            else:
                unread[full] = (f'could not read {repository_settings.SETTINGS_PATH}: {e}')
            continue
        try:
            weekly = has_weekly_check(api_fn, full, token, template_repo)
        except ApiError as e:
            unread[full] = f'could not read the workflows: {e}'
            continue
        if weekly:
            continue
        diffs, reason = judge(api_fn, check, full, token, settings_path)
        if reason is not None:
            unread[full] = reason
        elif diffs:
            if full.lower() == template_repo.lower():
                diffs = [d for d in diffs if not d.startswith(TEMPLATE_DIFF_PREFIXES)]
            if diffs:
                differences[full] = diffs
    return differences, unread


def render(differences, unread):
    lines = [
        MARKER, '',
        'The settings check found differences between these repositories and the template, or could '
        'not read some of them. The issue closes when no difference and no unread remains.', '']
    for repo in sorted(differences):
        diffs = differences[repo]
        if not diffs:
            continue
        lines.append(f'- {repo}:')
        for difference in diffs:
            lines.append(f'  - {difference}')
    if differences:
        lines.append('')
    if unread:
        lines += ['### Unread', '']
        for name in sorted(unread):
            lines.append(f'- {name}: {unread[name]}')
        lines.append('')
    return '\n'.join(lines) + '\n'


def triage_text(body):
    """Triage text above the marker, or None when no line of the body is the marker.

    Text between the marker line and the rendered paragraph is moved above the marker. Lines are
    compared after CRLF is read as LF.
    """
    lines = (body or '').replace('\r\n', '\n').split('\n')
    if MARKER not in lines:
        return None
    at = lines.index(MARKER)
    rest = lines[at + 1:]
    end = next((n for n, line in enumerate(rest) if line.startswith(PARAGRAPH_START)), 0)
    between = '\n'.join(rest[:end]).strip('\n')
    return ''.join(line + '\n' for line in lines[:at]) + (between + '\n\n' if between else '')


def rows_and_unread(body):
    """(difference bullet lines, unread bullet lines, repository names listed)."""
    lines = (body or '').replace('\r\n', '\n').split('\n')
    start = lines.index(MARKER) + 1 if MARKER in lines else 0
    start = next((i for i in range(start, len(lines)) if lines[i].startswith(PARAGRAPH_START)),
                 start)
    section = lines[start:]
    unread_at = next((i for i, line in enumerate(section) if line.strip() == '### Unread'), None)
    diff_part = section if unread_at is None else section[:unread_at]
    unread_part = [] if unread_at is None else section[unread_at + 1:]
    diff_lines = [line for line in diff_part
                  if line.startswith('- ') or line.startswith('  - ')]
    unread_lines = [line for line in unread_part if line.startswith('- ')]
    repos = set()
    for line in diff_part:
        match = re.match(r'^- ([^:]+):$', line)
        if match:
            repos.add(match.group(1))
    for line in unread_lines:
        match = re.match(r'^- ([^:]+):', line)
        if match and '/' in match.group(1):
            repos.add(match.group(1))
    return diff_lines, unread_lines, repos


def ensure_label(api_fn, repository):
    try:
        api_fn('GET', f'repos/{repository}/labels/{LABEL}')
    except ApiError as e:
        if not is_404(e):
            raise
        api_fn('POST', f'repos/{repository}/labels',
               {'name': LABEL, 'color': LABEL_COLOR, 'description': LABEL_DESCRIPTION})


def find_issue(api_fn, repository):
    issues, page = [], 1
    while True:
        got = api_fn('GET', f'repos/{repository}/issues?labels={LABEL}&state=open'
                     f'&per_page=100&page={page}') or []
        issues += [item for item in got if 'pull_request' not in item]
        if len(got) < 100:
            break
        page += 1
    mine = [item for item in issues if triage_text(item.get('body')) is not None]
    return min(mine, key=lambda item: item['number']) if mine else None


def act(api_fn, repository, differences, unread):
    issue = find_issue(api_fn, repository)
    path = f'repos/{repository}/issues'
    if differences or unread:
        rendered = render(differences, unread)
        if issue is None:
            ensure_label(api_fn, repository)
            made = api_fn('POST', path,
                          {'title': TITLE, 'body': rendered, 'labels': [LABEL]})
            return f'opened issue #{made["number"]}'
        n = issue['number']
        current = (issue.get('body') or '').replace('\r\n', '\n')
        body = (triage_text(current) or '') + rendered
        if current == body:
            return f'issue #{n} already says this'
        api_fn('PATCH', f'{path}/{n}', {'body': body})
        before_rows, before_unread, before_repos = rows_and_unread(current)
        after_rows, after_unread, after_repos = rows_and_unread(body)
        if (before_rows, before_unread) != (after_rows, after_unread):
            new = sorted(after_repos - before_repos)
            gone = sorted(before_repos - after_repos)
            said = []
            if new:
                said += ['New:', ''] + [f'- {name}' for name in new]
            if gone:
                if said:
                    said.append('')
                said += ['No longer listed:', ''] + [f'- {name}' for name in gone]
            if not said:
                said = ['The settings check changed its rows.']
            api_fn('POST', f'{path}/{n}/comments', {'body': '\n'.join(said)})
        return f'updated issue #{n}'
    if issue is None:
        return 'no difference and nothing unread, and no issue is open'
    n = issue['number']
    api_fn('POST', f'{path}/{n}/comments',
           {'body': 'The settings check found no difference and nothing is unread. Closing.'})
    api_fn('PATCH', f'{path}/{n}', {'state': 'closed', 'state_reason': 'completed'})
    return f'closed issue #{n}'


def main(argv, api_fn=api, check=run_check_settings, environ=None):
    args = list(argv[1:])
    if args == ['--selftest']:
        return selftest()
    repository, orgs, dry_run = None, [], False
    settings_path = SETTINGS
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--repository':
            if index + 1 >= len(args):
                print('settings_watch.py: --repository wants OWNER/NAME', file=sys.stderr)
                return 2
            repository = args[index + 1]
            index += 2
        elif arg == '--org':
            if index + 1 >= len(args):
                print('settings_watch.py: --org wants an owner', file=sys.stderr)
                return 2
            orgs.append(args[index + 1])
            index += 2
        elif arg == '--settings':
            if index + 1 >= len(args):
                print('settings_watch.py: --settings wants a path', file=sys.stderr)
                return 2
            settings_path = Path(args[index + 1])
            index += 2
        elif arg == '--dry-run':
            dry_run = True
            index += 1
        else:
            print(f'settings_watch.py: unknown option {arg}', file=sys.stderr)
            return 2
    if repository is None or not organization.REPOSITORY.fullmatch(repository):
        print('settings_watch.py: --repository OWNER/NAME is required', file=sys.stderr)
        return 2
    if not orgs:
        print('settings_watch.py: --org OWNER is required', file=sys.stderr)
        return 2
    orgs = list(dict.fromkeys(orgs))
    try:
        raw = json.loads(Path(settings_path).read_text(encoding='utf-8'))
        template = organization.template_from(raw, source=str(settings_path))
    except (OSError, ValueError, organization.OrganizationError) as e:
        print(f'settings_watch.py: {e}', file=sys.stderr)
        return 2
    env = os.environ if environ is None else environ
    try:
        tokens = resolve_tokens(orgs, env)
    except MissingToken as e:
        print(f'settings_watch.py: {e}', file=sys.stderr)
        return 2
    differences, unread = collect(api_fn, orgs, tokens, template['repository'],
                                  settings_path, check)
    for repo in sorted(differences):
        for difference in differences[repo]:
            print(f'- {repo}: {difference}')
    for name in sorted(unread):
        print(f'::error::settings watch: {name}: {unread[name]}')
    if dry_run:
        print(f'==> {len(differences)} repository(ies) with differences, '
              f'{len(unread)} unread; dry run, nothing written')
        return 1 if unread else 0
    try:
        print(f'==> settings watch: {act(api_fn, repository, differences, unread)}')
    except ApiError as e:
        print(f'::error::settings watch: issue not filed: {e}')
        return 1
    return 1 if unread else 0


def selftest():
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def header(repo, differences):
        lines = [f'check-settings: {len(differences)} difference(s) between the template and '
                 f'{repo}:']
        lines += [f'  - {difference}' for difference in differences]
        return '\n'.join(lines) + '\n'

    weekly_call = 't/template/.github/workflows/weekly.yml@' + 'a' * 40

    def weekly_text(*jobs):
        lines = ['jobs:']
        for name, extra in jobs:
            lines += [f'  {name}:', f'    uses: {weekly_call}']
            lines += extra
        return '\n'.join(lines) + '\n'

    class Fake:
        def __init__(self, repos=None, settings=None, settings_errors=None,
                     workflows=None, workflow_files=None, workflow_list_errors=None,
                     workflow_file_errors=None, manifests=None, manifest_errors=None,
                     org_errors=None, issues=None, labels=None):
            self.repos = repos or {}
            self.settings = settings or {}
            self.settings_errors = settings_errors or {}
            self.workflows = workflows or {}
            self.workflow_files = workflow_files or {}
            self.workflow_list_errors = workflow_list_errors or {}
            self.workflow_file_errors = workflow_file_errors or {}
            self.manifests = manifests or {}
            self.manifest_errors = manifest_errors or {}
            self.org_errors = org_errors or {}
            self.issues = issues or {}
            self.labels = set(labels or ())
            self.label_posts = []
            self.calls = []
            self.writes = 0

        def __call__(self, method, path, body=None, raw=False, token=None):
            self.calls.append((method, path, body, raw, token))
            if method != 'GET':
                self.writes += 1
            base, _, query = path.partition('?')
            q = dict(item.split('=', 1) for item in query.split('&') if item)
            parts = base.split('/')
            if parts[0] == 'orgs':
                org = parts[1]
                if org in self.org_errors:
                    raise ApiError(f'GET {path}: {self.org_errors[org]}')
                full = self.repos.get(org, [])
                page = int(q.get('page', '1'))
                at = (page - 1) * 100
                return full[at:at + 100]
            if parts[0] == 'repos':
                repo = f'{parts[1]}/{parts[2]}'
                rest = parts[3:]
                if rest[:1] == ['contents']:
                    file_path = '/'.join(rest[1:])
                    if file_path == repository_settings.SETTINGS_PATH:
                        if repo in self.settings_errors:
                            raise ApiError(f'GET {path}: {self.settings_errors[repo]}')
                        if repo not in self.settings:
                            raise ApiError(f'GET {path}: HTTP 404')
                        return self.settings[repo]
                    if file_path == 'Cargo.toml':
                        if repo in self.manifest_errors:
                            raise ApiError(f'GET {path}: {self.manifest_errors[repo]}')
                        if repo not in self.manifests:
                            raise ApiError(f'GET {path}: HTTP 404')
                        return self.manifests[repo]
                    if file_path.startswith('.github/workflows/'):
                        if repo in self.workflow_file_errors:
                            raise ApiError(f'GET {path}: {self.workflow_file_errors[repo]}')
                        key = (repo, file_path)
                        if key not in self.workflow_files:
                            raise ApiError(f'GET {path}: HTTP 404')
                        return self.workflow_files[key]
                    raise ApiError(f'GET {path}: HTTP 404')
                if rest[:2] == ['actions', 'workflows']:
                    if repo in self.workflow_list_errors:
                        raise ApiError(f'GET {path}: {self.workflow_list_errors[repo]}')
                    return {'workflows': self.workflows.get(repo, [])}
                if rest[:1] == ['labels']:
                    if method == 'GET':
                        if rest[1] not in self.labels:
                            raise ApiError(f'GET {path}: HTTP 404')
                        return {'name': rest[1]}
                    if method == 'POST':
                        self.labels.add(body['name'])
                        self.label_posts.append(body)
                        return body
                if rest[:1] == ['issues']:
                    if len(rest) == 1:
                        if method == 'GET':
                            return [dict(item) for item in self.issues.values()
                                    if item['state'] == 'open' and LABEL in item.get('labels', [])]
                        if method == 'POST':
                            n = max(self.issues, default=0) + 1
                            self.issues[n] = {
                                'number': n, 'state': 'open',
                                'labels': list(body.get('labels') or []),
                                'body': body.get('body', ''), 'comments': []}
                            return {'number': n}
                    n = int(rest[1])
                    if len(rest) == 3 and rest[2] == 'comments' and method == 'POST':
                        self.issues[n]['comments'].append(body['body'])
                        return {}
                    if len(rest) == 2 and method == 'PATCH':
                        self.issues[n].update(body)
                        return {}
            raise AssertionError(f'unexpected call {method} {path}')

    def make_check(results):
        records = []

        def check(repo, members, token, settings_path):
            records.append((repo, list(members), token, str(settings_path)))
            return results.get(repo, (0, '', ''))
        return check, records

    with tempfile.TemporaryDirectory() as scratch:
        settings_path = Path(scratch) / 'repository-settings.json'
        settings_path.write_text(json.dumps({
            'template': {'organization': 'o', 'repository': 't/template',
                         'repositories_elsewhere': []}}), encoding='utf-8')

        def run_watch(fake, check, orgs, env, repository='w/watch', extra=()):
            out, err = io.StringIO(), io.StringIO()
            argv = ['settings_watch.py', '--repository', repository]
            for org in orgs:
                argv += ['--org', org]
            argv += ['--settings', str(settings_path), *extra]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(argv, api_fn=fake, check=check, environ=env)
            return rc, out.getvalue(), err.getvalue()

        def org_repo(org, name, **extra):
            item = {'full_name': f'{org}/{name}', 'name': name, 'default_branch': 'main'}
            item.update(extra)
            return item

        # One organization with every judging and skipping shape.
        names = ['a', 'b', 'c', 'd', 'e', 'ws', 'missing', 'unreadfile', 'exit2', 'malformed',
                 'scan', 'secret', 'old', 'commented', 'ghost']
        repos = [org_repo('o', name) for name in names]
        for item in repos:
            if item['name'] == 'secret':
                item['private'] = True
            if item['name'] == 'old':
                item['archived'] = True
        settings = {f'o/{name}': 'profile = "published-crate"\n'
                    for name in names if name not in ('missing', 'unreadfile')}
        workflows = {
            'o/b': [{'path': '.github/workflows/weekly.yml', 'state': 'active'}],
            'o/c': [{'path': '.github/workflows/weekly.yml', 'state': 'active'}],
            'o/d': [{'path': '.github/workflows/weekly.yml', 'state': 'active'}],
            'o/e': [{'path': '.github/workflows/weekly.yml', 'state': 'disabled_inactivity'}],
            'o/commented': [{'path': '.github/workflows/weekly.yml', 'state': 'active'}],
            'o/ghost': [{'path': '.github/workflows/ghost.yml', 'state': 'active'}],
        }
        workflow_files = {
            ('o/b', '.github/workflows/weekly.yml'): weekly_text(('weekly', [])),
            ('o/c', '.github/workflows/weekly.yml'): weekly_text(
                ('on', []), ('off', ['    with:', '      settings-drift: false'])),
            ('o/d', '.github/workflows/weekly.yml'): weekly_text(
                ('a', ['    with:', '      settings-drift: false']),
                ('b', ['    with:', '      caller-checks: false'])),
            ('o/e', '.github/workflows/weekly.yml'): weekly_text(('weekly', [])),
            ('o/commented', '.github/workflows/weekly.yml'): (
                'jobs:\n  weekly:\n    # uses: ' + weekly_call + '\n    runs-on: ubuntu-latest\n'),
        }
        manifests = {'o/ws': '[workspace]\nmembers = ["crate_a", "crate_b"]\n'}
        old = "metadata.description: file says 'a', repository has 'b'"
        results = {
            'o/a': (1, header('o/a', [old]), ''),
            'o/b': (1, header('o/b', ['should not be judged']), ''),
            'o/c': (1, header('o/c', ['should not be judged']), ''),
            'o/d': (1, header('o/d', ["metadata.description: file says 'd', repository has 'x'"]), ''),
            'o/e': (1, header('o/e', ["metadata.description: file says 'e', repository has 'x'"]), ''),
            'o/commented': (1, header(
                'o/commented', ["metadata.description: file says 'c', repository has 'x'"]), ''),
            'o/ghost': (1, header(
                'o/ghost', ["metadata.description: file says 'g', repository has 'x'"]), ''),
            'o/ws': (0, '', ''),
            'o/exit2': (2, '', 'check-settings: boom\n'),
            'o/malformed': (1, 'not a header\n', ''),
            'o/scan': (1, header(
                'o/scan', ['security/code_scanning: file says True, repository has False']), ''),
            'o/missing': (1, header('o/missing', ['should not be judged']), ''),
            'o/unreadfile': (1, header('o/unreadfile', ['should not be judged']), ''),
            'o/secret': (1, header('o/secret', ['should not be named']), ''),
            'o/old': (1, header('o/old', ['should not be named']), ''),
        }
        check, records = make_check(results)
        fake = Fake(
            repos={'o': repos}, settings=settings,
            settings_errors={'o/unreadfile': 'HTTP 500'}, workflows=workflows,
            workflow_files=workflow_files, manifests=manifests)
        rc, out, err = run_watch(fake, check, ['o'], {'SETTINGS_WATCH_TOKEN_O': 'TOK_O'})
        expect('an unread repository exits 1', rc, 1)
        expect('the issue is written even while unread', len(fake.issues), 1)
        body = fake.issues[1]['body']
        judged = {record[0] for record in records}
        expect('a repository with no weekly check is judged', 'o/a' in judged, True)
        expect('a repository with its own weekly check is skipped', 'o/b' not in judged, True)
        expect('a workspace caller with one call on is skipped', 'o/c' not in judged, True)
        expect('a caller whose every call is off is judged', 'o/d' in judged, True)
        expect('a disabled weekly workflow is judged', 'o/e' in judged, True)
        expect('a commented uses line is not a call', 'o/commented' in judged, True)
        expect('a listed workflow file that 404s is not a call and the repository is judged',
               'o/ghost' in judged, True)
        expect('a listed workflow file that 404s does not make the repository unread',
               'o/ghost' not in body.split('### Unread', 1)[1] and
               "metadata.description: file says 'g', repository has 'x'" in body, True)
        expect('a judged workspace gets --member for each member',
               [r[1] for r in records if r[0] == 'o/ws'], [['crate_a', 'crate_b']])
        expect('a repository with no settings file is reported',
               'o/missing' in body and 'is missing' in body and 'unclassified' in body, True)
        expect('a settings file read failure is unread',
               '### Unread' in body and '- o/unreadfile:' in body, True)
        expect('check-settings exit 2 is unread naming the code and line',
               'o/exit2' in body and 'exited 2' in body and 'check-settings: boom' in body, True)
        expect('malformed output is unread naming the code and line',
               'o/malformed' in body and 'exited 1' in body and 'not a header' in body, True)
        expect('a code scanning difference is listed exactly',
               '  - security/code_scanning: file says True, repository has False' in body, True)
        expect('the issue adds no exposure text', 'expos' in body.lower(), False)
        expect('a difference of a judged repository appears', old in body, True)
        expect('private and archived repositories are not named',
               'o/secret' not in body and 'o/old' not in body and
               'o/secret' not in out and 'o/old' not in out, True)
        expect('private and archived repositories are never read',
               not any('o/secret' in record[0] or 'o/old' in record[0] for record in records), True)
        expect('the issue says when it closes',
               'The issue closes when no difference and no unread remains.' in body, True)

        # The template repository keeps its three documented differences out and lists a fourth.
        template_check, template_records = make_check({
            't/template': (1, header('t/template', [
                'actions: file says True/selected, repository has True/all',
                'actions approval_policy: file says all_external_contributors, repository has first_time_contributors',
                'actions allowlist unreadable: HTTP 500',
                "metadata.description: file says 'x', repository has 'y'"]), '')})
        template_fake = Fake(
            repos={'t': [org_repo('t', 'template')]},
            settings={'t/template': 'profile = "not-rust"\n'})
        rc, out, err = run_watch(template_fake, template_check, ['t'],
                                 {'SETTINGS_WATCH_TOKEN_T': 'TOK_T'})
        expect('the template repository is judged', template_records[0][0], 't/template')
        template_body = template_fake.issues[1]['body']
        expect('the fourth template difference is listed',
               "metadata.description: file says 'x', repository has 'y'" in template_body, True)
        expect('the three documented template differences are left out',
               'actions: file says' not in template_body and
               'actions approval_policy:' not in template_body and
               'actions allowlist' not in template_body, True)

        # An organization listing failure is unread and exits 1.
        failed = Fake(org_errors={'bad': 'HTTP 502'})
        rc, out, err = run_watch(failed, make_check({})[0], ['bad'],
                                 {'SETTINGS_WATCH_TOKEN_BAD': 'TOK_BAD'})
        expect('an organization listing failure exits 1', rc, 1)
        expect('an organization listing failure is unread',
               '### Unread' in failed.issues[1]['body'] and '- bad:' in failed.issues[1]['body'],
               True)

        # Each organization's listing, reads and check use that organization's token.
        two_check, two_records = make_check({})
        two = Fake(
            repos={'o': [org_repo('o', 'a')], 'q': [org_repo('q', 'b')]},
            settings={'o/a': 'profile = "published-crate"\n',
                      'q/b': 'profile = "published-crate"\n'})
        rc, out, err = run_watch(two, two_check, ['o', 'q'],
                                 {'SETTINGS_WATCH_TOKEN_O': 'TOK_O',
                                  'SETTINGS_WATCH_TOKEN_Q': 'TOK_Q'}, extra=('--dry-run',))
        expect('two clean organizations exit 0', rc, 0)
        expect('each organization uses its own token',
               {record[0]: record[2] for record in two_records},
               {'o/a': 'TOK_O', 'q/b': 'TOK_Q'})
        listing_tokens = {path.split('/')[1]: token for method, path, _body, _raw, token in two.calls
                          if path.startswith('orgs/') and '/repos' in path}
        expect('each organization listing uses its own token',
               listing_tokens, {'o': 'TOK_O', 'q': 'TOK_Q'})
        read_tokens = {(path.split('/')[1], path.split('/')[2]): token
                       for method, path, _body, _raw, token in two.calls
                       if path.startswith('repos/') and '/contents/' in path}
        expect('each repository read uses its organization token',
               read_tokens, {('o', 'a'): 'TOK_O', ('q', 'b'): 'TOK_Q'})

        # A missing or empty token variable is an error naming it, never a skip.
        for env in ({'SETTINGS_WATCH_TOKEN_O': 'TOK_O'},
                    {'SETTINGS_WATCH_TOKEN_O': 'TOK_O', 'SETTINGS_WATCH_TOKEN_Q': ''}):
            missing_fake = Fake()
            rc, out, err = run_watch(missing_fake, make_check({})[0], ['o', 'q'], env,
                                     extra=('--dry-run',))
            expect('a missing token exits 2', rc, 2)
            expect('a missing token names its variable', 'SETTINGS_WATCH_TOKEN_Q' in err, True)
            expect('a missing token makes no call', missing_fake.calls, [])

        # Issue lifecycle: dry run writes nothing, open, unchanged rerun, triage text kept,
        # changed rerun with one comment, and close when clean.
        life_results = {
            'o/a': (1, header('o/a', [old]), ''),
            'o/b': (0, '', ''),
        }
        life_check, _ = make_check(life_results)
        life = Fake(
            repos={'o': [org_repo('o', 'a'), org_repo('o', 'b')]},
            settings={'o/a': 'profile = "published-crate"\n',
                      'o/b': 'profile = "published-crate"\n'})
        env = {'SETTINGS_WATCH_TOKEN_O': 'TOK_O'}
        rc, out, err = run_watch(life, life_check, ['o'], env, extra=('--dry-run',))
        expect('dry run writes nothing', (rc, life.writes, len(life.issues)), (0, 0, 0))
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('the issue opens', (rc, len(life.issues), 'opened issue #1' in out), (0, 1, True))
        issue = life.issues[1]
        expect('the marker is on the first line', issue['body'].splitlines()[0], MARKER)
        expect('the label is created with its color and description',
               life.label_posts, [{'name': LABEL, 'color': LABEL_COLOR,
                                   'description': LABEL_DESCRIPTION}])
        expect('issue writes use the ambient token',
               all(token is None for method, path, _body, _raw, token in life.calls
                   if method != 'GET'), True)
        writes = life.writes
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('an unchanged rerun is left alone',
               (rc, life.writes, issue['comments'], 'already says this' in out),
               (0, writes, [], True))
        triage = ('**Driver:** triage moves the marker below the fields\n'
                  '**Priority:** medium\n\n')
        rendered = render({'o/a': [old]}, {})
        issue['body'] = MARKER + '\n\n' + triage + rendered[len(MARKER) + 2:]
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('triage text between marker and paragraph moves above the marker',
               (rc, issue['body'].startswith(triage), MARKER in issue['body'],
                len(issue['comments'])),
               (0, True, True, 0))
        kept = issue['body']
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('an unchanged triaged issue is left alone',
               (rc, issue['body'] == kept, issue['comments']), (0, True, []))
        life_results['o/a'] = (0, '', '')
        life_results['o/b'] = (1, header(
            'o/b', ["metadata.description: file says 'new', repository has 'z'"]), '')
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('a changed rerun adds one comment', (rc, len(issue['comments'])), (0, 1))
        comment = issue['comments'][0]
        expect('the comment names newly listed and no longer listed repositories',
               'New:\n\n- o/b' in comment and 'No longer listed:\n\n- o/a' in comment, True)
        expect('the triage text stays above the marker after a rewrite',
               issue['body'].startswith(triage) and MARKER in issue['body'], True)
        expect('the new difference replaces the old', 'o/a' not in issue['body'], True)
        life_results['o/b'] = (0, '', '')
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('a clean run closes the issue with a comment',
               (rc, issue['state'], len(issue['comments'])), (0, 'closed', 2))
        expect('the close comment is the last one',
               'Closing.' in issue['comments'][-1], True)
        writes = life.writes
        rc, out, err = run_watch(life, life_check, ['o'], env)
        expect('a clean run with no open issue writes nothing',
               (rc, life.writes, len(life.issues)), (0, writes, 1))

    print('settings_watch selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
