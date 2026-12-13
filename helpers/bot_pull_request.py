#!/usr/bin/env python3
"""Read one bot pull request and say whether it is ours to arm (name provisional).

    python3 helpers/bot_pull_request.py classify --repository OWNER/REPO --pull-request N [--bot-paths TEXT] [--github-output PATH]
    python3 helpers/bot_pull_request.py decide --verdict WORD --head SHA --pull-request-json PATH [--event-head SHA] [--sender LOGIN] [--github-output PATH]
    python3 helpers/bot_pull_request.py --selftest

`classify` needs GH_TOKEN in the environment (any token that reads the repository). `--bot-paths` is
newline-separated path patterns that this repository's own apps may change; blank lines and lines
starting with `#` are ignored. Standard output: the first line is `verdict: arm`, `verdict: review`
or `verdict: leave`; the second is `head: <sha>`, the commit judged; each later line is
`- <subject>: <finding>`, one per path, commit or dependency judged. With `--github-output PATH`,
`verdict=<word>` and `head_sha=<sha>` are also appended to PATH, so that a caller arms only the
commit that was judged. The exit code is 0
whatever the verdict, 1 when the pull request, its commits or its file list cannot be read, 2 for
bad usage or a missing GH_TOKEN.

The rules, which judge provenance and never a name (a dependency that takes one of our names must
not be armed):

- A pull request whose author is neither Dependabot nor one of our apps is left alone.
- Our app's pull request is `arm` when our app wrote and committed every commit, every changed path
  matches a bot path, and each workflow reference a changed workflow file adds names a commit on the
  default branch of one of our organizations' repositories. Otherwise it is left alone.
- Dependabot's pull request is `arm` when Dependabot wrote every commit, GitHub committed and signed
  it, it changes only the files Dependabot changes, and every dependency it adds is ours; at least
  one must be judged. Otherwise it needs a dependency review.
- A crates.io version is ours when every owner is one of ours (crates-io-owners.txt) and trusted
  publishing recorded a run of one of our organizations' repositories, which was our release
  workflow's caller at a commit on that repository's default branch and called our release workflow.
- A git source or a workflow reference is ours when it names a commit on the default branch of a
  repository of one of our organizations.
- A changed Cargo.toml must be governed by a changed Cargo.lock: its own, or its workspace root's
  when the manifest is a member of that workspace.
- A workflow line that has `uses` in a form this helper cannot read (flow style, a quoted key) is
  never armed.
- A pull request whose head moves while it is read is not classified.
- A lock entry whose checksum changed for a version already locked is never ours.
- An unreadable dependency is never ours.

`decide` (name provisional) turns a verdict into what the arm workflow does, in this order:
- A head that is not the event's: nothing (the later push's run decides).
- An author that is not Dependabot or one of our apps: nothing.
- A push sent by anyone but the author: Dependabot's becomes a review, our app's is not ours.
- `arm` with the dependency-review label on: disarm when armed, otherwise nothing (the review arms
  it).
- `arm`: arm. `review`: review (disarm, label, comment). Otherwise: disarm when armed.

`decide` reads no token. `--verdict` is `arm`, `review` or `leave`; `--head` is the `head_sha` that
`classify` printed. `--pull-request-json` is a file holding the answer of `GET
/repos/<owner>/<repo>/pulls/<n>`, of which `decide` reads `user.login`, `labels[].name` and
`auto_merge` (armed when it is not null). `--event-head` and `--sender` are the event's
`pull_request.head.sha` and `sender.login`; the workflow leaves both out on a dry run of another
pull request. The workflow passes `--sender` on `synchronize`, where `sender.login` is whoever
pushed, and on `reopened` unless the author is Dependabot, since our apps never reopen a pull
request; it passes none on `opened`. Standard output is `action: <word>` (`arm`, `review`, `disarm`
or `none`), then `reason: <text>`; with `--github-output PATH`, `action=<word>` and `reason=<text>`
are also appended to PATH. The exit code is 0 whatever the action, 1 when the JSON file cannot be
read or lacks a field or the reason would hold a newline, 2 for bad usage.
"""

import collections
import contextlib
import fnmatch
import io
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crates_io_owners  # noqa: E402

DEPENDABOT = 'dependabot[bot]'  # the login Dependabot's pull requests and commits carry
OWN_APPS = ('nife-smelter[bot]', 'partsfoundry-smelter[bot]')  # the apps that author and commit ours
OWN_ORGANIZATIONS = ('nifeos', 'partsfoundry')  # owners of the repositories whose commits we trust
CRATES_IO_SOURCES = ('registry+https://github.com/rust-lang/crates.io-index',
                     'sparse+https://index.crates.io/')  # the Cargo.lock sources that mean crates.io
RELEASE_CALLER = '.github/workflows/release.yml'  # the workflow in a crate that calls ours
RELEASE_WORKFLOW = 'partsfoundry/crate-workflows/.github/workflows/release.yml@'  # ours, up to the ref
DEPENDABOT_PATHS = ('Cargo.toml', 'Cargo.lock', '*/Cargo.toml', '*/Cargo.lock', '*/*/Cargo.toml',
                    '*/*/Cargo.lock', '.github/workflows/*.yml',
                    '.github/workflows/*.yaml')  # the files Dependabot changes for Cargo and Actions
# the label that marks a pull request for a dependency review (name provisional)
REVIEW_LABEL = 'dependency-review'
GITHUB_API = 'https://api.github.com'  # the root every GitHub path is taken from
CRATES_IO_API = 'https://crates.io/api/v1'  # the root every crates.io path is taken from
AGENT = 'partsfoundry-crate-workflows bot-pull-request (https://github.com/partsfoundry/crate-workflows)'  # crates.io asks for a contact


class ReadError(Exception):
    """A pull request, a file or a registry answer could not be read."""


class NotFound(ReadError):
    """The server answered 404."""


