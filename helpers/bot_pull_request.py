#!/usr/bin/env python3
"""Read one bot pull request and say whether it is ours to arm (name provisional).

    python3 helpers/bot_pull_request.py classify --repository OWNER/REPO --pull-request N [--bot-paths TEXT] [--github-output PATH] [--settings PATH]
    python3 helpers/bot_pull_request.py decide --verdict WORD --head SHA --pull-request-json PATH [--merge-queue-json PATH] [--event-head SHA] [--sender LOGIN] [--github-output PATH] [--settings PATH] [--withhold true|false]
    python3 helpers/bot_pull_request.py state --repository OWNER/REPO --pull-request N [--github-output PATH]
    python3 helpers/bot_pull_request.py --selftest

`classify` needs GH_TOKEN in the environment (any token that reads the repository). `--bot-paths` is
newline-separated path patterns (matched one segment at a time by `fnmatch`, so `*` and `[...]`
never cross a `/`) that this repository's own apps may change; blank lines and lines starting with
`#` are ignored. Standard output: the first line is `verdict: arm`, `verdict: review`
or `verdict: leave`; the second is `head: <sha>`, the commit judged; each later line is
`- <subject>: <finding>`, one per path, commit or dependency judged. With `--github-output PATH`,
`verdict=<word>` and `head_sha=<sha>` are also appended to PATH, so that a caller arms only the
commit that was judged. The exit code is 0
whatever the verdict, 1 when the pull request, its commits or its file list cannot be read, 2 for
bad usage, a missing GH_TOKEN, or an unreadable or invalid settings file. `main` resolves the facts
for the repository's owner and exits 2 naming the variable when resolution fails; `classify` takes
`facts` and `template` and resolves nothing.

The rules, which judge provenance and never a name (a dependency that takes one of our names must
not be armed):

- A pull request whose author is neither Dependabot nor one of our apps is left alone.
- Our app's pull request is `arm` when our app wrote and committed every commit, every changed path
  matches a bot path or is a shared copy that matches what `sync` produces from the merge base and
  the template at the pinned release, and each workflow reference a changed workflow file adds names
  a commit on the default branch of a repository that is ours for the judging organization.
  Otherwise it is left alone.
- Dependabot's pull request is `arm` when Dependabot wrote every commit, GitHub committed and signed
  it, it changes only the files Dependabot changes, and every dependency it adds is ours; at least
  one must be judged. An app commit on Dependabot's pull request is trusted by content, not by who
  wrote it: each changed shared copy at the head equals what `sync` produces from the merge base and
  the template at the pinned release, no `Cargo.toml` or `Cargo.lock` is changed by an app commit,
  and changed workflows move only template pin lines, each naming the pinned release. Otherwise it
  needs a dependency review.
- A crates.io version is ours when every owner is one of ours (the `CRATE_WORKFLOWS_CRATES_IO_OWNERS`
  fact, `docs/organization-variables.md`, with the legacy fallback for a legacy organization) and
  trusted publishing recorded a run of a repository that is ours, which was the release workflow's
  caller at a commit on that repository's default branch and called the template repository's
  release workflow.
- A git source or a workflow reference is ours when it names a commit on the default branch of a
  repository that is ours: owned by one of the judging organization's own organizations
  (`CRATE_WORKFLOWS_OWN_ORGANIZATIONS`, with the legacy fallback for a legacy organization), the
  template repository in settings/repository-settings.json, or a repository named in its
  repositories_elsewhere list.
- The trusted login is `{facts['app_slug']}[bot]` from the `CRATE_WORKFLOWS_APP_SLUG` fact
  (`docs/organization-variables.md`, with the legacy fallback for a legacy organization).
- There is no fork guard: the author and content rules judge a pull request from a fork as any
  other.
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
- A `--sender` that is not the author turns Dependabot's into a review and our app's into `leave`,
  except that when the author is Dependabot and the sender is one of our apps, `decide` keeps the
  verdict `classify` gave.
- `arm` with `--withhold true`: disarm when armed or queued, otherwise nothing; no label and no
  comment.
- `arm` with the dependency-review label on: disarm when armed, otherwise nothing (the review arms
  it).
- `arm`: arm. `review`: review (disarm, label, comment). Otherwise: disarm when armed.

`decide --withhold true` withholds an `arm` verdict (returning `disarm` when armed or queued and
`none` otherwise) while keeping the verdict line `arm`.

`decide` reads no token. `--verdict` is `arm`, `review` or `leave`; `--head` is the `head_sha` that
`classify` printed. `--pull-request-json` is a file holding the answer of `GET
/repos/<owner>/<repo>/pulls/<n>`, of which `decide` reads `user.login`, `labels[].name` and
`auto_merge`. `--merge-queue-json` is a file holding the answer of the GraphQL query below, which
carries `mergeQueueEntry { position state }`; a missing file means the caller asked nothing, so the
pull request is judged on `auto_merge` alone. `--event-head` and `--sender` are the event's
`pull_request.head.sha` and `sender.login`; the workflow leaves both out on a dry run of another
pull request. The workflow passes `--sender` on `synchronize`, where `sender.login` is whoever
pushed, and on every other event but `opened` (`reopened` and `ready_for_review` in our callers)
unless the author is Dependabot: our app's pull request is armed only when the app itself acted. It
passes none on `opened`. Standard output is `action: <word>` (`arm`, `review`, `disarm`
or `none`), then `reason: <text>`; with `--github-output PATH`, `action=<word>` and `reason=<text>`
are also appended to PATH. The exit code is 0 whatever the action, 1 when the JSON file cannot be
read or lacks a field or the reason would hold a newline, 2 for bad usage, an unreadable or
invalid settings file, or a missing organization fact.

Two states are read, and they are named apart. `armed` is auto-merge set, `auto_merge` not null.
`queued` is an entry in the base branch's merge queue, at a position. GitHub clears auto-merge when
it enqueues a pull request, so `auto_merge` is null for every queued pull request and a reader that
asks only that field calls a queued pull request unarmed: `--selftest` holds both states, and a
pull request that is neither. `decide` treats either state as one that must not be armed again, and
its reason names which one holds.

`state` reads both over the network and prints `state: armed`, `state: queued` or `state: unarmed`,
then, queued, `queue: position <n>, state <state>`. With `--github-output PATH` it appends
`state=<word>` and `queue_position=<n>`, the position empty when the pull request is not queued, so
that a shell can act on the state without reading prose. It needs GH_TOKEN, exits 1 when the pull
request or its queue entry cannot be read, and 2 for bad usage.
"""

import base64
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

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import organization  # noqa: E402
import organization_variables  # noqa: E402
import shared_copies  # noqa: E402

TEMPLATE_ROOT = os.path.dirname(here)  # the .crate-workflows checkout root
LOCAL_MANIFEST = os.path.join(TEMPLATE_ROOT, 'shared-copies.toml')
DEPENDABOT = 'dependabot[bot]'  # the login Dependabot's pull requests and commits carry
CRATES_IO_SOURCES = ('registry+https://github.com/rust-lang/crates.io-index',
                     'sparse+https://index.crates.io/')  # the Cargo.lock sources that mean crates.io
RELEASE_CALLER = '.github/workflows/release.yml'  # the workflow in a crate that calls ours
DEPENDABOT_PATHS = ('Cargo.toml', 'Cargo.lock', '*/Cargo.toml', '*/Cargo.lock', '*/*/Cargo.toml',
                    '*/*/Cargo.lock', '.github/workflows/*.yml',
                    '.github/workflows/*.yaml')  # the files Dependabot changes for Cargo and Actions
# the label that marks a pull request for a dependency review (name provisional)
REVIEW_LABEL = 'dependency-review'
GITHUB_API = 'https://api.github.com'  # the root every GitHub path is taken from
CRATES_IO_API = 'https://crates.io/api/v1'  # the root every crates.io path is taken from
# The queue entry is the second state: GitHub clears auto-merge when it enqueues a pull request, so
# `auto_merge` alone reads every queued pull request as unarmed.
MERGE_QUEUE_QUERY = '''query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      mergeQueueEntry { position state }
    }
  }
}'''


def agent_for(repository=None):
    """The User-Agent: the template repository is the contact when one was read, else generic."""
    if repository:
        return f'{repository.replace("/", "-")} bot-pull-request (https://github.com/{repository})'
    return 'crate-workflows bot-pull-request'


class ReadError(Exception):
    """A pull request, a file or a registry answer could not be read."""


class NotFound(ReadError):
    """The server answered 404."""


class ModeError(Exception):
    """A file's mode is not a regular file mode this helper accepts (name provisional)."""


class HttpReader:
    """All network access, so that the selftest replaces it."""

    def __init__(self, token, repository=None):
        self.token = token
        self.agent = agent_for(repository)

    def github(self, path, raw=False):
        headers = {
            'Authorization': f'Bearer {self.token}',
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': self.agent,
            'Accept': 'application/vnd.github.raw' if raw else 'application/vnd.github+json',
        }
        url = GITHUB_API + path
        body = self._get(url, headers)
        return body if raw else self._parse(url, body)

    def crates_io(self, path):
        time.sleep(1)  # crates.io's crawler policy asks for one request a second
        url = CRATES_IO_API + path
        return self._parse(url, self._get(url, {'User-Agent': self.agent}))

    def graphql(self, key, query, variables):
        """The answer to QUERY, read at KEY when the selftest replaces this reader."""
        headers = {
            'Authorization': f'Bearer {self.token}',
            'User-Agent': self.agent,
            'Content-Type': 'application/json',
        }
        url = GITHUB_API + '/graphql'
        body = json.dumps({'query': query, 'variables': variables}).encode('utf-8')
        answer = self._parse(url, self._post(url, headers, body))
        if answer.get('errors'):
            raise ReadError(f'{key}: {answer["errors"]}')
        return answer

    @staticmethod
    def _parse(url, body):
        try:
            return json.loads(body)
        except ValueError as e:
            raise ReadError(f'{url}: not JSON: {e}') from None

    @staticmethod
    def _post(url, headers, body):
        return HttpReader._read(urllib.request.Request(url, data=body, headers=headers), url)

    @staticmethod
    def _get(url, headers):
        return HttpReader._read(urllib.request.Request(url, headers=headers), url)

    @staticmethod
    def _read(request, url):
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