class HttpReader:
    """All network access, so that the selftest replaces it."""

    def __init__(self, token):
        self.token = token

    def github(self, path, raw=False):
        headers = {
            'Authorization': f'Bearer {self.token}',
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': AGENT,
            'Accept': 'application/vnd.github.raw' if raw else 'application/vnd.github+json',
        }
        url = GITHUB_API + path
        body = self._get(url, headers)
        return body if raw else self._parse(url, body)

    def crates_io(self, path):
        time.sleep(1)  # crates.io's crawler policy asks for one request a second
        url = CRATES_IO_API + path
        return self._parse(url, self._get(url, {'User-Agent': AGENT}))

    @staticmethod
    def _parse(url, body):
        try:
            return json.loads(body)
        except ValueError as e:
            raise ReadError(f'{url}: not JSON: {e}') from None

    @staticmethod
    def _get(url, headers):
        request = urllib.request.Request(url, headers=headers)
        reason = ''
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(request, timeout=30) as r:
                    return r.read().decode('utf-8', errors='replace')
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise NotFound(f'{url}: 404') from None
                reason = f'HTTP {e.code}'
                if not (e.code == 429 or e.code >= 500):
                    raise ReadError(f'{url}: {reason}') from None
            except (urllib.error.URLError, OSError) as e:
                reason = str(e)
            if attempt == 1:
                time.sleep(10)
        raise ReadError(f'{url}: {reason}')


def github_pages(reader, path):
    """Every item of a paged list, reading pages of 100 until one is short."""
    items = []
    page = 1
    while True:
        got = reader.github(f'{path}?per_page=100&page={page}')
        items.extend(got)
        if len(got) < 100:
            return items
        page += 1


def read_file(reader, repository, path, sha):
    """A file's text at a commit; a file that is not there reads as the empty string."""
    try:
        return reader.github(f'/repos/{repository}/contents/{urllib.parse.quote(path)}?ref={sha}',
                             raw=True)
    except NotFound:
        return ''


def read_pull_request(reader, repository, number):
    try:
        return read_pull_request_answers(reader, repository, number)
    except (KeyError, TypeError, AttributeError) as e:
        raise ReadError(f'{number}: unexpected answer shape: {e!r}') from None


def read_pull_request_answers(reader, repository, number):
    base = f'/repos/{repository}'
    pull = reader.github(f'{base}/pulls/{number}')
    head_sha = pull['head']['sha']
    base_sha = pull['base']['sha']
    merge_base_sha = reader.github(f'{base}/compare/{base_sha}...{head_sha}')['merge_base_commit']['sha']
    commits = []
    for c in github_pages(reader, f'{base}/pulls/{number}/commits'):
        commits.append(((c.get('author') or {}).get('login'),
                        (c.get('committer') or {}).get('login'),
                        bool(c['commit']['verification']['verified'])))
    if len(commits) != pull['commits']:
        raise ReadError(f'{number}: the API lists {len(commits)} of {pull["commits"]} commits')
    entries = github_pages(reader, f'{base}/pulls/{number}/files')
    if len(entries) != pull['changed_files']:
        raise ReadError(f'{number}: the API lists {len(entries)} of {pull["changed_files"]} files')
    files = []
    for e in entries:
        files.append(e['filename'])
        if e.get('previous_filename'):
            files.append(e['previous_filename'])
    moved_to = reader.github(f'{base}/pulls/{number}')['head']['sha']
    if moved_to != head_sha:
        raise ReadError(f'{number}: the head moved from {head_sha} to {moved_to} while it was read')
    return {'author': pull['user']['login'], 'head_sha': head_sha, 'base_sha': base_sha,
            'merge_base_sha': merge_base_sha, 'commits': commits, 'files': files}


def path_matches(path, pattern):
    """Segment by segment, so that `*` never crosses a `/`."""
    path_parts = path.split('/')
    pattern_parts = pattern.split('/')
    return len(path_parts) == len(pattern_parts) and all(
        fnmatch.fnmatchcase(a, b) for a, b in zip(path_parts, pattern_parts))


def matches_any(path, patterns):
    return any(path_matches(path, p) for p in patterns)


def lock_packages(text):
    """The `[[package]]` entries of a Cargo.lock as (name, version, source, checksum) tuples."""
    try:
        data = tomllib.loads(text) if text else {}
    except tomllib.TOMLDecodeError as e:
        raise ReadError(f'not a Cargo.lock: {e}') from None
    return {(p['name'], p['version'], p.get('source'), p.get('checksum'))
            for p in data.get('package', [])}


def lock_changes(old_text, new_text):
    """The entries in the new lock and not in the old, sorted."""
    changed = lock_packages(new_text) - lock_packages(old_text)
    return sorted(changed, key=lambda e: tuple('' if x is None else x for x in e))


USES = re.compile(r'''^\s*(?:-\s+)?uses:\s*['"]?([^\s'"#]+)''')


def workflow_references(text):
    """Each `uses:` reference in a workflow file, counted."""
    found = collections.Counter()
    for line in text.splitlines():
        m = USES.match(line)
        if m:
            found[m.group(1)] += 1
    return found


def reference_changes(old_text, new_text):
    """The references whose count grew, sorted."""
    old = workflow_references(old_text)
    new = workflow_references(new_text)
    return sorted(r for r in new if new[r] > old[r])


USES_ANYWHERE = re.compile(r'''(?:^|[\s{,'"])uses['"]?\s*:''')


def unread_uses_lines(text):
    """Each stripped line that has `uses` in a form `USES` cannot read, counted. YAML's flow style
    (`- {uses: x@y}`) and a quoted key (`"uses": x@y`) are valid and land here."""
    found = collections.Counter()
    for line in text.splitlines():
        stripped = line.strip()
        if USES_ANYWHERE.search(line) and not USES.match(line) and not stripped.startswith('#'):
            found[stripped] += 1
    return found


def governing_lock(reader, repository, head_sha, manifest, changed):
    """Whether a changed Cargo.lock governs this changed Cargo.toml: its own, or the lock of the
    workspace it is a member of (cargo's rule, without default-members and path dependencies,
    which answer no). A ReadError or TOMLDecodeError propagates."""
    directory = manifest.rsplit('/', 1)[0] if '/' in manifest else ''

    def lock_of(d):
        return f'{d}/Cargo.lock' if d else 'Cargo.lock'

    def manifest_of(d):
        return read_file(reader, repository, f'{d}/Cargo.toml' if d else 'Cargo.toml', head_sha)

    if lock_of(directory) in changed:
        return True
    text = read_file(reader, repository, manifest, head_sha)
    if 'workspace' in (tomllib.loads(text) if text else {}):
        return False
    parts = directory.split('/') if directory else []
    for i in range(len(parts) - 1, -1, -1):
        ancestor = '/'.join(parts[:i])
        text = manifest_of(ancestor)
        workspace = (tomllib.loads(text) if text else {}).get('workspace')
        if workspace is None:
            continue
        relative = directory[len(ancestor) + 1:] if ancestor else directory
        return (lock_of(ancestor) in changed
                and any(path_matches(relative, m) for m in workspace.get('members', []))
                and not any(path_matches(relative, x) for x in workspace.get('exclude', [])))
    return False


def on_default_branch(reader, repository, sha):
    default = reader.github(f'/repos/{repository}')['default_branch']
    return reader.github(f'/repos/{repository}/compare/{sha}...{default}')['status'] in (
        'ahead', 'identical')


def check_crate(reader, name, version, owners):
    wanted = {o.lower() for o in owners}
    logins = [u['login'] for u in reader.crates_io(f'/crates/{name}/owners').get('users', [])]
    if not logins:
        return False, 'no crates.io owners'
    for login in logins:
        if login.lower() not in wanted:
            return False, f'crates.io owner {login} is not ours'
    answer = reader.crates_io(f'/crates/{name}/{version}')
    if not isinstance(answer.get('version'), dict):
        raise ReadError(f'/crates/{name}/{version}: no version object')
    data = answer['version'].get('trustpub_data')
    if not isinstance(data, dict):
        return False, 'not published by trusted publishing'
    if data.get('provider') != 'github':
        return False, f'published from {data.get("provider")}'
    repository = data['repository']
    run_id = data['run_id']
    sha = data['sha']
    if repository.split('/')[0].lower() not in OWN_ORGANIZATIONS:
        return False, f'published from {repository}, not one of our organizations'
    run = reader.github(f'/repos/{repository}/actions/runs/{run_id}')
    if run.get('path') != RELEASE_CALLER:
        return False, f'published by {run.get("path")}, not {RELEASE_CALLER}'
    if run.get('head_sha') != sha:
        return False, f'run {run_id} ran at {run.get("head_sha")}, not {sha}'
    if not any((w.get('path') or '').startswith(RELEASE_WORKFLOW)
               for w in run.get('referenced_workflows') or []):
        return False, f'run {run_id} did not call our release workflow'
    if not on_default_branch(reader, repository, sha):
        return False, f"published from {sha}, which is not on {repository}'s default branch"
    return True, f'owners {", ".join(logins)}; published by {repository} run {run_id} at {sha}'


GIT_SOURCE = re.compile(
    r'^git\+https://github\.com/([^/]+)/([^/?#]+?)(?:\.git)?(?:\?[^#]*)?#([0-9a-f]{40})$')


def check_git_source(reader, source):
    m = GIT_SOURCE.match(source)
    if not m:
        return False, f'git source {source} is not a GitHub commit'
    owner, repo, sha = m.groups()
    if owner.lower() not in OWN_ORGANIZATIONS:
        return False, f'git source in {owner}/{repo}, not one of our organizations'
    if not on_default_branch(reader, f'{owner}/{repo}', sha):
        return False, f"commit {sha} is not on {owner}/{repo}'s default branch"
    return True, f"commit {sha} on {owner}/{repo}'s default branch"


def check_workflow_reference(reader, reference):
    if reference.startswith('docker://') or '@' not in reference:
        return False, 'not a repository reference'
    target, ref = reference.rsplit('@', 1)
    parts = target.split('/')
    if len(parts) < 2:
        return False, 'not a repository reference'
    owner, repo = parts[0], parts[1]
    if owner.lower() not in OWN_ORGANIZATIONS:
        return False, 'third-party action or workflow'
    if not re.fullmatch(r'[0-9a-f]{40}', ref):
        return False, f'ref {ref} is not a commit SHA'
    if not on_default_branch(reader, f'{owner}/{repo}', ref):
        return False, f"commit {ref} is not on {owner}/{repo}'s default branch"
    return True, f"commit {ref} on {owner}/{repo}'s default branch"


def judge_references(reader, repository, pull_request, path):
    """(subject, ours, text) for each workflow reference the file adds, and for each `uses` line
    this helper cannot read."""
    try:
        old = read_file(reader, repository, path, pull_request['merge_base_sha'])
        new = read_file(reader, repository, path, pull_request['head_sha'])
    except ReadError as e:
        return [(path, False, f'could not read {path}: {e}')]
    judged = []
    old_unread = unread_uses_lines(old)
    for line, count in sorted(unread_uses_lines(new).items()):
        if count > old_unread[line]:
            judged.append((path, False, f'a uses line this helper cannot read: {line}'))
    for reference in reference_changes(old, new):
        if reference.startswith('./'):
            continue
        try:
            ours, text = check_workflow_reference(reader, reference)
        except ReadError as e:
            ours, text = False, f'could not read its provenance: {e}'
        except (KeyError, TypeError, AttributeError) as e:
            ours, text = False, f'could not read its provenance: unexpected answer shape: {e!r}'
        judged.append((reference, ours, text))
    return judged


def is_workflow(path):
    return matches_any(path, ('.github/workflows/*.yml', '.github/workflows/*.yaml'))


def check_own_app(reader, repository, pull_request, bot_paths):
    findings = []
    failed = False
    if not bot_paths:
        failed = True
        findings.append(('paths', 'this repository lists no paths its own apps may change'))
    for n, (author, committer, _verified) in enumerate(pull_request['commits'], 1):
        if author not in OWN_APPS:
            failed = True
            findings.append((f'commit {n}', f'authored by {author}, not by our app'))
        elif committer not in OWN_APPS:
            failed = True
            findings.append((f'commit {n}', f'committed by {committer}, not by our app'))
    inside = []
    for path in pull_request['files']:
        if matches_any(path, bot_paths):
            inside.append(path)
        else:
            failed = True
            findings.append((path, 'outside the paths this repository lets its own apps change'))
    references = []
    for path in inside:
        if is_workflow(path):
            for subject, ours, text in judge_references(reader, repository, pull_request, path):
                references.append((subject, text))
                if not ours:
                    failed = True
                    findings.append((subject, text))
    if failed:
        return 'leave', findings
    findings = [(path, 'within the bot paths') for path in inside] + references
    return 'arm', findings