def read_file_bytes(reader, repository, path, sha):
    """A file's bytes at a commit, or None on NotFound (name provisional)."""
    try:
        answer = reader.github(
            f'/repos/{repository}/contents/{urllib.parse.quote(path)}?ref={sha}')
    except NotFound:
        return None
    if (not isinstance(answer, dict) or answer.get('type') != 'file'
            or answer.get('encoding') != 'base64' or not isinstance(answer.get('content'), str)):
        raise ReadError(f'{path}: unexpected contents answer')
    try:
        return base64.b64decode(answer['content'])
    except ValueError as error:
        raise ReadError(f'{path}: {error}') from None


def tree_modes(reader, repository, sha, cache):
    """{path: mode} for a commit, cached under (repository, sha) (name provisional)."""
    key = (repository, sha)
    if key in cache:
        return cache[key]
    answer = reader.github(f'/repos/{repository}/git/trees/{sha}?recursive=1')
    if (not isinstance(answer, dict) or answer.get('truncated') is not False
            or not isinstance(answer.get('tree'), list)):
        raise ReadError(f'{repository}@{sha}: unexpected tree answer')
    modes = {}
    for entry in answer['tree']:
        if (not isinstance(entry, dict) or not isinstance(entry.get('path'), str)
                or not isinstance(entry.get('mode'), str)):
            raise ReadError(f'{repository}@{sha}: unexpected tree entry')
        modes[entry['path']] = entry['mode']
    cache[key] = modes
    return modes


def read_contents(reader, repository, path, sha, cache):
    """(bytes, executable) at a commit, or None; another mode raises ModeError (name provisional)."""
    data = read_file_bytes(reader, repository, path, sha)
    if data is None:
        return None
    mode = tree_modes(reader, repository, sha, cache).get(path)
    if mode == '100755':
        return data, True
    if mode == '100644':
        return data, False
    raise ModeError(f'{path}: mode {mode}')


def local_manifest(manifest=None):
    """The manifest at the workflow's own commit, never reading scaffold/ (name provisional)."""
    if manifest is not None:
        return manifest
    try:
        with open(LOCAL_MANIFEST, encoding='utf-8') as handle:
            text = handle.read()
        return shared_copies.parse_manifest(text)
    except (OSError, UnicodeDecodeError, shared_copies.ManifestError) as error:
        raise ReadError(str(error)) from None


def shared_copy_paths(manifest):
    """The manifest's whole files and part pages (name provisional)."""
    return set(manifest['files']) | set(manifest['parts'])


def head_template_pin(reader, repository, pull_request, template):
    """(sha, error): the one template pin the head's callers name, on the template's default
    branch (name provisional)."""
    head_sha = pull_request['head_sha']
    try:
        entries = reader.github(
            f'/repos/{repository}/contents/.github/workflows?ref={head_sha}')
    except NotFound:
        entries = []
    if not isinstance(entries, list):
        raise ReadError(f'{repository}: unexpected .github/workflows answer')
    shas = set()
    tags = set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
            raise ReadError(f'{repository}: unexpected .github/workflows entry')
        if entry.get('type') != 'file':
            continue
        name = entry['name']
        if not (name.endswith('.yml') or name.endswith('.yaml')):
            continue
        text = read_file(reader, repository, f'.github/workflows/{name}', head_sha)
        for _value, _workflow, sha, tag in shared_copies.template_pins(
                text, template['repository']):
            shas.add(sha)
            tags.add(tag)
    if len(shas) != 1:
        return None, ('template pin', "the head's callers do not name one template release")
    sha = next(iter(shas))
    if not on_default_branch(reader, template['repository'], sha):
        return None, ('template pin', "the pinned commit is not on the template's default branch")
    for tag in tags:
        tag_ref = reader.github(f"/repos/{template['repository']}/git/ref/tags/{tag}")
        if (not isinstance(tag_ref, dict) or not isinstance(tag_ref.get('object'), dict)
                or not isinstance(tag_ref['object'].get('type'), str)
                or not isinstance(tag_ref['object'].get('sha'), str)):
            raise ReadError(f"{template['repository']}: unexpected tag answer for {tag}")
        tag_object = tag_ref['object']
        if tag_object['type'] == 'tag':
            tag_answer = reader.github(
                f"/repos/{template['repository']}/git/tags/{tag_object['sha']}")
            if (not isinstance(tag_answer, dict) or not isinstance(tag_answer.get('object'), dict)
                    or not isinstance(tag_answer['object'].get('sha'), str)):
                raise ReadError(f"{template['repository']}: unexpected tag answer for {tag}")
            commit_sha = tag_answer['object']['sha']
        elif tag_object['type'] == 'commit':
            commit_sha = tag_object['sha']
        else:
            raise ReadError(
                f"{template['repository']}: tag {tag} has object type {tag_object['type']}")
        if commit_sha != sha:
            return None, ('template pin', 'the pinned tag does not name the pinned commit')
    return sha, None


def check_shared_copies(reader, repository, pull_request, paths, manifest, template):
    """(findings, failed) for the changed shared copies (name provisional)."""
    paths = list(dict.fromkeys(paths))
    if not paths:
        return [], False
    pin_sha, pin_error = head_template_pin(reader, repository, pull_request, template)
    if pin_error is not None:
        return [pin_error], True
    manifest_bytes = read_file_bytes(reader, template['repository'], 'shared-copies.toml',
                                     pin_sha)
    if manifest_bytes is None:
        pinned_manifest = {'files': (), 'parts': {}}
    else:
        try:
            pinned_manifest = shared_copies.parse_manifest(manifest_bytes.decode('utf-8'))
        except UnicodeDecodeError as error:
            raise ReadError(f'shared-copies.toml: {error}') from None
        except shared_copies.ManifestError as error:
            raise ReadError(str(error)) from None
    head_sha = pull_request['head_sha']
    exceptions_bytes = read_file_bytes(reader, repository,
                                       '.github/shared-copy-exceptions', head_sha)
    if exceptions_bytes is None:
        exceptions_text = ''
    else:
        try:
            exceptions_text = exceptions_bytes.decode('utf-8')
        except UnicodeDecodeError as error:
            raise ReadError(f'.github/shared-copy-exceptions: {error}') from None
    entries, errors = shared_copies.parse_exceptions_text(
        exceptions_text, '.github/shared-copy-exceptions', pinned_manifest)
    if errors:
        return [('.github/shared-copy-exceptions', errors[0])], True
    exceptions = set(entries)
    findings = []
    failed = False
    tree_cache = {}
    merge_base_sha = pull_request['merge_base_sha']
    for path in paths:
        path_failed = False
        try:
            old = read_contents(reader, repository, path, merge_base_sha, tree_cache)
            new = read_contents(reader, repository, path, head_sha, tree_cache)
            template_content = read_contents(reader, template['repository'], f'scaffold/{path}',
                                             pin_sha, tree_cache)
        except ModeError:
            findings.append((path, "differs from the release's copy"))
            failed = True
            continue
        old_bytes = None if old is None else old[0]
        old_exec = None if old is None else old[1]
        template_bytes = None if template_content is None else template_content[0]
        template_exec = None if template_content is None else template_content[1]
        if path in pinned_manifest['files'] or path in pinned_manifest['parts']:
            if template_content is None:
                path_failed = True
            else:
                expected_bytes, _changed, error = shared_copies.synced_path(
                    pinned_manifest, path, old_bytes, template_bytes, exceptions)
                if error is not None:
                    path_failed = True
                else:
                    if path in pinned_manifest['files']:
                        expected_exec = old_exec if path in exceptions else template_exec
                    else:
                        expected_exec = old_exec if old is not None else False
                    if expected_bytes is None:
                        matches = new is None
                    elif new is None:
                        matches = False
                    else:
                        matches = new[0] == expected_bytes and new[1] == expected_exec
                    if not matches:
                        path_failed = True
        else:
            if old_bytes is None:
                matches = new is None
            elif new is None:
                matches = False
            else:
                matches = new[0] == old_bytes and new[1] == old_exec
            if not matches:
                path_failed = True
        if path_failed:
            findings.append((path, "differs from the release's copy"))
            failed = True
    return findings, failed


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


def repository_is_ours(owner, name, judging, template, own_organizations=()):
    """True when repository owner/name is ours for the judging organization."""
    if any(owner.lower() == org.lower() for org in own_organizations):
        return True
    return organization.owns(owner, name, judging, template)


def on_default_branch(reader, repository, sha):
    default = reader.github(f'/repos/{repository}')['default_branch']
    return reader.github(f'/repos/{repository}/compare/{sha}...{default}')['status'] in (
        'ahead', 'identical')


def check_crate(reader, name, version, owners, judging, template, own_organizations=()):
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
    publisher_owner, _, publisher_name = repository.partition('/')
    if not publisher_name or not repository_is_ours(
            publisher_owner, publisher_name, judging, template, own_organizations):
        return False, f'published from {repository}, not one of our organizations'
    run = reader.github(f'/repos/{repository}/actions/runs/{run_id}')
    if run.get('path') != RELEASE_CALLER:
        return False, f'published by {run.get("path")}, not {RELEASE_CALLER}'
    if run.get('head_sha') != sha:
        return False, f'run {run_id} ran at {run.get("head_sha")}, not {sha}'
    release_workflow = f"{template['repository']}/.github/workflows/release.yml@".lower()
    if not any((w.get('path') or '').lower().startswith(release_workflow)
               for w in run.get('referenced_workflows') or []):
        return False, f'run {run_id} did not call our release workflow'
    if not on_default_branch(reader, repository, sha):
        return False, f"published from {sha}, which is not on {repository}'s default branch"
    return True, f'owners {", ".join(logins)}; published by {repository} run {run_id} at {sha}'