def check_dependabot(reader, repository, pull_request, owners):
    findings = []
    failed = False
    ours_count = 0
    judged = 0
    for n, (author, committer, verified) in enumerate(pull_request['commits'], 1):
        if author != DEPENDABOT:
            failed = True
            findings.append((f'commit {n}', f'authored by {author}'))
        elif committer != 'web-flow':
            failed = True
            findings.append((f'commit {n}', f'committed by {committer}, not by GitHub for Dependabot'))
        elif not verified:
            failed = True
            findings.append((f'commit {n}', 'not signed by GitHub'))
    files = list(dict.fromkeys(pull_request['files']))
    for path in files:
        if not matches_any(path, DEPENDABOT_PATHS):
            failed = True
            findings.append((path, 'Dependabot does not change this file'))
    changed = set(files)
    for path in files:
        if path.split('/')[-1] == 'Cargo.toml':
            try:
                governed = governing_lock(reader, repository, pull_request['head_sha'], path, changed)
                text = 'not governed by a changed Cargo.lock'
            except (ReadError, tomllib.TOMLDecodeError) as e:
                governed, text = False, f'could not read {path}: {e}'
            if not governed:
                failed = True
                findings.append((path, text))
    for path in files:
        if path.split('/')[-1] == 'Cargo.lock':
            try:
                old = read_file(reader, repository, path, pull_request['merge_base_sha'])
                new = read_file(reader, repository, path, pull_request['head_sha'])
                old_keys = {p[:3] for p in lock_packages(old)}
                changes = lock_changes(old, new)
            except (ReadError, KeyError, TypeError, AttributeError) as e:
                failed = True
                judged += 1
                findings.append((path, f'could not read {path}: {e}'))
                continue
            for name, version, source, _checksum in changes:
                if source is None:
                    continue
                subject = f'{name} {version}'
                judged += 1
                if (name, version, source) in old_keys:
                    ours, text = False, 'checksum changed for a version already locked'
                else:
                    try:
                        if source in CRATES_IO_SOURCES:
                            ours, text = check_crate(reader, name, version, owners)
                        elif source.startswith('git+'):
                            ours, text = check_git_source(reader, source)
                        else:
                            ours, text = False, f'source {source} is neither crates.io nor git'
                    except ReadError as e:
                        ours, text = False, f'could not read its provenance: {e}'
                    except (KeyError, TypeError, AttributeError) as e:
                        ours, text = False, ('could not read its provenance: unexpected answer '
                                             f'shape: {e!r}')
                findings.append((subject, text))
                if ours:
                    ours_count += 1
                else:
                    failed = True
    for path in files:
        if is_workflow(path):
            for subject, ours, text in judge_references(reader, repository, pull_request, path):
                judged += 1
                findings.append((subject, text))
                if ours:
                    ours_count += 1
                else:
                    failed = True
    if not judged:
        failed = True
        findings.append(('dependencies', 'no dependency change found to judge'))
    return ('arm' if not failed and ours_count else 'review'), findings


def classify(reader, repository, pull_request, bot_paths, owners):
    """(verdict, findings), findings a list of (subject, text)."""
    author = pull_request['author']
    if author == DEPENDABOT:
        return check_dependabot(reader, repository, pull_request, owners)
    if author in OWN_APPS:
        return check_own_app(reader, repository, pull_request, bot_paths)
    return 'leave', [('author', f'{author} is not a bot of ours')]


def decide(verdict, head, author, labels, armed, event_head='', sender=''):
    """(action, reason): what the arm workflow does with a verdict; the first rule that matches wins."""
    if event_head and event_head != head:
        return 'none', f"the head is {head}, not this push's {event_head}; the run for that push decides"
    if author != DEPENDABOT and author not in OWN_APPS:
        return 'none', f'{author} is not a bot this workflow arms'
    why = ''
    if sender and sender != author:
        verdict = 'review' if author == DEPENDABOT else 'leave'
        why = f'the push was sent by {sender}, not {author}'
    if verdict == 'arm' and REVIEW_LABEL in labels:
        if armed:
            return 'disarm', why or (
                f'{REVIEW_LABEL} is on: an armed pull request waits for the dependency review')
        return 'none', why or (
            f'{REVIEW_LABEL} is on: the dependency review arms it, or a person does')
    if verdict == 'arm':
        return 'arm', why or 'every change is ours'
    if verdict == 'review':
        return 'review', why or 'a change needs a dependency review'
    if armed:
        return 'disarm', why or 'this head is not ours to arm'
    return 'none', why or 'this head is not ours to arm, and it is not armed'


def parse_bot_paths(text):
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith('#')]


def write_outputs(path, verdict, head_sha):
    """Append the verdict and the commit judged to a GitHub output file."""
    with open(path, 'a') as f:
        f.write(f'verdict={verdict}\nhead_sha={head_sha}\n')


def read_decision_input(path):
    """(author, labels, armed) from the file at path, the answer of the pull request endpoint."""
    try:
        with open(path) as f:
            answer = json.load(f)
        author = answer['user']['login']
        labels = [label['name'] for label in answer['labels']]
        armed = answer['auto_merge'] is not None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ReadError(f'{path}: {e!r}')
    return author, labels, armed


def main_decide(argv):
    options = {}
    rest = argv[2:]
    names = ('--verdict', '--head', '--pull-request-json', '--event-head', '--sender',
             '--github-output')
    while rest:
        if len(rest) < 2 or rest[0] not in names or rest[0] in options:
            print(__doc__, file=sys.stderr)
            return 2
        options[rest[0]] = rest[1]
        rest = rest[2:]
    if (options.get('--verdict') not in ('arm', 'review', 'leave') or '--head' not in options
            or '--pull-request-json' not in options):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        author, labels, armed = read_decision_input(options['--pull-request-json'])
    except ReadError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 1
    action, reason = decide(options['--verdict'], options['--head'], author, labels, armed,
                            options.get('--event-head', ''), options.get('--sender', ''))
    if '\n' in reason:
        print('bot_pull_request: the reason holds a newline', file=sys.stderr)
        return 1
    print(f'action: {action}')
    print(f'reason: {reason}')
    if '--github-output' in options:
        with open(options['--github-output'], 'a') as f:
            f.write(f'action={action}\nreason={reason}\n')
    return 0