GIT_SOURCE = re.compile(
    r'^git\+https://github\.com/([^/]+)/([^/?#]+?)(?:\.git)?(?:\?[^#]*)?#([0-9a-f]{40})$')


def check_git_source(reader, source, judging, template, own_organizations=()):
    m = GIT_SOURCE.match(source)
    if not m:
        return False, f'git source {source} is not a GitHub commit'
    owner, repo, sha = m.groups()
    if not repository_is_ours(owner, repo, judging, template, own_organizations):
        return False, f'git source in {owner}/{repo}, not one of our organizations'
    if not on_default_branch(reader, f'{owner}/{repo}', sha):
        return False, f"commit {sha} is not on {owner}/{repo}'s default branch"
    return True, f"commit {sha} on {owner}/{repo}'s default branch"


def check_workflow_reference(reader, reference, judging, template, own_organizations=()):
    if reference.startswith('docker://') or '@' not in reference:
        return False, 'not a repository reference'
    target, ref = reference.rsplit('@', 1)
    parts = target.split('/')
    if len(parts) < 2:
        return False, 'not a repository reference'
    owner, repo = parts[0], parts[1]
    if not repository_is_ours(owner, repo, judging, template, own_organizations):
        return False, 'third-party action or workflow'
    if not re.fullmatch(r'[0-9a-f]{40}', ref):
        return False, f'ref {ref} is not a commit SHA'
    if not on_default_branch(reader, f'{owner}/{repo}', ref):
        return False, f"commit {ref} is not on {owner}/{repo}'s default branch"
    return True, f"commit {ref} on {owner}/{repo}'s default branch"


def judge_references(reader, repository, pull_request, path, judging, template,
                     own_organizations=()):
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
            ours, text = check_workflow_reference(reader, reference, judging, template,
                                                  own_organizations)
        except ReadError as e:
            ours, text = False, f'could not read its provenance: {e}'
        except (KeyError, TypeError, AttributeError) as e:
            ours, text = False, f'could not read its provenance: unexpected answer shape: {e!r}'
        judged.append((reference, ours, text))
    return judged


def is_workflow(path):
    return matches_any(path, ('.github/workflows/*.yml', '.github/workflows/*.yaml'))


def check_own_app(reader, repository, pull_request, bot_paths, apps, judging, template, manifest,
                  own_organizations=()):
    findings = []
    failed = False
    if not bot_paths:
        failed = True
        findings.append(('paths', 'this repository lists no paths its own apps may change'))
    for n, (author, committer, _verified) in enumerate(pull_request['commits'], 1):
        if author not in apps:
            failed = True
            findings.append((f'commit {n}', f'authored by {author}, not by our app'))
        elif committer not in apps:
            failed = True
            findings.append((f'commit {n}', f'committed by {committer}, not by our app'))
    shared_paths = shared_copy_paths(manifest)
    inside = []
    shared_changed = []
    for path in pull_request['files']:
        if matches_any(path, bot_paths):
            inside.append(path)
        elif path in shared_paths:
            shared_changed.append(path)
        else:
            failed = True
            findings.append((path, 'outside the paths this repository lets its own apps change'))
    shared_changed = list(dict.fromkeys(shared_changed))
    references = []
    for path in inside:
        if is_workflow(path):
            for subject, ours, text in judge_references(reader, repository, pull_request, path,
                                                        judging, template, own_organizations):
                references.append((subject, text))
                if not ours:
                    failed = True
                    findings.append((subject, text))
    shared_findings, shared_failed = check_shared_copies(
        reader, repository, pull_request, shared_changed, manifest, template)
    findings.extend(shared_findings)
    if shared_failed:
        failed = True
    if failed:
        return 'leave', findings
    findings = ([(path, 'within the bot paths') for path in inside]
                + [(path, 'within the shared copies') for path in shared_changed] + references)
    return 'arm', findings


def check_dependabot(reader, repository, pull_request, owners, judging, template, apps, manifest,
                     own_organizations=()):
    findings = []
    failed = False
    ours_count = 0
    judged = 0
    shared_paths = shared_copy_paths(manifest)
    has_app_commit = False
    for n, (author, committer, verified) in enumerate(pull_request['commits'], 1):
        if author == DEPENDABOT:
            if committer != 'web-flow':
                failed = True
                findings.append((f'commit {n}',
                                 f'committed by {committer}, not by GitHub for Dependabot'))
            elif not verified:
                failed = True
                findings.append((f'commit {n}', 'not signed by GitHub'))
        elif author not in apps:
            failed = True
            findings.append((f'commit {n}', f'authored by {author}'))
        elif committer not in apps:
            failed = True
            findings.append((f'commit {n}', f'committed by {committer}, not by our app'))
        else:
            has_app_commit = True
    files = list(dict.fromkeys(pull_request['files']))
    for path in files:
        if matches_any(path, DEPENDABOT_PATHS):
            continue
        if has_app_commit and path in shared_paths:
            continue
        failed = True
        findings.append((path, 'Dependabot does not change this file'))
    shared_changed = [path for path in files if path in shared_paths]
    if has_app_commit:
        for path in files:
            if path.split('/')[-1] in ('Cargo.toml', 'Cargo.lock'):
                failed = True
                findings.append((path, 'an app commit changes a dependency file'))
        moved_by_path = {}
        for path in files:
            if not is_workflow(path):
                continue
            old = read_file(reader, repository, path, pull_request['merge_base_sha'])
            new = read_file(reader, repository, path, pull_request['head_sha'])
            pairs = shared_copies.pin_line_changed(old, new, template['repository'])
            if pairs is None:
                failed = True
                findings.append((path, 'a workflow changed beyond a template pin line'))
            else:
                moved_by_path[path] = pairs
        moved_any = any(moved_by_path.values())
        if moved_any or shared_changed:
            pin_sha, pin_error = head_template_pin(reader, repository, pull_request, template)
            if pin_error is not None:
                failed = True
                findings.append(pin_error)
            for path, pairs in moved_by_path.items():
                for old_value, new_value in pairs:
                    old_parsed = shared_copies.parse_template_pin(old_value, template['repository'])
                    new_parsed = shared_copies.parse_template_pin(new_value, template['repository'])
                    if (pin_error is not None or old_parsed is None or new_parsed is None
                            or new_parsed[1] != pin_sha):
                        failed = True
                        findings.append((path, 'a moved pin names another template release'))
                    if old_parsed is not None and new_parsed is not None:
                        compare = reader.github(
                            f"/repos/{template['repository']}/compare/"
                            f'{old_parsed[1]}...{new_parsed[1]}')
                        if (not isinstance(compare, dict)
                                or not isinstance(compare.get('status'), str)):
                            raise ReadError(
                                f"{template['repository']}: unexpected compare answer")
                        if compare['status'] != 'ahead':
                            failed = True
                            findings.append((path, 'a moved pin is not ahead of the old pin'))
            if shared_changed:
                if pin_error is None:
                    shared_findings, shared_failed = check_shared_copies(
                        reader, repository, pull_request, shared_changed, manifest, template)
                    findings.extend(shared_findings)
                    if shared_failed:
                        failed = True
                else:
                    for path in shared_changed:
                        failed = True
                        findings.append((path, "differs from the release's copy"))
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
                            ours, text = check_crate(reader, name, version, owners, judging,
                                                     template, own_organizations)
                        elif source.startswith('git+'):
                            ours, text = check_git_source(reader, source, judging, template,
                                                          own_organizations)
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
            for subject, ours, text in judge_references(reader, repository, pull_request, path,
                                                        judging, template, own_organizations):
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


def classify(reader, repository, pull_request, bot_paths, facts, template):
    """(verdict, findings), findings a list of (subject, text)."""
    manifest = local_manifest()
    judging = repository.split('/', 1)[0]
    apps = {facts['app_slug'] + '[bot]'}
    owners = facts['crates_io_owners']
    own_organizations = facts.get('own_organizations', ())
    notice = organization.mismatch_notice('bot_pull_request', judging, template)
    if notice:
        print(notice, file=sys.stderr)
    author = pull_request['author']
    if author == DEPENDABOT:
        return check_dependabot(reader, repository, pull_request, owners, judging, template,
                                apps, manifest, own_organizations)
    if author in apps:
        return check_own_app(reader, repository, pull_request, bot_paths, apps, judging, template,
                             manifest, own_organizations)
    return 'leave', [('author', f'{author} is not a bot of ours')]


def state_word(armed, queue_position=None):
    """`armed`, `queued` or `unarmed`, the one word a caller acts on."""
    if queue_position is not None:
        return 'queued'
    return 'armed' if armed else 'unarmed'


def state_phrase(armed, queue_position=None):
    """The words for a state, the two named apart: `armed`, `queued at position N`, `not armed`."""
    if queue_position is not None:
        return f'queued at position {queue_position}'
    return 'armed' if armed else 'not armed'


def decide(verdict, head, author, labels, armed, event_head='', sender='', queue_position=None,
           apps=None, withhold=False):
    """(action, reason): what the arm workflow does with a verdict; the first rule that matches wins.

    ARMED is auto-merge set. QUEUE_POSITION is the pull request's place in the merge queue, or None.
    Either one means the pull request is already on its way to a merge, so neither is armed again.
    APPS are the trusted `{slug}[bot]` logins, which main_decide takes from the app_slug fact; a
    direct caller that omits them gets none.
    WITHHOLD withholds an `arm` verdict: armed or queued gets `disarm`, otherwise `none`, with no
    label and no comment, and the verdict line stays `arm`.
    """
    if apps is None:
        apps = frozenset()
    state = state_phrase(armed, queue_position)
    holds = armed or queue_position is not None
    if event_head and event_head != head:
        return 'none', f"the head is {head}, not this push's {event_head}; the run for that push decides"
    if author != DEPENDABOT and author not in apps:
        return 'none', f'{author} is not a bot this workflow arms'
    why = ''
    if sender and sender != author and not (author == DEPENDABOT and sender in apps):
        verdict = 'review' if author == DEPENDABOT else 'leave'
        event = 'push' if author == DEPENDABOT else 'event'  # Dependabot's sender is only ever a push's
        why = f'the {event} was sent by {sender}, not {author}'
    if verdict == 'arm' and withhold:
        return ('disarm' if holds else 'none'), why or (
            'the caller withheld arming: the update needs its evidence')
    if verdict == 'arm' and REVIEW_LABEL in labels:
        if holds:
            return 'disarm', why or (
                f'{REVIEW_LABEL} is on: a pull request that is {state} waits for the dependency '
                f'review')
        return 'none', why or (
            f'{REVIEW_LABEL} is on: the dependency review arms it, or a person does')
    if verdict == 'arm' and queue_position is not None:
        return 'none', why or (f'the pull request is {state}, and the queue carries it; arming it '
                              f'again would take it out of the queue')
    if verdict == 'arm':
        return 'arm', why or 'every change is ours'
    if verdict == 'review':
        return 'review', why or 'a change needs a dependency review'
    if holds:
        return 'disarm', why or f'this head is not ours to arm, and it is {state}'
    return 'none', why or f'this head is not ours to arm, and it is {state}'


def parse_bot_paths(text):
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith('#')]


def write_outputs(path, verdict, head_sha):
    """Append the verdict and the commit judged to a GitHub output file."""
    with open(path, 'a') as f:
        f.write(f'verdict={verdict}\nhead_sha={head_sha}\n')


def queue_entry_in(answer):
    """The `mergeQueueEntry` of a GraphQL answer, with or without its `data` wrapper, or None."""
    node = answer
    for key in ('data', 'repository', 'pullRequest'):
        if not isinstance(node, dict) or key not in node:
            break
        node = node[key]
    if not isinstance(node, dict):
        raise ValueError('the merge queue answer holds no pull request')
    entry = node.get('mergeQueueEntry')
    if entry is None:
        return None
    if not isinstance(entry, dict) or 'position' not in entry:
        raise ValueError('the merge queue entry has no position')
    try:
        int(entry['position'])
    except (TypeError, ValueError):
        raise ValueError('the merge queue entry has a position that is not a number') from None
    return entry


def read_queue_file(path):
    """The queue entry in the GraphQL answer at PATH, or None; a file that is absent reads as None."""
    if not path:
        return None
    try:
        with open(path) as f:
            return queue_entry_in(json.load(f))
    except (OSError, ValueError) as e:
        raise ReadError(f'{path}: {e!r}')


def read_decision_input(path, queue_path=''):
    """(author, labels, armed, queue position) from the pull request answer, and the queue answer.

    ARMED is auto-merge set. The queue position is the pull request's place in the merge queue, or
    None: GitHub clears auto-merge when it enqueues one, so the second read is what keeps a queued
    pull request from reading as unarmed.
    """
    try:
        with open(path) as f:
            answer = json.load(f)
        author = answer['user']['login']
        labels = [label['name'] for label in answer['labels']]
        armed = answer['auto_merge'] is not None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ReadError(f'{path}: {e!r}')
    entry = read_queue_file(queue_path)
    return author, labels, armed, None if entry is None else int(entry['position'])


def main_decide(argv, environ=None):
    environ = os.environ if environ is None else environ
    options = {}
    rest = argv[2:]
    names = ('--verdict', '--head', '--pull-request-json', '--merge-queue-json', '--event-head',
             '--sender', '--github-output', '--settings', '--withhold')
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
    withhold_text = options.get('--withhold', 'false')
    if withhold_text not in ('true', 'false'):
        print(__doc__, file=sys.stderr)
        return 2
    withhold = withhold_text == 'true'
    settings_path = options.get('--settings', organization.SETTINGS)
    try:
        settings = organization.read_settings(settings_path)
        organization.template_from(settings, settings_path)
    except organization.OrganizationError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 2
    try:
        org = organization_variables.org_from(environ, settings=settings,
                                              settings_path=settings_path)
        facts = organization_variables.resolve(
            org, keys=('app_slug',), settings=settings,
            settings_path=settings_path, environ=environ).facts
    except organization_variables.VariableError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 2
    apps = {facts['app_slug'] + '[bot]'}
    try:
        author, labels, armed, queue_position = read_decision_input(
            options['--pull-request-json'], options.get('--merge-queue-json', ''))
    except ReadError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 1
    action, reason = decide(options['--verdict'], options['--head'], author, labels, armed,
                            options.get('--event-head', ''), options.get('--sender', ''),
                            queue_position, apps, withhold)
    if '\n' in reason:
        print('bot_pull_request: the reason holds a newline', file=sys.stderr)
        return 1
    print(f'action: {action}')
    print(f'reason: {reason}')
    if '--github-output' in options:
        with open(options['--github-output'], 'a') as f:
            f.write(f'action={action}\nreason={reason}\n')
    return 0


def merge_queue_key(repository, number):
    """The key a replaced reader answers a queue read at; one answer per pull request."""
    return f'/graphql/{repository}/{number}'


def read_queue_entry(reader, repository, number):
    """(position, state) of the pull request's merge queue entry, or None when it has none."""
    owner, _, name = repository.partition('/')
    key = merge_queue_key(repository, number)
    answer = reader.graphql(key, MERGE_QUEUE_QUERY,
                            {'owner': owner, 'name': name, 'number': int(number)})
    try:
        entry = queue_entry_in(answer)
    except ValueError as e:
        raise ReadError(f'{repository}#{number}: {e}') from None
    return None if entry is None else (int(entry['position']), str(entry.get('state') or ''))


def read_state(reader, repository, number):
    """(armed, queue entry or None): auto-merge set, or the pull request's place in the queue."""
    pull = reader.github(f'/repos/{repository}/pulls/{number}')
    try:
        armed = pull['auto_merge'] is not None
    except (KeyError, TypeError):
        raise ReadError(f'{repository}#{number}: the pull request has no auto_merge field') \
            from None
    return armed, read_queue_entry(reader, repository, number)


def main_state(argv, environ=None):
    environ = os.environ if environ is None else environ
    options = {}
    rest = argv[2:]
    names = ('--repository', '--pull-request', '--github-output')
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
        print('GH_TOKEN is empty: state reads the pull request through the GitHub API',
              file=sys.stderr)
        return 2
    try:
        armed, entry = read_state(HttpReader(token), repository, int(number))
    except ReadError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 1
    position = None if entry is None else entry[0]
    print(f'state: {state_word(armed, position)}')
    if entry is not None:
        print(f'queue: position {entry[0]}, state {entry[1]}')
    if '--github-output' in options:
        with open(options['--github-output'], 'a') as f:
            f.write(f'state={state_word(armed, position)}\n')
            f.write(f'queue_position={"" if position is None else position}\n')
    return 0


def main(argv, environ=None):
    environ = os.environ if environ is None else environ
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) >= 2 and argv[1] == 'decide':
        return main_decide(argv, environ)
    if len(argv) >= 2 and argv[1] == 'state':
        return main_state(argv, environ)
    if len(argv) < 2 or argv[1] != 'classify':
        print(__doc__, file=sys.stderr)
        return 2
    options = {}
    rest = argv[2:]
    names = ('--repository', '--pull-request', '--bot-paths', '--github-output', '--settings')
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
    settings_path = options.get('--settings', organization.SETTINGS)
    try:
        settings = organization.read_settings(settings_path)
        template = organization.template_from(settings, settings_path)
    except organization.OrganizationError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 2
    try:
        org = organization_variables.org_from(
            environ, explicit_owner=repository.split('/', 1)[0], settings=settings,
            settings_path=settings_path)
        facts = organization_variables.resolve(
            org, keys=('app_slug', 'crates_io_owners', 'own_organizations'), settings=settings,
            settings_path=settings_path, environ=environ).facts
    except organization_variables.VariableError as e:
        print(f'bot_pull_request: {e}', file=sys.stderr)
        return 2
    reader = HttpReader(token, template['repository'])
    try:
        pull_request = read_pull_request(reader, repository, int(number))
        verdict, findings = classify(reader, repository, pull_request,
                                     parse_bot_paths(options.get('--bot-paths', '')),
                                     facts, template)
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

    def graphql(self, key, query, variables):
        """A GraphQL answer, keyed like a path: one per pull request the selftest reads."""
        return self._answer(self.github_answers, key)

    def crates_io(self, path):
        return self._answer(self.crates_io_answers, path)