def main(argv, environ=None):
    environ = os.environ if environ is None else environ
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) >= 2 and argv[1] == 'decide':
        return main_decide(argv)
    if len(argv) < 2 or argv[1] != 'classify':
        print(__doc__, file=sys.stderr)
        return 2
    options = {}
    rest = argv[2:]
    names = ('--repository', '--pull-request', '--bot-paths', '--github-output')
    while rest:
        if len(rest) < 2 or rest[0] not in names or rest[0] in options:
            print(__doc__, file=sys.stderr)
            return 2
        options[rest[0]] = rest[1]
        rest = rest[2:]
    repository = options.get('--repository', '')
    number = options.get('--pull-request', '')
    if '/' not in repository or not number.isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    token = environ.get('GH_TOKEN', '')
    if not token:
        print('GH_TOKEN is empty: classify reads the pull request through the GitHub API',
              file=sys.stderr)
        return 2
    reader = HttpReader(token)
    try:
        pull_request = read_pull_request(reader, repository, int(number))
        verdict, findings = classify(reader, repository, pull_request,
                                     parse_bot_paths(options.get('--bot-paths', '')),
                                     crates_io_owners.read_owners(crates_io_owners.OWNERS_FILE))
    except ReadError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 1
    print(f'verdict: {verdict}')
    print(f"head: {pull_request['head_sha']}")
    for subject, text in findings:
        print(f'- {subject}: {text}')
    if '--github-output' in options:
        write_outputs(options['--github-output'], verdict, pull_request['head_sha'])
    return 0


NOT_FOUND = object()  # a fixture answer that raises NotFound


class Sequence(list):
    """A fixture answer given in turn, one item per read."""


class FixtureReader:
    """Answers from two dicts keyed by the exact path passed, query included."""

    def __init__(self, github, crates_io):
        self.github_answers = github
        self.crates_io_answers = crates_io

    def _answer(self, answers, path):
        if path not in answers:
            raise ReadError(f'{path}: no fixture')
        answer = answers[path]
        if isinstance(answer, Sequence):
            if not answer:
                raise ReadError(f'{path}: no more fixture answers')
            answer = answer.pop(0)
        if answer is NOT_FOUND:
            raise NotFound(f'{path}: 404')
        return answer

    def github(self, path, raw=False):
        return self._answer(self.github_answers, path)

    def crates_io(self, path):
        return self._answer(self.crates_io_answers, path)


def selftest():
    import copy
    import tempfile

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, '..', 'fixtures', 'bot-pull-request',
                           'cargo-semver-checks-0.52.0.json')) as f:
        capture = json.load(f)

    repo = 'partsfoundry/example'
    workflows = 'partsfoundry/crate-workflows'
    base_sha, merge_base, head = 'a' * 40, 'b' * 40, 'c' * 40
    published, caller_pin = 'd' * 40, 'e' * 40
    pin_old, pin_new = '1' * 40, '2' * 40
    team = 'github:partsfoundry:crate-maintainers'
    ours_owners = ['calef', team]
    registry = CRATES_IO_SOURCES[0]
    dependabot = (DEPENDABOT, 'web-flow', True)
    smelter = ('partsfoundry-smelter[bot]', 'partsfoundry-smelter[bot]', True)

    def fail(label, message):
        print(f'bot_pull_request selftest FAILED at {label}: {message}')
        sys.exit(1)

    def commit_entry(author, committer, verified):
        return {'author': None if author is None else {'login': author},
                'committer': None if committer is None else {'login': committer},
                'commit': {'verification': {'verified': verified}}}

    def contents_key(path, sha):
        return f'/repos/{repo}/contents/{path}?ref={sha}'

    def world(author, commits, files, contents=()):
        g = {}
        pull = f'/repos/{repo}/pulls/1'
        g[pull] = {'user': {'login': author}, 'head': {'sha': head}, 'base': {'sha': base_sha},
                   'commits': len(commits), 'changed_files': len(files)}
        g[f'/repos/{repo}/compare/{base_sha}...{head}'] = {'merge_base_commit': {'sha': merge_base}}
        g[f'{pull}/commits?per_page=100&page=1'] = [commit_entry(*c) for c in commits]
        g[f'{pull}/files?per_page=100&page=1'] = [{'filename': name} for name in files]
        for path, old, new in contents:
            g[contents_key(path, merge_base)] = old
            g[contents_key(path, head)] = new
        return g

    def on_main(g, repository, sha, status='ahead'):
        g[f'/repos/{repository}'] = {'default_branch': 'main'}
        g[f'/repos/{repository}/compare/{sha}...main'] = {'status': status}

    def lock(*packages):
        out = []
        for name, version, source, checksum in packages:
            out.append(f'[[package]]\nname = "{name}"\nversion = "{version}"\n')
            if source:
                out[-1] += f'source = "{source}"\n'
            if checksum:
                out[-1] += f'checksum = "{checksum}"\n'
        return '\n'.join(out)

    def crate(name='ours', version='0.2.0', logins=tuple(ours_owners), version_answer=None):
        g = {}
        on_main(g, repo, published)
        g[f'/repos/{repo}/actions/runs/7'] = {
            'path': RELEASE_CALLER, 'head_sha': published,
            'referenced_workflows': [{'path': RELEASE_WORKFLOW + caller_pin}]}
        c = {f'/crates/{name}/owners': {'users': [{'login': x} for x in logins]},
             f'/crates/{name}/{version}': version_answer or {'version': {'trustpub_data': {
                 'provider': 'github', 'repository': repo, 'run_id': '7', 'sha': published}}}}
        return g, c

    workspace = ('example', '0.1.0', None, None)
    old_lock = lock(workspace, ('ours', '0.1.0', registry, 'aa'))
    new_lock = lock(workspace, ('ours', '0.2.0', registry, 'bb'))
    cases = []

    def case(label, verdict, text, github, crates=None, bot_paths=()):
        cases.append((label, verdict, text, github, crates or {}, list(bot_paths)))

    def dependabot_case(label, verdict, text, commits=None, files=('Cargo.lock',), old=old_lock,
                        new=new_lock, contents=None, mutate=None, crate_args=None):
        g, c = crate(**(crate_args or {}))
        g.update(world(DEPENDABOT, commits or [dependabot], list(files),
                       contents if contents is not None else [('Cargo.lock', old, new)]))
        if mutate:
            mutate(g, c)
        case(label, verdict, text, g, c)

    def workflow_text(*references):
        return 'jobs:\n' + ''.join(f'  j{i}:\n    uses: {r}\n' for i, r in enumerate(references))

    check_yml = f'{workflows}/.github/workflows/check.yml'
    workflow_path = '.github/workflows/ci.yml'
    default_branch_text = f"on {workflows}'s default branch"

    def workflow_world(author, commits, old, new):
        g = world(author, commits, [workflow_path], [(workflow_path, old, new)])
        on_main(g, workflows, pin_new)
        return g

    # the pull request's authors and our app's rules
    case('a person\'s pull request', 'leave', 'is not a bot of ours',
         world('calef', [('calef', 'calef', True)], ['x']))
    case('our app, CHANGELOG.md', 'arm', 'within the bot paths',
         world('partsfoundry-smelter[bot]', [smelter], ['CHANGELOG.md']), bot_paths=['CHANGELOG.md'])
    case('our app, the smelter writes and commits', 'arm', 'within the bot paths',
         world('partsfoundry-smelter[bot]',
               [('partsfoundry-smelter[bot]', 'nife-smelter[bot]', True),
                ('nife-smelter[bot]', 'nife-smelter[bot]', True)], ['CHANGELOG.md']),
         bot_paths=['CHANGELOG.md'])
    case('our app, a path outside the bot paths', 'leave', 'outside the paths',
         world('partsfoundry-smelter[bot]', [smelter], ['src/lib.rs']), bot_paths=['CHANGELOG.md'])
    case('our app, no bot paths', 'leave', 'lists no paths',
         world('partsfoundry-smelter[bot]', [smelter], ['CHANGELOG.md']))
    case('our app, a commit by calef', 'leave', 'authored by calef, not by our app',
         world('partsfoundry-smelter[bot]', [smelter, ('calef', 'calef', True)], ['CHANGELOG.md']),
         bot_paths=['CHANGELOG.md'])
    case('our app, committed by calef', 'leave', 'committed by calef, not by our app',
         world('partsfoundry-smelter[bot]', [('nife-smelter[bot]', 'calef', True)], ['CHANGELOG.md']),
         bot_paths=['CHANGELOG.md'])
    case('our app, a workflow pin to our commit on main', 'arm', default_branch_text,
         workflow_world('partsfoundry-smelter[bot]', [smelter],
                        workflow_text(f'{check_yml}@{pin_old}'), workflow_text(f'{check_yml}@{pin_new}')),
         bot_paths=['.github/workflows/*.yml'])
    case('our app, a workflow pin to a third-party action', 'leave', 'third-party action or workflow',
         workflow_world('partsfoundry-smelter[bot]', [smelter],
                        workflow_text(f'taiki-e/install-action@{pin_old}'),
                        workflow_text(f'taiki-e/install-action@{pin_new}')),
         bot_paths=['.github/workflows/*.yml'])

    # Dependabot's crates
    dependabot_case('Dependabot, our crate', 'arm', f'published by {repo} run 7')
    dependabot_case('Dependabot, plus a commit by calef', 'review', 'authored by calef',
                    commits=[dependabot, ('calef', 'web-flow', True)])
    dependabot_case('Dependabot, committed by calef', 'review',
                    'committed by calef, not by GitHub for Dependabot',
                    commits=[dependabot, (DEPENDABOT, 'calef', True)])
    dependabot_case('Dependabot, an unverified commit', 'review', 'not signed by GitHub',
                    commits=[dependabot, (DEPENDABOT, 'web-flow', False)])
    dependabot_case('Dependabot, a checksum changed alone', 'review', 'checksum changed',
                    old=lock(workspace, ('ours', '0.1.0', registry, 'aa'), ('pinned', '1.0.0', registry, 'aa')),
                    new=lock(workspace, ('ours', '0.2.0', registry, 'bb'), ('pinned', '1.0.0', registry, 'bb')))
    dependabot_case('Dependabot, plus src/lib.rs', 'review', 'does not change this file',
                    files=('Cargo.lock', 'src/lib.rs'))
    dependabot_case('Dependabot, an extra owner', 'review', 'owner someone is not ours',
                    crate_args={'logins': ours_owners + ['someone']})
    dependabot_case('Dependabot, no owners', 'review', 'no crates.io owners',
                    crate_args={'logins': []})
    dependabot_case('Dependabot, trustpub_data null', 'review', 'not published by trusted publishing',
                    crate_args={'version_answer': {'version': {'trustpub_data': None}}})
    dependabot_case('Dependabot, the cargo-semver-checks capture', 'review',
                    'published from obi1kenobi/cargo-semver-checks',
                    old=lock(workspace, ('cargo-semver-checks', '0.51.0', registry, 'aa')),
                    new=lock(workspace, ('cargo-semver-checks', '0.52.0', registry, 'bb')),
                    crate_args={'name': 'cargo-semver-checks', 'version': '0.52.0',
                                'version_answer': capture})
    dependabot_case('Dependabot, a run of another workflow file', 'review',
                    'not .github/workflows/release.yml',
                    mutate=lambda g, c: g[f'/repos/{repo}/actions/runs/7'].update(
                        path='.github/workflows/publish.yml'))
    dependabot_case('Dependabot, a run at another commit', 'review', 'ran at',
                    mutate=lambda g, c: g[f'/repos/{repo}/actions/runs/7'].update(head_sha='f' * 40))
    dependabot_case('Dependabot, no call to our release workflow', 'review',
                    'did not call our release workflow',
                    mutate=lambda g, c: g[f'/repos/{repo}/actions/runs/7'].update(
                        referenced_workflows=[{'path': 'someone/else/.github/workflows/x.yml@main'}]))
    dependabot_case('Dependabot, a commit off the default branch', 'review',
                    f"not on {repo}'s default branch",
                    mutate=lambda g, c: on_main(g, repo, published, 'diverged'))
    dependabot_case('Dependabot, the owners unreadable', 'review', 'could not read',
                    mutate=lambda g, c: c.pop('/crates/ours/owners'))
    dependabot_case('Dependabot, a new third-party crate', 'review', 'is not ours',
                    new=lock(workspace, ('ours', '0.2.0', registry, 'bb'), ('theirs', '1.0.0', registry, 'cc')),
                    mutate=lambda g, c: c.update({'/crates/theirs/owners': {'users': [{'login': 'someone'}]}}))
    dependabot_case('Dependabot, only a workspace version', 'review', 'no dependency change found',
                    old=lock(workspace), new=lock(('example', '0.2.0', None, None)))
    package = '[package]\nname = "a"\n'
    dependabot_case('Dependabot, Cargo.toml without Cargo.lock', 'review',
                    'not governed by a changed Cargo.lock',
                    files=('Cargo.toml',), contents=[('Cargo.toml', '', package)])

    def member_case(label, verdict, text, manifest, workspace):
        def mutate(g, c):
            g[contents_key(manifest, head)] = package
            g[contents_key('Cargo.toml', head)] = workspace
            if manifest != 'crates/a/Cargo.toml':
                return
            g[contents_key('crates/Cargo.toml', head)] = NOT_FOUND
        dependabot_case(label, verdict, text, files=('Cargo.lock', manifest),
                        contents=[('Cargo.lock', old_lock, new_lock)], mutate=mutate)

    members = '[workspace]\nmembers = ["crates/*"]\n'
    member_case('Dependabot, a workspace member', 'arm', f'published by {repo} run 7',
                'crates/a/Cargo.toml', members)
    member_case('Dependabot, a manifest outside the workspace', 'review',
                'not governed by a changed Cargo.lock', 'fuzz/Cargo.toml', members)
    member_case('Dependabot, an excluded member', 'review', 'not governed by a changed Cargo.lock',
                'crates/a/Cargo.toml', members + 'exclude = ["crates/a"]\n')
    dependabot_case('Dependabot, a trustpub_data without sha', 'review', 'unexpected answer shape',
                    crate_args={'version_answer': {'version': {'trustpub_data': {
                        'provider': 'github', 'repository': repo, 'run_id': '7'}}}})

    # Dependabot's git sources and workflow references
    git_sha = '9' * 40

    def git_mutate(owner):
        def mutate(g, c):
            on_main(g, f'{owner}/example', git_sha)
        return mutate

    for owner, verdict, text in (('partsfoundry', 'arm', f"on {repo}'s default branch"),
                                 ('someone', 'review', 'not one of our organizations')):
        dependabot_case(f'Dependabot, a git source in {owner}/example', verdict, text,
                        old=lock(workspace),
                        new=lock(workspace, ('lib', '1.0.0', f'git+https://github.com/{owner}/example#{git_sha}', None)),
                        mutate=git_mutate(owner))

    def reference_case(label, verdict, text, old, new, old_answer=None):
        g = world(DEPENDABOT, [dependabot], [workflow_path],
                  [(workflow_path, old if old_answer is None else old_answer, new)])
        on_main(g, workflows, pin_new)
        case(label, verdict, text, g)

    reference_case('Dependabot, a workflow pin to our commit', 'arm', default_branch_text,
                   workflow_text(f'{check_yml}@{pin_old}'), workflow_text(f'{check_yml}@{pin_new}'))
    reference_case('Dependabot, a new workflow file', 'arm', default_branch_text,
                   '', workflow_text(f'{check_yml}@{pin_new}'), old_answer=NOT_FOUND)
    reference_case('Dependabot, a third-party action', 'review', 'third-party action or workflow',
                   workflow_text(f'taiki-e/install-action@{pin_old}'),
                   workflow_text(f'taiki-e/install-action@{pin_new}'))
    unread_pin = workflow_text(f'{check_yml}@{pin_new}')
    reference_case('Dependabot, a flow-style uses line', 'review', 'a uses line this helper cannot read',
                   workflow_text(f'{check_yml}@{pin_old}'),
                   unread_pin + f'  steps:\n    - {{uses: someone/action@{pin_new}}}\n')
    reference_case('Dependabot, a quoted uses key', 'review', 'a uses line this helper cannot read',
                   workflow_text(f'{check_yml}@{pin_old}'),
                   unread_pin + f'  steps:\n    - "uses": someone/action@{pin_new}\n')
    reference_case('Dependabot, a tag instead of a SHA', 'review', 'is not a commit SHA',
                   workflow_text(f'{check_yml}@v21'), workflow_text(f'{check_yml}@v22'))
    reference_case('Dependabot, our bump and a third-party action', 'review',
                   'third-party action or workflow',
                   workflow_text(f'{check_yml}@{pin_old}', f'taiki-e/install-action@{pin_old}'),
                   workflow_text(f'{check_yml}@{pin_new}', f'taiki-e/install-action@{pin_new}'))

    # direct assertions first, so that a broken path rule is the first failure
    direct = [
        ('path_matches a workflow', path_matches('.github/workflows/ci.yml', '.github/workflows/*.yml'), True),
        ('path_matches a deeper workflow', path_matches('.github/workflows/sub/ci.yml',
                                                        '.github/workflows/*.yml'), False),
        ('path_matches a nested lock', path_matches('crates/a/Cargo.lock', '*/*/Cargo.lock'), True),
        ('workflow_references', sorted(workflow_references(
            "a:\n  uses: a/b@c # v1\n- uses: 'a/b@c'\n# uses: x/y@z\n").items()), [('a/b@c', 2)]),
        ('reference_changes counts', reference_changes('uses: a/b@c\n', 'uses: a/b@c\nuses: a/b@c\n'),
         ['a/b@c']),
    ]
    for label, got, want in direct:
        if got != want:
            fail(label, f'expected {want}, got {got}')

    # the reading itself
    g = world('calef', [('calef', 'calef', True)], ['x'])
    g[f'/repos/{repo}/pulls/1']['commits'] = 2
    try:
        read_pull_request(FixtureReader(g, {}), repo, 1)
        fail('a short commit list', 'no ReadError')
    except ReadError as e:
        if 'lists 1 of 2 commits' not in str(e):
            fail('a short commit list', str(e))
    g = world('calef', [('calef', 'calef', True)], ['x'])
    g[f'/repos/{repo}/pulls/1']['changed_files'] = 3
    try:
        read_pull_request(FixtureReader(g, {}), repo, 1)
        fail('a short file list', 'no ReadError')
    except ReadError as e:
        if 'lists 1 of 3 files' not in str(e):
            fail('a short file list', str(e))
    g = world('calef', [('calef', 'calef', True)], ['x'])
    g[f'/repos/{repo}/pulls/1/files?per_page=100&page=1'] = [{'filename': 'new', 'previous_filename': 'old'}]
    g[f'/repos/{repo}/pulls/1']['changed_files'] = 1
    got = read_pull_request(FixtureReader(g, {}), repo, 1)['files']
    if got != ['new', 'old']:
        fail('a renamed file', f'expected both names, got {got}')
    g = world('calef', [('calef', 'calef', True)] * 101, ['x'])
    g[f'/repos/{repo}/pulls/1/commits?per_page=100&page=1'] = [commit_entry('calef', 'calef', True)] * 100
    g[f'/repos/{repo}/pulls/1/commits?per_page=100&page=2'] = [commit_entry('calef', 'calef', True)]
    got = len(read_pull_request(FixtureReader(g, {}), repo, 1)['commits'])
    if got != 101:
        fail('two pages of commits', f'expected 101, got {got}')
    g = world('calef', [('calef', 'calef', True)], ['x'])
    pull_path = f'/repos/{repo}/pulls/1'
    moved = copy.deepcopy(g[pull_path])
    moved['head']['sha'] = 'f' * 40
    g[pull_path] = Sequence([g[pull_path], moved])
    try:
        read_pull_request(FixtureReader(g, {}), repo, 1)
        fail('a head that moved', 'no ReadError')
    except ReadError as e:
        if 'the head moved' not in str(e):
            fail('a head that moved', str(e))
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, 'output')
        write_outputs(out, 'arm', head)
        with open(out) as f:
            got = f.read()
    if got != f'verdict=arm\nhead_sha={head}\n':
        fail('write_outputs', f'got {got!r}')
    checked = len(direct) + 6

    for label, verdict, text, github, crates, bot_paths in cases:
        reader = FixtureReader(github, crates)
        try:
            pull_request = read_pull_request(reader, repo, 1)
            got_verdict, findings = classify(reader, repo, pull_request, bot_paths, ours_owners)
        except ReadError as e:
            fail(label, f'unexpected ReadError: {e}')
        if got_verdict != verdict:
            fail(label, f'expected verdict {verdict}, got {got_verdict}: {findings}')
        if not any(text in f'{s}: {t}' for s, t in findings):
            fail(label, f'no finding contains {text!r}: {findings}')
        checked += 1

    H, E = 'a' * 40, 'b' * 40
    OURS = 'partsfoundry-smelter[bot]'
    DEP = 'dependabot[bot]'
    decide_cases = [
        ('decide, ours', ('arm', H, OURS, [], False, H, OURS), 'arm', 'every change is ours'),
        ('decide, Dependabot ours', ('arm', H, DEP, [], False, H, DEP), 'arm',
         'every change is ours'),
        ('decide, a later push', ('arm', H, OURS, [], False, E, OURS), 'none',
         'the run for that push decides'),
        ("decide, a person's pull request", ('leave', H, 'calef', [], True, H, 'calef'), 'none',
         'calef is not a bot'),
        ('decide, Dependabot pushed by a person', ('arm', H, DEP, [], False, H, 'calef'), 'review',
         f'sent by calef, not {DEP}'),
        ('decide, our app pushed by a person', ('arm', H, OURS, [], True, H, 'calef'), 'disarm',
         'sent by calef'),
        ('decide, the review label on', ('arm', H, DEP, [REVIEW_LABEL], False, H, DEP), 'none',
         'dependency-review is on'),
        ('decide, the review label on, armed', ('arm', H, DEP, [REVIEW_LABEL], True, H, DEP), 'disarm',
         'waits for the dependency review'),
        ('decide, review', ('review', H, DEP, [], True, H, DEP), 'review',
         'a change needs a dependency review'),
        ('decide, leave, armed', ('leave', H, OURS, [], True, H, OURS), 'disarm',
         'not ours to arm'),
        ('decide, leave, not armed', ('leave', H, OURS, [], False, H, OURS), 'none',
         'and it is not armed'),
        ('decide, a dry run', ('arm', H, OURS, [], False), 'arm', 'every change is ours'),
    ]
    for label, arguments, action, text in decide_cases:
        got_action, got_reason = decide(*arguments)
        if got_action != action or text not in got_reason:
            fail(label, f'expected {action} with {text!r}, got {got_action}: {got_reason}')
        checked += 1
    with tempfile.TemporaryDirectory() as d:
        pull_json = os.path.join(d, 'pull.json')
        out = os.path.join(d, 'output')
        with open(pull_json, 'w') as f:
            f.write('{"user": {"login": "dependabot[bot]"}, '
                    '"labels": [{"name": "dependency-review"}], "auto_merge": null}')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()) as err:
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull_json, '--github-output', out])
        with open(out) as f:
            got = f.read()
        if code != 0 or got != ('action=none\nreason=dependency-review is on: the dependency '
                                'review arms it, or a person does\n'):
            fail('decide, the command line', f'exit {code}, output {got!r}')
        checked += 1
        with open(pull_json, 'w') as f:
            f.write('{}')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()) as err:
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull_json, '--github-output', out])
        if code != 1 or not err.getvalue().startswith('bot_pull_request: '):
            fail('decide, a bad file', f'expected exit 1 with an error, got {code}')
        checked += 1
        pull2_json = os.path.join(d, 'pull2.json')
        out2 = os.path.join(d, 'output2')
        with open(pull2_json, 'w') as f:
            f.write('{"user": {"login": "dependabot[bot]"}, "labels": [], "auto_merge": null}')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()) as err:
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--event-head', H, '--sender', 'x\ny', '--pull-request-json', pull2_json,
                         '--github-output', out2])
        if (code != 1 or not err.getvalue().startswith('bot_pull_request: the reason holds a newline')
                or os.path.exists(out2)):
            fail('decide, a reason with a newline',
                 f'expected exit 1, the newline error and no output file, got {code}')
        checked += 1
    print(f'bot_pull_request selftest: {checked} cases passed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