def selftest():
    import copy
    import tempfile

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, '..', 'fixtures', 'bot-pull-request',
                           'cargo-semver-checks-0.52.0.json')) as f:
        capture = json.load(f)

    repo = 'partsfoundry/crate-workflows-test'
    workflows = 'partsfoundry/crate-workflows'
    settings = organization.read_settings()
    template = organization.template_from(settings)
    facts = organization_variables.resolve(
        'partsfoundry', keys=('app_slug', 'crates_io_owners', 'own_organizations'),
        settings=settings, environ={}).facts
    apps = {facts['app_slug'] + '[bot]'}
    release_workflow = f"{template['repository']}/.github/workflows/release.yml@"
    base_sha, merge_base, head = 'a' * 40, 'b' * 40, 'c' * 40
    published, caller_pin = 'd' * 40, 'e' * 40
    pin_old, pin_new = '1' * 40, '2' * 40
    ours_owners = list(facts['crates_io_owners'])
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

    def bot_paths_values(text):
        """Each `bot-paths:` value in a workflow's text as (job, paths), the job the key sits
        under and the paths read as parse_bot_paths reads the input."""
        values = []
        job = None
        lines = text.splitlines()
        for i, line in enumerate(lines):
            named = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
            if named:
                job = named.group(1)
            key = re.match(r'^(\s*)bot-paths:\s*(.*)$', line)
            if not key:
                continue
            indent, value = len(key.group(1)), key.group(2).strip()
            if value in ('|', '|-'):
                block = []
                for following in lines[i + 1:]:
                    if following.strip() and len(following) - len(following.lstrip()) <= indent:
                        break
                    block.append(following)
                values.append((job, parse_bot_paths('\n'.join(block))))
            elif value[:1] in ('|', '>', '&', '*', '!', '"', "'"):
                fail('bot_paths_values', f'a bot-paths value this reader does not take: {line!r}')
            else:
                values.append((job, parse_bot_paths(value)))
        return values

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
            'referenced_workflows': [{'path': release_workflow + caller_pin}]}
        c = {f'/crates/{name}/owners': {'users': [{'login': x} for x in logins]},
             f'/crates/{name}/{version}': version_answer or {'version': {'trustpub_data': {
                 'provider': 'github', 'repository': repo, 'run_id': '7', 'sha': published}}}}
        return g, c

    workspace = ('example', '0.1.0', None, None)
    old_lock = lock(workspace, ('ours', '0.1.0', registry, 'aa'))
    new_lock = lock(workspace, ('ours', '0.2.0', registry, 'bb'))
    cases = []

    def case(label, verdict, text, github, crates=None, bot_paths=(), facts=None):
        cases.append((label, verdict, text, github, crates or {}, list(bot_paths), facts))

    def dependabot_case(label, verdict, text, commits=None, files=('Cargo.lock',), old=old_lock,
                        new=new_lock, contents=None, mutate=None, crate_args=None, facts=None):
        g, c = crate(**(crate_args or {}))
        g.update(world(DEPENDABOT, commits or [dependabot], list(files),
                       contents if contents is not None else [('Cargo.lock', old, new)]))
        if mutate:
            mutate(g, c)
        case(label, verdict, text, g, c, facts=facts)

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
    case('our app, the smelter writes and commits', 'leave',
         'committed by nife-smelter[bot], not by our app',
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
         world('partsfoundry-smelter[bot]', [('partsfoundry-smelter[bot]', 'calef', True)],
               ['CHANGELOG.md']),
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

    # This repository's own caller: its bot paths, read from the file, judge the weekly fold.
    root = os.path.join(here, '..')
    with open(os.path.join(root, '.github', 'workflows', 'arm-this-repository.yml')) as f:
        caller_values = bot_paths_values(f.read())
    if len(caller_values) != 1:
        fail("the caller's bot-paths", f'expected one value, got {caller_values}')
    fold_paths = caller_values[0][1]
    with open(os.path.join(root, '.github', 'workflows', 'selftest.yml')) as f:
        selftest_jobs = dict(bot_paths_values(f.read()))
    for job in ('arm-fold', 'arm-fold-archive'):
        if selftest_jobs.get(job) != fold_paths:
            fail("the selftest's fold dry runs",
                 f"selftest.yml's {job} should carry the caller's bot-paths {fold_paths}; "
                 f'it carries {selftest_jobs.get(job)}')
    fold = ['CHANGELOG.md', 'changelog.d/371-loom-record-replay.md',
            'changelog.d/372-plain-diff-weakening.md']
    archiving = ['CHANGELOG-archive.md', 'CHANGELOG.md', 'changelog.d/+engine-growth.md',
                 'changelog.d/174-neutral-secrets.md']
    case("the caller's paths, a fold that deletes fragments", 'arm',
         'changelog.d/372-plain-diff-weakening.md: within the bot paths',
         world('partsfoundry-smelter[bot]', [smelter], fold), bot_paths=fold_paths)
    case("the caller's paths, a fold that archives", 'arm', 'CHANGELOG-archive.md: within the bot paths',
         world('partsfoundry-smelter[bot]', [smelter], archiving), bot_paths=fold_paths)
    for outside in ('helpers/changelog_fold.py', 'changelog.d/README.md', 'changelog.d/0371-zero.md',
                    'changelog.d/old/371-nested.md', 'changelog.d/371-text.txt', '.kani-version',
                    '.github/workflows/arm-this-repository.yml', 'CHANGELOG-v15-and-earlier.md'):
        case(f"the caller's paths, a fold that also changes {outside}", 'leave',
             f'{outside}: outside the paths',
             world('partsfoundry-smelter[bot]', [smelter], fold + [outside]), bot_paths=fold_paths)
    case("the caller's paths, a fold with a commit by calef", 'leave', 'authored by calef, not by our app',
         world('partsfoundry-smelter[bot]', [smelter, ('calef', 'calef', True)], fold),
         bot_paths=fold_paths)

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
    dependabot_case('Dependabot, an extra owner from the variable', 'arm',
                    f'published by {repo} run 7',
                    crate_args={'logins': ours_owners + ['extra']},
                    facts=dict(facts, crates_io_owners=tuple(ours_owners + ['extra'])))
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

    def git_mutate(owner, name):
        def mutate(g, c):
            on_main(g, f'{owner}/{name}', git_sha)
        return mutate

    for owner, name, verdict, text in (
            ('partsfoundry', 'crate-workflows-test', 'arm',
             "on partsfoundry/crate-workflows-test's default branch"),
            ('someone', 'example', 'review', 'not one of our organizations')):
        dependabot_case(f'Dependabot, a git source in {owner}/{name}', verdict, text,
                        old=lock(workspace),
                        new=lock(workspace, ('lib', '1.0.0', f'git+https://github.com/{owner}/{name}#{git_sha}', None)),
                        mutate=git_mutate(owner, name))
    dependabot_case('Dependabot, a git source in nifeos/moho_abi', 'arm',
                    "on nifeos/moho_abi's default branch",
                    old=lock(workspace),
                    new=lock(workspace, ('moho_abi', '0.1.0',
                                        f'git+https://github.com/nifeos/moho_abi#{git_sha}', None)),
                    mutate=lambda g, c: on_main(g, 'nifeos/moho_abi', git_sha))

    checked = 0
    # A repository in another judging organization's own organization is ours there, and a
    # personal account is not.
    nife_repo = 'nifeos/nife'
    nife_sha = '8' * 40

    def nife_git_world(owner, name):
        g = {}
        pull = f'/repos/{nife_repo}/pulls/1'
        g[pull] = {'user': {'login': DEPENDABOT}, 'head': {'sha': head},
                   'base': {'sha': base_sha}, 'commits': 1, 'changed_files': 1}
        g[f'/repos/{nife_repo}/compare/{base_sha}...{head}'] = {
            'merge_base_commit': {'sha': merge_base}}
        g[f'{pull}/commits?per_page=100&page=1'] = [commit_entry(*dependabot)]
        g[f'{pull}/files?per_page=100&page=1'] = [{'filename': 'Cargo.lock'}]
        g[f'/repos/{nife_repo}/contents/Cargo.lock?ref={merge_base}'] = lock(workspace)
        g[f'/repos/{nife_repo}/contents/Cargo.lock?ref={head}'] = lock(
            workspace, ('lib', '1.0.0',
                        f'git+https://github.com/{owner}/{name}#{nife_sha}', None))
        on_main(g, f'{owner}/{name}', nife_sha)
        return g

    for owner, name, own_organizations, verdict, text in (
            ('partsfoundry', 'crate-workflows-test', ('nifeos', 'partsfoundry'), 'arm',
             f"commit {nife_sha} on partsfoundry/crate-workflows-test's default branch"),
            ('partsfoundry', 'crate-workflows-test', ('nifeos',), 'review',
             'not one of our organizations'),
            ('calef', 'example', ('nifeos', 'partsfoundry'), 'review',
             'not one of our organizations')):
        reader = FixtureReader(nife_git_world(owner, name), {})
        try:
            pull_request = read_pull_request(reader, nife_repo, 1)
            case_facts = dict(facts, own_organizations=own_organizations)
            with contextlib.redirect_stderr(io.StringIO()):
                got_verdict, findings = classify(
                    reader, nife_repo, pull_request, [], case_facts, template)
        except ReadError as e:
            fail('own organizations git source', f'unexpected ReadError: {e}')
        if got_verdict != verdict or not any(text in f'{s}: {t}' for s, t in findings):
            fail('own organizations git source',
                 f'expected {verdict} with {text!r}, got {got_verdict}: {findings}')
        checked += 1

    # Workflow references judged for nifeos/nife count a partsfoundry repository as ours, and
    # treat it as third-party when only nifeos is an own organization.
    nife_ref_sha = '7' * 40
    nife_reference = f'partsfoundry/crate-workflows-test/.github/workflows/check.yml@{nife_ref_sha}'

    def nife_workflow_world(author, commits):
        g = {}
        pull = f'/repos/{nife_repo}/pulls/1'
        g[pull] = {'user': {'login': author}, 'head': {'sha': head}, 'base': {'sha': base_sha},
                   'commits': len(commits), 'changed_files': 1}
        g[f'/repos/{nife_repo}/compare/{base_sha}...{head}'] = {
            'merge_base_commit': {'sha': merge_base}}
        g[f'{pull}/commits?per_page=100&page=1'] = [commit_entry(*c) for c in commits]
        g[f'{pull}/files?per_page=100&page=1'] = [{'filename': workflow_path}]
        g[f'/repos/{nife_repo}/contents/{workflow_path}?ref={merge_base}'] = workflow_text(
            f'taiki-e/install-action@{pin_old}')
        g[f'/repos/{nife_repo}/contents/{workflow_path}?ref={head}'] = workflow_text(
            nife_reference)
        on_main(g, 'partsfoundry/crate-workflows-test', nife_ref_sha)
        return g

    nife_reference_text = (
        f"commit {nife_ref_sha} on partsfoundry/crate-workflows-test's default branch")
    for label, author, commits, bot_paths, own_organizations, verdict, text in (
            ('nife Dependabot, a workflow pin to partsfoundry', DEPENDABOT, [dependabot], [],
             ('nifeos', 'partsfoundry'), 'arm', nife_reference_text),
            ('nife Dependabot, third-party with only nifeos', DEPENDABOT, [dependabot], [],
             ('nifeos',), 'review', 'third-party action or workflow'),
            ('nife own app, a workflow pin to partsfoundry', smelter[0], [smelter],
             ['.github/workflows/*.yml'], ('nifeos', 'partsfoundry'), 'arm',
             nife_reference_text),
            ('nife own app, third-party with only nifeos', smelter[0], [smelter],
             ['.github/workflows/*.yml'], ('nifeos',), 'leave',
             'third-party action or workflow')):
        reader = FixtureReader(nife_workflow_world(author, commits), {})
        try:
            pull_request = read_pull_request(reader, nife_repo, 1)
            case_facts = dict(facts, own_organizations=own_organizations)
            with contextlib.redirect_stderr(io.StringIO()):
                got_verdict, findings = classify(
                    reader, nife_repo, pull_request, bot_paths, case_facts, template)
        except ReadError as e:
            fail(label, f'unexpected ReadError: {e}')
        if got_verdict != verdict or not any(text in f'{s}: {t}' for s, t in findings):
            fail(label, f'expected {verdict} with {text!r}, got {got_verdict}: {findings}')
        checked += 1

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

    # Shared copies: the content rule for an app commit on Dependabot's pull request and for our
    # app's own shared-copy change.
    def contents(data):
        if isinstance(data, str):
            data = data.encode('utf-8')
        return {'type': 'file', 'encoding': 'base64',
                'content': base64.b64encode(data).decode('ascii')}

    def tree(entries):
        items = list(entries.items()) if isinstance(entries, dict) else list(entries)
        return {'tree': [{'path': path, 'mode': mode, 'type': 'blob'}
                         for path, mode in items],
                'truncated': False}

    def add_tree(g, repository, sha, entries):
        g[f'/repos/{repository}/git/trees/{sha}?recursive=1'] = tree(entries)

    shared_path = '.githooks/pre-commit'
    shared_bytes = b'#!/bin/sh\necho shared\n'
    shared_template_manifest = 'files = [".githooks/pre-commit"]\n'

    def pin_text(sha, tag='v39', workflow='check.yml'):
        return f'{workflows}/.github/workflows/{workflow}@{sha} # {tag}'

    def pin_workflow(*values, extra=''):
        return 'jobs:\n' + ''.join(
            f'  j{i}:\n    uses: {value}\n' for i, value in enumerate(values)) + extra

    def add_template_shared(g, pin=pin_new, template_bytes=shared_bytes,
                            template_mode='100755', manifest_text=None,
                            template_repo=workflows):
        if manifest_text is None:
            manifest_text = shared_template_manifest
        g[f'/repos/{template_repo}/contents/shared-copies.toml?ref={pin}'] = contents(manifest_text)
        g[f'/repos/{template_repo}/contents/scaffold/{shared_path}?ref={pin}'] = contents(
            template_bytes)
        add_tree(g, template_repo, pin, {f'scaffold/{shared_path}': template_mode})

    def shared_world(author, commits, files, old_bytes=shared_bytes, head_bytes=shared_bytes,
                     old_mode='100755', head_mode='100755', template_bytes=shared_bytes,
                     template_mode='100755', old_workflow=None, new_workflow=None,
                     callers=None, main_status='ahead', pin=pin_new, caller_name='ci.yml',
                     caller_text=None, manifest_text=None, tag='v40'):
        if old_workflow is None:
            old_workflow = pin_workflow(pin_text(pin_old, 'v39'))
        if new_workflow is None:
            new_workflow = pin_workflow(pin_text(pin, 'v40'))
        if caller_text is None:
            caller_text = new_workflow
        contents_pairs = [(shared_path, contents(old_bytes), contents(head_bytes))]
        if workflow_path in files:
            contents_pairs.append((workflow_path, old_workflow, new_workflow))
        g = world(author, commits, files, contents_pairs)
        add_template_shared(g, pin=pin, template_bytes=template_bytes,
                            template_mode=template_mode, manifest_text=manifest_text)
        add_tree(g, repo, merge_base, {shared_path: old_mode})
        add_tree(g, repo, head, {shared_path: head_mode})
        g[f'/repos/{repo}/contents/.github/shared-copy-exceptions?ref={head}'] = NOT_FOUND
        if callers is None:
            callers = [{'type': 'file', 'name': caller_name}]
        g[f'/repos/{repo}/contents/.github/workflows?ref={head}'] = callers
        if caller_name:
            g[contents_key(f'.github/workflows/{caller_name}', head)] = caller_text
        g[f'/repos/{workflows}/git/ref/tags/{tag}'] = {
            'object': {'type': 'commit', 'sha': pin}}
        g[f'/repos/{workflows}/compare/{pin_old}...{pin_new}'] = {'status': 'ahead'}
        on_main(g, workflows, pin, main_status)
        return g

    case('Dependabot, a true sync app commit', 'arm', default_branch_text,
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path]))
    tag_mismatch_world = shared_world(DEPENDABOT, [dependabot, smelter],
                                      [workflow_path, shared_path])
    tag_mismatch_world[f'/repos/{workflows}/git/ref/tags/v40'] = {
        'object': {'type': 'commit', 'sha': pin_old}}
    case('Dependabot, a tag that names another commit', 'review',
         'the pinned tag does not name the pinned commit', tag_mismatch_world)
    backward_world = shared_world(
        DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
        old_workflow=pin_workflow(pin_text(pin_new, 'v40')),
        new_workflow=pin_workflow(pin_text(pin_old, 'v41')),
        pin=pin_old, tag='v41')
    backward_world[f'/repos/{workflows}/compare/{pin_new}...{pin_old}'] = {'status': 'behind'}
    case('Dependabot, a pin that moves backward', 'review',
         'a moved pin is not ahead of the old pin', backward_world)
    case('Dependabot commits only, changing a shared copy', 'review',
         'Dependabot does not change this file',
         shared_world(DEPENDABOT, [dependabot], [workflow_path, shared_path]))
    forged_world = shared_world(DEPENDABOT, [dependabot, smelter],
                                [workflow_path, shared_path], head_bytes=b'forged\n')
    case('Dependabot, a forged app commit', 'review', "differs from the release's copy",
         forged_world)
    case('Dependabot, the wrong executable bit', 'review', "differs from the release's copy",
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
                      template_mode='100755', head_mode='100644'))
    case('Dependabot, the wrong executable bit the other way', 'review',
         "differs from the release's copy",
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
                      template_mode='100644', head_mode='100755'))
    case('Dependabot, a symbolic link shared copy', 'review',
         "differs from the release's copy",
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
                      head_mode='120000'))
    case('Dependabot, a symbolic link template source', 'review',
         "differs from the release's copy",
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
                      template_mode='120000'))
    case('Dependabot, an app commit changing a workflow beyond a pin line', 'review',
         'a workflow changed beyond a template pin line',
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path],
                      old_workflow=pin_workflow(pin_text(pin_old, 'v39')),
                      new_workflow=pin_workflow(pin_text(pin_new, 'v40'),
                                                extra='  extra:\n    run: echo hi\n')))
    case('Dependabot, a moved pin changing one workflow for another', 'review',
         'a workflow changed beyond a template pin line',
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path],
                      old_workflow=pin_workflow(pin_text(pin_old, 'v1', workflow='arm.yml')),
                      new_workflow=pin_workflow(pin_text(pin_new, 'v2', workflow='weekly.yml'))))
    dependabot_case('Dependabot, an app commit changing Cargo.lock', 'review',
                    'an app commit changes a dependency file',
                    commits=[dependabot, smelter])
    case('Dependabot, a pinned commit off the template main', 'review',
         "not on the template's default branch",
         shared_world(DEPENDABOT, [dependabot, smelter], [workflow_path, shared_path],
                      main_status='diverged'))
    case('Dependabot, a shared copy with no caller pin', 'review',
         'do not name one template release',
         shared_world(DEPENDABOT, [dependabot, smelter], [shared_path], callers=[]))
    two_pin_world = shared_world(
        DEPENDABOT, [dependabot, smelter], [shared_path],
        callers=[{'type': 'file', 'name': 'ci.yml'},
                 {'type': 'file', 'name': 'other.yml'}])
    two_pin_world[contents_key('.github/workflows/ci.yml', head)] = pin_workflow(
        pin_text(pin_old, 'v39'))
    two_pin_world[contents_key('.github/workflows/other.yml', head)] = pin_workflow(
        pin_text(pin_new, 'v40'))
    case('Dependabot, a shared copy whose callers name two pins', 'review',
         'do not name one template release', two_pin_world)
    case('our app, a true sync shared copy', 'arm', 'within the shared copies',
         shared_world('partsfoundry-smelter[bot]', [smelter], [shared_path]),
         bot_paths=['CHANGELOG.md'])
    case('our app, a forged shared copy', 'leave', "differs from the release's copy",
         shared_world('partsfoundry-smelter[bot]', [smelter], [shared_path],
                      head_bytes=b'forged\n'),
         bot_paths=['CHANGELOG.md'])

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
    checked += len(direct) + 6

    for label, verdict, text, github, crates, bot_paths, case_facts in cases:
        reader = FixtureReader(github, crates)
        try:
            pull_request = read_pull_request(reader, repo, 1)
            got_verdict, findings = classify(
                reader, repo, pull_request, bot_paths,
                facts if case_facts is None else case_facts, template)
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
         f'the push was sent by calef, not {DEP}'),
        ('decide, Dependabot pushed by our app', ('arm', H, DEP, [], False, H, OURS), 'arm',
         'every change is ours'),
        ('decide, Dependabot pushed by our app, review',
         ('review', H, DEP, [], False, H, OURS), 'review',
         'a change needs a dependency review'),
        ('decide, review, no sender', ('review', H, DEP, [], False), 'review',
         'a change needs a dependency review'),
        ('decide, our app pushed by a person', ('arm', H, OURS, [], True, H, 'calef'), 'disarm',
         'the event was sent by calef'),
        ('decide, our app marked ready by a person', ('arm', H, OURS, [], False, H, 'calef'), 'none',
         'the event was sent by calef'),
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
        # The second state: a queued pull request is not armed again, and a disarm names it.
        ('decide, queued, every change is ours',
         ('arm', H, OURS, [], False, H, OURS, 3), 'none', 'queued at position 3'),
        ('decide, queued, the review label on',
         ('arm', H, DEP, [REVIEW_LABEL], False, H, DEP, 2), 'disarm', 'queued at position 2'),
        ('decide, queued, leave', ('leave', H, OURS, [], False, H, OURS, 4), 'disarm',
         'and it is queued at position 4'),
        ('decide, queued, review', ('review', H, DEP, [], False, H, DEP, 5), 'review',
         'a change needs a dependency review'),
    ]
    for label, arguments, action, text in decide_cases:
        got_action, got_reason = decide(*arguments, apps=apps)
        if got_action != action or text not in got_reason:
            fail(label, f'expected {action} with {text!r}, got {got_action}: {got_reason}')
        checked += 1
    withhold_cases = [
        ('decide, withhold, not armed', ('arm', H, DEP, [], False), {'withhold': True}, 'none',
         'the caller withheld arming: the update needs its evidence'),
        ('decide, withhold, armed', ('arm', H, DEP, [], True), {'withhold': True}, 'disarm',
         'the caller withheld arming: the update needs its evidence'),
        ('decide, withhold, queued', ('arm', H, DEP, [], False),
         {'queue_position': 1, 'withhold': True}, 'disarm',
         'the caller withheld arming: the update needs its evidence'),
        ('decide, withhold false', ('arm', H, DEP, [], False), {'withhold': False}, 'arm',
         'every change is ours'),
        ('decide, withhold with the review label', ('arm', H, DEP, [REVIEW_LABEL], False),
         {'withhold': True}, 'none',
         'the caller withheld arming: the update needs its evidence'),
        ('decide, withhold on review', ('review', H, DEP, [], False), {'withhold': True}, 'review',
         'a change needs a dependency review'),
    ]
    for label, arguments, kwargs, action, reason in withhold_cases:
        got_action, got_reason = decide(*arguments, apps=apps, **kwargs)
        if got_action != action or got_reason != reason:
            fail(label, f'expected {action} with {reason!r}, got {got_action}: {got_reason}')
        checked += 1
    # The armedness read, three ways: auto-merge set with no queue entry, auto-merge null with a
    # queue entry, and neither. GitHub clears auto-merge on enqueue, so the middle case is the one
    # that a read of `auto_merge` alone calls unarmed.
    pull_path = '/repos/o/r/pulls/1'
    queue_path_key = merge_queue_key('o/r', 1)
    unarmed_pull = {'user': {'login': DEP}, 'labels': [], 'auto_merge': None}
    armed_pull = dict(unarmed_pull, auto_merge={'enabled_at': '2026-12-15T04:00:00Z'})
    queued_answer = {'data': {'repository': {'pullRequest': {
        'mergeQueueEntry': {'position': 2, 'state': 'QUEUED'}}}}}
    no_entry_answer = {'data': {'repository': {'pullRequest': {'mergeQueueEntry': None}}}}
    for label, pull, queue_answer, word, position in (
            ('state, auto_merge set and no queue entry', armed_pull, no_entry_answer, 'armed',
             None),
            ('state, auto_merge null and a queue entry', unarmed_pull, queued_answer, 'queued', 2),
            ('state, neither', unarmed_pull, no_entry_answer, 'unarmed', None)):
        reader = FixtureReader({pull_path: pull, queue_path_key: queue_answer}, {})
        try:
            got_armed, entry = read_state(reader, 'o/r', 1)
        except ReadError as e:
            fail(label, f'unexpected ReadError: {e}')
        got_word = state_word(got_armed, None if entry is None else entry[0])
        if got_word != word:
            fail(label, f'expected {word}, got {got_word}')
        if (None if entry is None else entry[0]) != position:
            fail(label, f'expected queue position {position}, got {entry}')
        checked += 1
    for label, got, want in (
            ('state phrase, armed', state_phrase(True), 'armed'),
            ('state phrase, queued', state_phrase(False, 2), 'queued at position 2'),
            ('state phrase, unarmed', state_phrase(False), 'not armed')):
        if got != want:
            fail(label, f'expected {want!r}, got {got!r}')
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
                         '--pull-request-json', pull_json, '--github-output', out],
                        environ={})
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
                         '--pull-request-json', pull_json, '--github-output', out],
                        environ={})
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
                         '--github-output', out2], environ={})
        if (code != 1 or not err.getvalue().startswith('bot_pull_request: the reason holds a newline')
                or os.path.exists(out2)):
            fail('decide, a reason with a newline',
                 f'expected exit 1, the newline error and no output file, got {code}')
        checked += 1
        # The workflow's own shape: the pull request answer says auto_merge null, and the queue
        # answer says there is an entry at position 2.
        queue_json = os.path.join(d, 'queue.json')
        out3 = os.path.join(d, 'output3')
        with open(queue_json, 'w') as f:
            json.dump(queued_answer, f)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull2_json, '--merge-queue-json', queue_json,
                         '--github-output', out3], environ={})
        with open(out3) as f:
            got = f.read()
        if code != 0 or got != ('action=none\nreason=the pull request is queued at position 2, '
                                'and the queue carries it; arming it again would take it out of '
                                'the queue\n'):
            fail('decide, a queued pull request on the command line',
                 f'exit {code}, output {got!r}')
        checked += 1
        with open(queue_json, 'w') as f:
            f.write('{"data": {"repository": {"pullRequest": {"mergeQueueEntry": {"state": '
                    '"QUEUED"}}}}}')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()) as err:
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull2_json, '--merge-queue-json', queue_json],
                        environ={})
        if code != 1 or 'has no position' not in err.getvalue():
            fail('decide, a queue entry without a position',
                 f'expected exit 1 naming the position, got {code}: {err.getvalue()!r}')
        checked += 1
        out4 = os.path.join(d, 'output4')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull2_json, '--withhold', 'true',
                         '--github-output', out4], environ={})
        with open(out4) as f:
            got = f.read()
        if code != 0 or got != ('action=none\nreason=the caller withheld arming: the update '
                                'needs its evidence\n'):
            fail('decide, --withhold true on the command line',
                 f'exit {code}, output {got!r}')
        checked += 1
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull2_json, '--withhold', 'maybe'],
                        environ={})
        if code != 2:
            fail('decide, --withhold maybe', f'expected exit 2, got {code}')
        checked += 1
        out_s, err_s = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out_s), contextlib.redirect_stderr(err_s):
            code = main(['bot_pull_request.py', 'decide', '--verdict', 'arm', '--head', H,
                         '--pull-request-json', pull2_json],
                        environ={'GITHUB_REPOSITORY': 'example/example'})
        if (code != 2 or out_s.getvalue() != ''
                or 'CRATE_WORKFLOWS_APP_SLUG is not set for organization example'
                not in err_s.getvalue()
                or 'docs/organization-variables.md' not in err_s.getvalue()):
            fail('decide, an outside organization has no app slug',
                 f'expected exit 2 naming the variable, got {code}: {err_s.getvalue()!r}')
        checked += 1
    # A repository in another organization judges its own repositories as ours, treats the
    # template organization's as third-party, and prints the mismatch notice once.
    acme_repo = 'acme/example'
    acme_sha = '9' * 40

    def acme_world(git_owner, git_name):
        g = {}
        pull = f'/repos/{acme_repo}/pulls/1'
        g[pull] = {'user': {'login': DEPENDABOT}, 'head': {'sha': head},
                   'base': {'sha': base_sha}, 'commits': 1, 'changed_files': 1}
        g[f'/repos/{acme_repo}/compare/{base_sha}...{head}'] = {
            'merge_base_commit': {'sha': merge_base}}
        g[f'{pull}/commits?per_page=100&page=1'] = [commit_entry(*dependabot)]
        g[f'{pull}/files?per_page=100&page=1'] = [{'filename': 'Cargo.lock'}]
        g[f'/repos/{acme_repo}/contents/Cargo.lock?ref={merge_base}'] = lock(workspace)
        g[f'/repos/{acme_repo}/contents/Cargo.lock?ref={head}'] = lock(
            workspace, ('lib', '1.0.0',
                        f'git+https://github.com/{git_owner}/{git_name}#{acme_sha}', None))
        on_main(g, f'{git_owner}/{git_name}', acme_sha)
        return g

    acme_facts = organization_variables.resolve(
        'acme', keys=('app_slug', 'crates_io_owners', 'own_organizations'),
        environ={'CRATE_WORKFLOWS_APP_SLUG': 'acme-smelter',
                 'CRATE_WORKFLOWS_CRATES_IO_OWNERS': ','.join(ours_owners),
                 'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': 'acme'}).facts
    for git_owner, git_name, verdict, text, notice in (
            ('acme', 'example', 'arm', "on acme/example's default branch", True),
            ('partsfoundry', 'crate-workflows-test', 'review', 'not one of our organizations', True)):
        reader = FixtureReader(acme_world(git_owner, git_name), {})
        try:
            pull_request = read_pull_request(reader, acme_repo, 1)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                got_verdict, findings = classify(
                    reader, acme_repo, pull_request, [], acme_facts, template)
        except ReadError as e:
            fail('adopter git source', f'unexpected ReadError: {e}')
        if got_verdict != verdict or not any(text in f'{s}: {t}' for s, t in findings):
            fail('adopter git source', f'expected {verdict} with {text!r}, got {got_verdict}: {findings}')
        count = err.getvalue().count('this repository is owned by acme')
        if count != (1 if notice else 0):
            fail('adopter git source', f'expected notice {notice}, got {err.getvalue()!r}')
        checked += 1
    # A different organization and App pair: its app is trusted, its release workflow is the one
    # trusted publishing must have called, and the shipped organization's App is not trusted.
    example_settings = {
        'template': {'organization': 'example', 'repository': 'example/crate-workflows',
                     'repositories_elsewhere': []},
        'app': {'slug': 'example-smelter'},
        'owners': {},
    }
    example_template = organization.template_from(example_settings)
    example_apps = organization.app_logins(example_settings)
    if example_apps != {'example-smelter[bot]'}:
        fail('adopter settings', f'expected one example app login, got {example_apps!r}')
    example_repo = 'example/example'
    example_published = 'd' * 40
    g = {}
    on_main(g, example_repo, example_published)
    g[f'/repos/{example_repo}/actions/runs/7'] = {
        'path': RELEASE_CALLER, 'head_sha': example_published,
        'referenced_workflows': [
            {'path': 'example/crate-workflows/.github/workflows/release.yml@' + caller_pin}]}
    c = {f'/crates/ours/owners': {'users': [{'login': x} for x in ours_owners]},
         '/crates/ours/0.2.0': {'version': {'trustpub_data': {
             'provider': 'github', 'repository': example_repo, 'run_id': '7',
             'sha': example_published}}}}
    ok_crate, crate_text = check_crate(FixtureReader(g, c), 'ours', '0.2.0', ours_owners,
                                       'example', example_template)
    if not ok_crate:
        fail('adopter trusted publishing', f'expected ours, got {crate_text}')
    g[f'/repos/{example_repo}/actions/runs/7']['referenced_workflows'] = [
        {'path': 'partsfoundry/crate-workflows/.github/workflows/release.yml@' + caller_pin}]
    ok_crate, crate_text = check_crate(FixtureReader(g, c), 'ours', '0.2.0', ours_owners,
                                       'example', example_template)
    if ok_crate or 'did not call our release workflow' not in crate_text:
        fail('adopter trusted publishing', f'expected the other workflow refused, got {crate_text}')
    checked += 2
    # A trusted publisher in a configured repository elsewhere stays ours for partsfoundry.
    g = {}
    on_main(g, 'nifeos/moho_abi', published)
    g['/repos/nifeos/moho_abi/actions/runs/7'] = {
        'path': RELEASE_CALLER, 'head_sha': published,
        'referenced_workflows': [{'path': release_workflow + caller_pin}]}
    c = {f'/crates/ours/owners': {'users': [{'login': x} for x in ours_owners]},
         '/crates/ours/0.2.0': {'version': {'trustpub_data': {
             'provider': 'github', 'repository': 'nifeos/moho_abi', 'run_id': '7',
             'sha': published}}}}
    ok_crate, crate_text = check_crate(FixtureReader(g, c), 'ours', '0.2.0', ours_owners,
                                       'partsfoundry', template)
    if not ok_crate:
        fail('repositories_elsewhere trusted publisher',
             f'expected nifeos/moho_abi to be ours, got {crate_text}')
    checked += 1
    # A trusted publisher in another own organization is ours for nifeos.
    g = {}
    on_main(g, repo, published)
    g[f'/repos/{repo}/actions/runs/7'] = {
        'path': RELEASE_CALLER, 'head_sha': published,
        'referenced_workflows': [{'path': release_workflow + caller_pin}]}
    c = {f'/crates/ours/owners': {'users': [{'login': x} for x in ours_owners]},
         '/crates/ours/0.2.0': {'version': {'trustpub_data': {
             'provider': 'github', 'repository': repo, 'run_id': '7',
             'sha': published}}}}
    ok_crate, crate_text = check_crate(
        FixtureReader(g, c), 'ours', '0.2.0', ours_owners, 'nifeos', template,
        own_organizations=('nifeos', 'partsfoundry'))
    if not ok_crate:
        fail('own organizations trusted publisher', f'expected ours, got {crate_text}')
    checked += 1
    # `main` resolves the facts for the judging organization before it makes a reader.
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(['bot_pull_request.py', 'classify', '--repository', 'example/example',
                     '--pull-request', '1', '--bot-paths', ''], environ={'GH_TOKEN': 'x'})
    if code != 2 or 'CRATE_WORKFLOWS_APP_SLUG' not in err.getvalue():
        fail('main classify, an outside organization has no app slug',
             f'expected exit 2 naming the variable, got {code}: {err.getvalue()!r}')
    checked += 1
    # `main` passes the resolved own organizations through classify.
    saved_http_reader = globals()['HttpReader']
    try:
        for own, verdict in (('nifeos,partsfoundry', 'arm'), ('nifeos', 'review')):
            globals()['HttpReader'] = lambda token, repository=None: FixtureReader(
                nife_git_world('partsfoundry', 'crate-workflows-test'), {})
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(['bot_pull_request.py', 'classify', '--repository', nife_repo,
                             '--pull-request', '1', '--bot-paths', ''],
                            environ={'GH_TOKEN': 'x',
                                     'CRATE_WORKFLOWS_OWN_ORGANIZATIONS': own})
            if code != 0 or f'verdict: {verdict}' not in out.getvalue():
                fail('main classify, own organizations variable',
                     f'expected verdict {verdict} for {own!r}, got exit {code}: '
                     f'{out.getvalue()!r} {err.getvalue()!r}')
            checked += 1
    finally:
        globals()['HttpReader'] = saved_http_reader
    # classify judges a trusted publisher in another own organization as ours.
    def nife_crate_world():
        g = {}
        pull = f'/repos/{nife_repo}/pulls/1'
        g[pull] = {'user': {'login': DEPENDABOT}, 'head': {'sha': head},
                   'base': {'sha': base_sha}, 'commits': 1, 'changed_files': 1}
        g[f'/repos/{nife_repo}/compare/{base_sha}...{head}'] = {
            'merge_base_commit': {'sha': merge_base}}
        g[f'{pull}/commits?per_page=100&page=1'] = [commit_entry(*dependabot)]
        g[f'{pull}/files?per_page=100&page=1'] = [{'filename': 'Cargo.lock'}]
        g[f'/repos/{nife_repo}/contents/Cargo.lock?ref={merge_base}'] = old_lock
        g[f'/repos/{nife_repo}/contents/Cargo.lock?ref={head}'] = new_lock
        on_main(g, repo, published)
        g[f'/repos/{repo}/actions/runs/7'] = {
            'path': RELEASE_CALLER, 'head_sha': published,
            'referenced_workflows': [{'path': release_workflow + caller_pin}]}
        return g

    nife_crate_answers = {
        f'/crates/ours/owners': {'users': [{'login': x} for x in ours_owners]},
        '/crates/ours/0.2.0': {'version': {'trustpub_data': {
            'provider': 'github', 'repository': repo, 'run_id': '7', 'sha': published}}}}
    for own_organizations, verdict in ((('nifeos', 'partsfoundry'), 'arm'),
                                       (('nifeos',), 'review')):
        reader = FixtureReader(nife_crate_world(), nife_crate_answers)
        try:
            pull_request = read_pull_request(reader, nife_repo, 1)
            case_facts = dict(facts, own_organizations=own_organizations)
            with contextlib.redirect_stderr(io.StringIO()):
                got_verdict, findings = classify(
                    reader, nife_repo, pull_request, [], case_facts, template)
        except ReadError as e:
            fail('classify, trusted publisher in another own organization',
                 f'unexpected ReadError: {e}')
        if got_verdict != verdict:
            fail('classify, trusted publisher in another own organization',
                 f'expected {verdict} for {own_organizations!r}, got {got_verdict}: {findings}')
        checked += 1
    # Only the organization's own App is trusted: another App is left alone under facts.
    login = 'nife-smelter[bot]'
    g = world(login, [(login, login, True)], ['CHANGELOG.md'])
    reader = FixtureReader(g, {})
    got_verdict, findings = classify(reader, repo, read_pull_request(reader, repo, 1),
                                     ['CHANGELOG.md'], facts, template)
    if got_verdict != 'leave' or not any('is not a bot of ours' in t for _, t in findings):
        fail('one-App trust', f'{login} should be left, got {got_verdict}: {findings}')
    checked += 1
    # The trusted App comes from facts, not from settings.
    login = 'example-smelter[bot]'
    example_facts = {'app_slug': 'example-smelter', 'crates_io_owners': tuple(ours_owners)}
    g = world(login, [(login, login, True)], ['CHANGELOG.md'])
    reader = FixtureReader(g, {})
    got_verdict, findings = classify(reader, repo, read_pull_request(reader, repo, 1),
                                     ['CHANGELOG.md'], example_facts, template)
    if got_verdict != 'arm' or not any('within the bot paths' in t for _, t in findings):
        fail('an App from facts', f'{login} should be armed, got {got_verdict}: {findings}')
    checked += 1
    # local_manifest reads only shared-copies.toml, never scaffold/.
    with tempfile.TemporaryDirectory() as d:
        manifest_path = os.path.join(d, 'shared-copies.toml')
        with open(manifest_path, 'w') as f:
            f.write('files = [".githooks/pre-commit"]\n')
        saved = globals()['LOCAL_MANIFEST']
        try:
            globals()['LOCAL_MANIFEST'] = manifest_path
            got = local_manifest()
        finally:
            globals()['LOCAL_MANIFEST'] = saved
        if got != {'files': ('.githooks/pre-commit',), 'parts': {}}:
            fail('local_manifest in a temporary root', f'got {got!r}')
        checked += 1
    print(f'bot_pull_request selftest: {checked} cases passed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
