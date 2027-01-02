#!/usr/bin/env python3
"""Census a refusing check over every caller's main, and file one checklist issue for the callers it refuses.

    python3 helpers/check_census.py census --check CHECK [--workflow check.yml]
        [--org OWNER ...] [--repo OWNER/NAME ...] [--own-issue OWNER/NAME ...] [--version V]
        [--work DIR] [--file-issue] [--notes-file FILE] [--settings PATH]
    python3 helpers/check_census.py --selftest

A release that adds or tightens a check which can refuse a caller's code runs that check over
every caller's main and files one checklist issue in the template repository for the callers it
refuses, or a caller's own issue when its fix needs a design, a decision or more than the pin
move, before the pull request that adds or tightens the check merges. Otherwise every caller turns
red on its next pin bump, and no issue is assigned for the renames.

**Callers.** `--org OWNER` (repeatable) names the organizations the census serves, and one of
`--org` or `--repo` is required. Each `template.repositories_elsewhere` entry is censused whether
or not `--org` names its organization. There is no legacy reading from settings.
The census lists every repository of those organizations
and keeps a caller when one of its `.github/workflows/*.yml` or `*.yaml` files on its default
branch has a `uses:` line naming the template repository's workflow, check.yml by default and
`--workflow` for another. The template repository is never a caller, and a private or archived
repository is skipped with a line saying so, except that a `repositories_elsewhere` entry that is
private or archived is an error: the census cannot silently pass over a repository the template
serves. `--repo OWNER/NAME` censuses named repositories only. A workflow file that names the
template in a comment or a string is not a call. The manifest for each call is the first
`manifest-path:` in the block the call opens, and `Cargo.toml` when there is none.

**Checks.** `--check` names one of the ten naming checks `check / standalone` runs: spelled_out,
unit_symbols, access_widths, british_spelling, service_model, contract_names, question_shape,
ordinals, register_names or error_names, or `caller_permissions`. For a naming check, for each
manifest a caller's workflows name, the census
clones the caller's default branch, takes the tracked files under the manifest's directory after
`helpers/naming_exempt_paths.py`, runs the check over the `.rs` files, and for `service_model` also
runs its `--prose` pass over every non-exempt tracked file, which skips a stranger run report
(helpers/stranger_reports.py). A check that refuses a name records the file, line, kind, name and
message; findings from every manifest of a caller are one list. `caller_permissions` runs
`helpers/caller_permissions.py` once per caller repository for `release.yml`, with `--workflows-dir`
naming this checkout's `.github/workflows` and `--callers` naming the clone's `.github/workflows`;
each standard-error line is one finding.

**Issues.** With `--file-issue`, the census opens or updates one open checklist issue in
the template repository (the repository named by `template.repository` in the settings), marked
`<!-- check-census: <check> -->` on its first body line. The issue carries a `Waits for:` line while
a line is unticked, of the form `Waits for: every checklist line ticked; the repository owner looks
again <date>.`, with `<date>` seven days after the run. One checklist line per refused caller
names the file and change; for `caller_permissions` it asks for the missing permission in the
named file and job. A caller named by `--own-issue OWNER/NAME` whose fix needs a design, a
decision or more than the pin move gets its own `triaged` issue in its repository instead, marked
the same way, with the existing per-caller body and title. Each new issue has its native Priority
field set to Medium, and its text carries no Priority level. A refused caller whose repository
already has an open issue with this check's marker, opened by an owner, member or collaborator, is
handled as if `--own-issue` named it. A caller whose own issue cannot be read or filed stays on
the checklist, and the run exits 1. A run with `--org` and no `--repo` replaces every line whose owner was
named with `--org`, and closes the checklist issue when no line remains; a run with `--repo`
changes or removes only the lines of the callers it censused and leaves the others, and it never
closes the issue for the others. A rerun whose lines differ rewrites the checklist
issue and adds a comment; a rerun whose lines are unchanged but whose title or body differs
refreshes it without a comment; an unchanged issue is left as it is. A caller the census cannot
judge files or closes nothing at all.

**Notes.** `--notes-file FILE` writes the release-notes bullet, linking the checklist issue and
any own issue the run opened or found. Without `--file-issue` a refused caller is named in a code
span.

**Exit codes.** 0 when the run did what was asked: report mode with no refusal, or `--file-issue`
with every caller judged and every issue action done. 1 when a caller is refused in report mode, or
an issue action failed. 2 for a mistake in the arguments, an unreadable settings file, an unknown
check, a discovery failure, a private or archived named caller, or a caller the census cannot
judge.

**Limits.** The census reads GitHub through `gh api`, so it needs `gh` and a token that can read
every served repository. Filing needs write access to the template repository's issues, and
`--own-issue` also needs write access to each named caller's issues. The census files under a
member's login: a checklist issue filed by an app login has no member association, is not adopted,
and a later run opens another. The same holds for a caller's own issue. It clones each caller at
depth one on its default branch, so a refusal that only a merge_group or a pull request would see
is not found. It runs one check at a time, named by `--check`, and it changes no caller's files,
labels it did not create, or issues it did not open. The clone reads GitHub over HTTPS; no crate's
code runs.

Name: provisional, minted 2026-12-21 (UTC) by lane/405-release-check-census. `check_census`,
`check-census:`, the issue marker and `--own-issue` are provisional names.
Name: provisional, minted 2027-01-02 (UTC) by lane/676-retired-labels. `CHECKLIST_WAIT` is a
provisional name.
"""

import argparse
import base64
import binascii
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HELPERS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HELPERS)

import native_priority  # noqa: E402
import organization  # noqa: E402

CHECKS = ('spelled_out', 'unit_symbols', 'access_widths', 'british_spelling', 'service_model',
          'contract_names', 'question_shape', 'ordinals', 'register_names', 'error_names',
          'caller_permissions')
AGENT = ('partsfoundry-crate-workflows check-census '
         '(https://github.com/partsfoundry/crate-workflows)')
LABEL = 'triaged'
LABEL_COLOR = 'fbca04'
LABEL_DESCRIPTION = ('Assessed, ordered and claimable unless a hold label says otherwise.')
CHECKLIST_WAIT = ('Waits for: every checklist line ticked; the repository owner looks again '
                  '{look_again}.')
MARKER = '<!-- check-census: {check} -->'
FINDING = re.compile(r'^(?P<file>[^:\n]+):(?P<line>\d+): (?P<kind>[A-Za-z_]+) '
                     r'(?P<name>\S+): (?P<why>.+)$')
STALE_FINDING = re.compile(
    r'^register_names: [^:\n]+:(?P<line>\d+): \S+ (?P<name>\S+) '
    r'(?P<why>matches no refused name in the files judged here; remove the entry)$')
PROSE_FINDING = re.compile(r'^(?P<file>[^:\n]+):(?P<line>\d+): (?P<why>.+)$')
PERMISSION_FINDING = re.compile(
    r"^(?P<file>[^:\n]+): the '(?P<job>[^']+)' job grants (?P<permission>[^:]+): "
    r"(?P<got>[^,]+), but (?P<workflow>\S+) asks for (?P=permission): (?P<level>\S+)$")
CHECKLIST_BULLET = re.compile(r'^- \[[ x]\] `([^`]+)`: ')


class ApiError(Exception):
    """A call to the API that did not succeed; `missing` when the answer was 404."""

    def __init__(self, message, missing=False):
        super().__init__(message)
        self.missing = missing


class CensusError(Exception):
    """A caller the census cannot judge, or a command it could not run."""


def gh_api(method, path, body=None):
    cmd = ['gh', 'api', '-X', method, path]
    if body is not None:
        cmd += ['--input', '-']
    try:
        done = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                              capture_output=True, text=True, check=False)
    except OSError as e:
        raise ApiError(f'gh did not start: {e}') from e
    if done.returncode != 0:
        lines = (done.stderr or done.stdout or 'no output').strip().splitlines() or ['no output']
        raise ApiError(f'{method} {path}: {lines[0]}', missing='HTTP 404' in done.stderr)
    return json.loads(done.stdout) if done.stdout.strip() else None


def last_line(text):
    """The last non-blank line of `text`, or an empty string."""
    lines = (text or '').strip().splitlines()
    return lines[-1] if lines else ''


def served(settings, template, orgs=()):
    """The organizations a caller may live in: `orgs`, the organizations `--org` names. Each
    `repositories_elsewhere` entry is censused separately."""
    return set(orgs)


def org_repositories(api, org):
    """Every repository the organization listing returns, one page of 100 at a time."""
    page, out = 1, []
    while True:
        got = api('GET', f'orgs/{org}/repos?per_page=100&page={page}') or []
        out += got
        if len(got) < 100:
            return out
        page += 1


def repo_info(api, full):
    """`{'full_name', 'branch', 'private', 'archived'}` for one repository, from the API."""
    got = api('GET', f'repos/{full}') or {}
    return {'full_name': got.get('full_name') or full,
            'branch': got.get('default_branch'),
            'private': bool(got.get('private')),
            'archived': bool(got.get('archived'))}


def call_pattern(template_repository, workflow):
    """The `uses:` line that calls the template's `workflow`."""
    return re.compile(r'^\s*uses:\s*[\'"]?' + re.escape(template_repository)
                      + r'/\.github/workflows/' + re.escape(workflow) + '@')


def manifests_of(text, pattern):
    """Every manifest the workflow's calls name, one per matching `uses:` line."""
    out, lines = [], text.splitlines()
    for index, line in enumerate(lines):
        if not pattern.match(line):
            continue
        indent = len(line) - len(line.lstrip())
        manifest = 'Cargo.toml'
        for later in lines[index + 1:]:
            if later.strip() and len(later) - len(later.lstrip()) < indent:
                break
            found = re.match(r'^\s*manifest-path:\s*(.+?)\s*$', later)
            if found:
                value = re.sub(r'\s+#.*$', '', found.group(1)).strip().strip('\'"')
                if value:
                    manifest = value
                    break
        out.append(manifest)
    return out


def workflow_names(api, repo, branch):
    """The `.yml` and `.yaml` files in the repository's `.github/workflows`; none on a 404."""
    try:
        listing = api('GET', f'repos/{repo}/contents/.github/workflows?ref={branch}')
    except ApiError as e:
        if e.missing:
            return []
        raise
    if not isinstance(listing, list):
        return []
    return [item['name'] for item in listing
            if isinstance(item, dict) and item.get('type') == 'file'
            and item['name'].endswith(('.yml', '.yaml'))]


def workflow_text(api, repo, branch, name):
    """One workflow file's decoded text: a zero-byte file decodes to `''`, and any other response
    without usable content is an ApiError."""
    path = f'.github/workflows/{name}'
    got = api('GET', f'repos/{repo}/contents/{path}?ref={branch}') or {}
    raw = ''.join((got.get('content') or '').split())
    if not raw:
        if got.get('size') == 0:
            return ''
        raise ApiError(f'{repo}: {path}: the contents API returned no content')
    try:
        return base64.b64decode(raw, validate=True).decode('utf-8')
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        raise ApiError(f'{repo}: {path}: the contents API content is not base64 UTF-8 text: '
                       f'{e}') from e


def caller_manifests(api, repo, branch, pattern):
    """The sorted manifests of every call in the repository, or None when it does not call."""
    manifests = []
    for name in workflow_names(api, repo, branch):
        found = manifests_of(workflow_text(api, repo, branch, name), pattern)
        if found:
            manifests += found
    if not manifests:
        return None
    return sorted(set(manifests))


def discover(api, template, orgs, workflow, repositories, out=None):
    """The caller records, sorted by repository; a private or archived elsewhere entry raises."""
    out = out or sys.stdout
    pattern = call_pattern(template['repository'], workflow)
    elsewhere = {entry.lower(): entry for entry in template.get('repositories_elsewhere', [])}
    candidates = {}
    if repositories:
        for full in repositories:
            candidates[full.lower()] = repo_info(api, full)
    else:
        listed = {}
        for org in sorted(orgs):
            for item in org_repositories(api, org):
                listed[item['full_name'].lower()] = item
        for key, item in listed.items():
            if key in elsewhere:
                continue
            full = item['full_name']
            if item.get('private'):
                print(f'check-census: {full}: skipped (private)', file=out)
                continue
            if item.get('archived'):
                print(f'check-census: {full}: skipped (archived)', file=out)
                continue
            candidates[key] = {'full_name': full, 'branch': item.get('default_branch'),
                               'private': False, 'archived': False}
        for key, full in elsewhere.items():
            if key not in candidates:
                candidates[key] = repo_info(api, full)
    callers = []
    for key in sorted(candidates):
        record = candidates[key]
        if record['full_name'].lower() == template['repository'].lower():
            continue
        if record['private']:
            raise CensusError(f'{record["full_name"]}: private')
        if record['archived']:
            raise CensusError(f'{record["full_name"]}: archived')
        manifests = caller_manifests(api, record['full_name'], record['branch'], pattern)
        if manifests:
            callers.append({'repo': record['full_name'], 'branch': record['branch'],
                            'manifests': manifests})
    return callers


def default_fetch(repo, branch, dest):
    """Clone the repository's default branch at depth one into `dest`; return its short commit."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    done = subprocess.run(['git', '-c', f'http.userAgent={AGENT}', 'clone', '--quiet', '--depth',
                           '1', '--single-branch', '--branch', branch,
                           f'https://github.com/{repo}.git', dest],
                          capture_output=True, text=True, env=env, check=False)
    if done.returncode != 0:
        raise CensusError(f'{repo}: git clone failed: {last_line(done.stderr)}')
    done = subprocess.run(['git', '-C', dest, 'rev-parse', '--short=7', 'HEAD'],
                          capture_output=True, text=True, env=env, check=False)
    if done.returncode != 0:
        raise CensusError(f'{repo}: git rev-parse failed: {last_line(done.stderr)}')
    return done.stdout.strip()


def git_output(args, cwd, repo, what):
    """The standard output of one git command, or a CensusError naming the repository."""
    done = subprocess.run(['git'] + args, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise CensusError(f'{repo}: {what}: {last_line(done.stderr) or last_line(done.stdout)}')
    return done.stdout


def run_helper(args, cwd):
    """Run one helper module and return its completed process."""
    return subprocess.run([sys.executable] + args, cwd=cwd, capture_output=True, text=True,
                          check=False)


def parse_naming(text):
    """The findings in a naming check's standard error; other lines are the check's own notes."""
    findings = []
    for line in text.splitlines():
        found = FINDING.match(line)
        if found:
            findings.append({'file': found.group('file'), 'line': int(found.group('line')),
                             'kind': found.group('kind'), 'name': found.group('name'),
                             'why': found.group('why')})
            continue
        stale = STALE_FINDING.match(line)
        if stale:
            findings.append({'file': '.github/register-name-exemptions',
                             'line': int(stale.group('line')), 'kind': 'kept',
                             'name': stale.group('name'), 'why': stale.group('why')})
    return findings


def parse_prose(text):
    """The findings in service_model's `--prose` standard error."""
    findings = []
    for line in text.splitlines():
        found = PROSE_FINDING.match(line)
        if found:
            findings.append({'file': found.group('file'), 'line': int(found.group('line')),
                             'kind': 'prose', 'name': 'daemon', 'why': found.group('why')})
    return findings


def parse_caller_permissions(text):
    """One finding per non-blank line of caller_permissions' standard error."""
    findings = []
    prefix = 'caller_permissions: '
    for line in text.splitlines():
        if not line.strip():
            continue
        findings.append({'message': line[len(prefix):] if line.startswith(prefix) else line})
    return findings


def judge_manifest(repo, dest, manifest, check):
    """The findings of one check over one manifest's crate, run in `dest`."""
    crate_dir = os.path.dirname(manifest) or '.'
    tracked = [line for line in git_output(['ls-files', '--', crate_dir], dest, repo,
                                           'git ls-files').splitlines()
               if line and not line.endswith('Cargo.lock')]
    done = run_helper([os.path.join(HELPERS, 'naming_exempt_paths.py')] + tracked, dest)
    if done.returncode != 0:
        raise CensusError(f'{repo}: {manifest}: naming_exempt_paths.py exited '
                          f'{done.returncode}: {last_line(done.stderr) or last_line(done.stdout)}')
    files = [line for line in done.stdout.splitlines() if line]
    rs = [path for path in files if path.endswith('.rs')]
    findings = []
    if rs:
        args = [os.path.join(HELPERS, check + '.py'), '--manifest', manifest]
        if check == 'register_names':
            args += ['--exemptions', '.github/register-name-exemptions']
        done = run_helper(args + rs, dest)
        if done.returncode == 0:
            pass
        elif done.returncode == 1:
            found = parse_naming(done.stderr)
            if not found:
                raise CensusError(f'{repo}: {manifest}: {check}.py exited 1 with no finding in its '
                                  f'standard error')
            findings += found
        else:
            raise CensusError(f'{repo}: {manifest}: {check}.py exited {done.returncode}: '
                              f'{last_line(done.stderr) or last_line(done.stdout)}')
    if check == 'service_model' and files:
        done = run_helper([os.path.join(HELPERS, 'service_model.py'), '--prose'] + files, dest)
        if done.returncode == 0:
            pass
        elif done.returncode == 1:
            found = parse_prose(done.stderr)
            if not found:
                raise CensusError(f'{repo}: {manifest}: service_model.py --prose exited 1 with no '
                                  f'finding in its standard error')
            findings += found
        else:
            raise CensusError(f'{repo}: {manifest}: service_model.py --prose exited '
                              f'{done.returncode}: {last_line(done.stderr) or last_line(done.stdout)}')
    return findings


def judge_caller_permissions(repo, dest):
    """The findings of caller_permissions over one caller repository's release workflow."""
    workflows = os.path.normpath(os.path.join(HELPERS, '..', '.github', 'workflows'))
    done = run_helper([os.path.join(HELPERS, 'caller_permissions.py'), '--workflow', 'release.yml',
                       '--workflows-dir', workflows, '--callers', '.github/workflows'], dest)
    if done.returncode == 0:
        return []
    if done.returncode == 1:
        found = parse_caller_permissions(done.stderr)
        if not found:
            raise CensusError(f'{repo}: caller_permissions.py exited 1 with no finding in its '
                              f'standard error')
        return found
    raise CensusError(f'{repo}: caller_permissions.py exited {done.returncode}: '
                      f'{last_line(done.stderr) or last_line(done.stdout)}')


def marker(check):
    return MARKER.format(check=check)


def ensure_label(api, repo, label, color, description, err=None):
    """`[label]` when the repository has the label or it was created, `[]` when creation failed."""
    err = err or sys.stderr
    try:
        api('GET', f'repos/{repo}/labels/{label}')
        return [label]
    except ApiError:
        pass
    try:
        api('POST', f'repos/{repo}/labels',
            {'name': label, 'color': color, 'description': description})
        return [label]
    except ApiError as e:
        print(f'::warning:: check-census: the {label} label could not be created in {repo}: {e}',
              file=err)
        return []


def open_issue(api, repo, check, trusted_author=False):
    """The lowest-numbered open issue whose body opens with this check's marker, or None.

    With `trusted_author`, only an issue opened by an owner, member or collaborator counts.
    """
    page, found = 1, []
    while True:
        items = api('GET', f'repos/{repo}/issues?state=open&per_page=100&page={page}') or []
        for item in items:
            if 'pull_request' in item:
                continue
            if trusted_author and item.get('author_association') not in (
                    'OWNER', 'MEMBER', 'COLLABORATOR'):
                continue
            body = item.get('body') or ''
            if body.splitlines()[:1] == [marker(check)]:
                found.append(item)
        if len(items) < 100:
            break
        page += 1
    return min(found, key=lambda item: item['number']) if found else None


def issue_title(check, count, version):
    """The issue title the spec gives: ordinal names for ordinals, the check's name for the rest."""
    named = f' {version}' if version else ''
    if check == 'caller_permissions':
        noun = 'finding' if count == 1 else 'findings'
        return f'Fix the {count} caller permission {noun} refused by crate-workflows{named}'
    noun = 'name' if count == 1 else 'names'
    if check == 'ordinals':
        return f'Rename the {count} ordinal {noun} refused by crate-workflows{named}'
    return f'Rename the {count} {noun} refused by the {check} check in crate-workflows{named}'


def findings_bullets(findings, check=None):
    """One bullet per finding, exactly as the issue body lists them."""
    if check == 'caller_permissions':
        return [f'- {found["message"]}' for found in findings]
    return [f'- `{found["file"]}:{found["line"]}`: {found["kind"]} `{found["name"]}`: '
            f'{found["why"]}' for found in findings]


def scope_bullets(body):
    """The `- ` lines between the Scope and Acceptance headings in an issue body."""
    out, inside = [], False
    for line in (body or '').splitlines():
        if line.startswith('**Scope:**') or line.startswith('### Scope'):
            inside = True
        elif line.startswith('**Acceptance:**') or line.startswith('### Acceptance'):
            inside = False
        elif inside and line.startswith('- '):
            out.append(line)
    return out


def checklist_title(check, version):
    """The checklist issue title; `<version>` is appended only when given."""
    named = f' {version}' if version else ''
    if check == 'caller_permissions':
        return (f'Checklist: caller permission findings refused by crate-workflows{named}, one '
                f'line per affected repository')
    return f'Checklist: {check} names refused by crate-workflows{named}, one line per affected repository'


def checklist_line(check, repo, findings):
    """One checklist line naming the repository, every refused file and the change."""
    prefix = f'- [ ] `{repo}`: '
    if check == 'caller_permissions':
        clauses = []
        for found in findings:
            match = PERMISSION_FINDING.match(found['message'])
            if match:
                clauses.append(
                    f"in `{match.group('file')}`, grant `{match.group('permission')}: "
                    f"{match.group('level')}` to the `{match.group('job')}` job, which the "
                    f"pinned `{match.group('workflow')}` asks for")
            else:
                clauses.append(found['message'])
        return prefix + '; '.join(clauses)
    by_file = {}
    for found in findings:
        if found['kind'] == 'prose':
            clause = f'replace the wording at line {found["line"]} ({found["why"]})'
        elif check == 'error_names' and found['kind'] == 'type':
            clause = (f'rename the type `{found["name"]}` to end in `Error`, or keep it with '
                      f'one `<path> <name> <reason>` line in `.github/error-name-exemptions`')
        elif check == 'error_names' and found['kind'] == 'variant':
            clause = (f'rename the variant `{found["name"]}` so it does not open with `Multiple`, '
                      f'or keep it with one `<path> <name> <reason>` line in '
                      f'`.github/error-name-exemptions`')
        elif found['kind'] == 'kept':
            clause = f'remove the stale entry for `{found["name"]}` at line {found["line"]}'
        else:
            clause = (f'rename the {found["kind"]} `{found["name"]}` (line {found["line"]}) by '
                      f'the standing naming rule')
        by_file.setdefault(found['file'], []).append(clause)
    file_clauses = [f'in `{path}`, ' + '; '.join(clauses)
                    for path, clauses in by_file.items()]
    return prefix + '; '.join(file_clauses)


def checklist_body(check, repo, lines, judged, today):
    """The checklist issue body, with no trailing newline, exactly as the specification gives it."""
    count = len(lines)
    caller = 'caller' if count == 1 else 'callers'
    if check == 'caller_permissions':
        driver = (
            f'`check / supply-chain` runs `helpers/caller_permissions.py` for `release.yml`. '
            f'The list below names {count} refused {caller}, last written {today} UTC. A release '
            f'dispatch ends in `startup_failure` until each line is done, and a pin bump to a '
            f'release with this check cannot be green.')
        acceptance = (
            'Every line is ticked: the named file grants each missing permission, and '
            '`helpers/caller_permissions.py --workflow release.yml --workflows-dir '
            '.crate-workflows/.github/workflows --callers .github/workflows` reports 0 findings '
            "on the repository's default branch.")
    else:
        driver = (
            f'`check / standalone` runs the `{check}` check (`helpers/{check}.py`, ceiling 0, no '
            f'baseline). The list below names {count} refused {caller}, last written {today} UTC. '
            f"A pin bump cannot be green until each line's names are changed.")
        prose = (', and `helpers/service_model.py --prose` over its non-exempt tracked files '
                 'reports 0 refused lines') if check == 'service_model' else ''
        acceptance = (
            f"Every line is ticked: `check / standalone`'s naming step passes on each "
            f"repository's main, with `helpers/{check}.py --manifest <manifest>` over the crate's "
            f'non-exempt `.rs` files reporting 0 refused names for each manifest the census '
            f'judged{prose}, the other naming checks report 0 refused names, and the '
            f"repository's own checks pass.")
    details = ('Filed by the caller census (`helpers/check_census.py`); a later census rewrites '
               'this list, or closes this issue when it refuses no caller.')
    if judged:
        named = ', '.join(f'`{name}` at `{sha}`' for name, sha in judged)
        details += (f'\n\nRefused callers judged in this run, at their default branches on '
                    f'{today} UTC: {named}.')
    scope = ("One checklist line for each affected repository, with the file and the change. The "
             "fix goes in the pull request that moves the repository's `crate-workflows` pin; the "
             "lane comments `<owner>/<repo>: <pull request URL>` on this issue when it arms, and "
             "the owner of the repository that holds this issue ticks the line once that pull "
             "request has merged.")
    scope_lines = '\n'.join(lines)
    look_again = (datetime.date.fromisoformat(today) + datetime.timedelta(days=7)).isoformat()
    wait = CHECKLIST_WAIT.format(look_again=look_again)
    return (
        f'{marker(check)}\n\n'
        f'### Customer\n\n'
        f'The maintainers of the crate repositories whose workflows call `{repo}`, and the lanes '
        f"that move each repository's `crate-workflows` pin.\n\n"
        f'### Driver\n\n'
        f'{driver}\n\n'
        f'### Scope\n\n'
        f'{scope}\n\n'
        f'{scope_lines}\n\n'
        f'### Acceptance\n\n'
        f'{acceptance}\n\n'
        f'### Dependencies\n\n'
        f'none\n\n'
        f'### Details\n\n'
        f'{details}\n\n'
        f'{wait}'
    )


def issue_body(check, template_repository, count, sha, findings, manifests):
    """The issue body, with no trailing newline, exactly as the specification gives it."""
    if check == 'caller_permissions':
        noun = 'finding' if count == 1 else 'findings'
        worked = 'it is' if count == 1 else 'they are'
        bullets = '\n'.join(findings_bullets(findings, check))
        return (
            f'{marker(check)}\n\n'
            f'**Customer:** The repository whose release workflow grants less than the pinned '
            f'release workflow asks, and the owners of the permissions it refuses.\n\n'
            f'**Driver:** `check / supply-chain` runs `helpers/caller_permissions.py` for '
            f'`release.yml`. At the caller\'s default branch (`{sha}`) it refuses {count} caller '
            f'permission {noun}. A release dispatch ends in `startup_failure` until {worked} fixed, '
            f'and a pin bump to a release with this check cannot be green.\n\n'
            f'**Scope:** Grant each missing permission in the named file and job, so the job grants '
            f'at least what the pinned `release.yml` asks for. Change no other workflow.\n\n'
            f'{bullets}\n\n'
            f'**Acceptance:** `check / supply-chain`\'s caller permission step passes on the '
            f'repository\'s main: `helpers/caller_permissions.py --workflow release.yml '
            f'--workflows-dir .crate-workflows/.github/workflows --callers .github/workflows` '
            f'reports 0 findings, and the repository\'s own checks pass.\n\n'
            f'**Dependencies:** none.\n\n'
            f'Filed by the caller census (`helpers/check_census.py`); a later census rewrites this '
            f'list, or closes this issue when it refuses no finding.'
        )
    noun = 'name' if count == 1 else 'names'
    worked = 'it is' if count == 1 else 'they are'
    commands = ', '.join(f'`helpers/{check}.py --manifest {manifest}`'
                         for manifest in manifests or ['Cargo.toml'])
    prose = (', and `helpers/service_model.py --prose` over its non-exempt tracked files reports 0 '
             'refused lines') if check == 'service_model' else ''
    if check == 'error_names':
        scope = ('Rename each type to end in `Error` and each variant to open with `Duplicate`, or '
                 'keep a name with one `<path> <name> <reason>` line in '
                 '`.github/error-name-exemptions`; no other name changes.')
    else:
        scope = ('Rename each name the check refuses, by the standing naming rule: the '
                 'replacement names the role, or uses `_0` and `_1` where no role exists. No '
                 'exemption is added, and no other name changes.')
    done = 'renamed'
    if check == 'register_names' and any(found['kind'] == 'kept' for found in findings):
        scope += (' Remove each stale entry the list names from '
                  '`.github/register-name-exemptions`.')
        done = 'renamed or its stale entry removed'
    bullets = '\n'.join(findings_bullets(findings, check))
    return (
        f'{marker(check)}\n\n'
        f'**Customer:** The repository whose workflows call `{template_repository}`, and the '
        f'owners of the names the `{check}` check refuses.\n\n'
        f'**Driver:** `check / standalone` runs the `{check}` check (`helpers/{check}.py`, ceiling '
        f'0, no baseline). At `origin/main` (`{sha}`) it refuses {count} {noun}. A pin bump cannot '
        f'be green until {worked} {done}.\n\n'
        f'**Scope:** {scope}\n\n'
        f'{bullets}\n\n'
        f'**Acceptance:** `check / standalone`\'s naming step passes on the crate\'s main: '
        f'{commands} over the crate\'s non-exempt `.rs` files reports 0 refused names for each '
        f'manifest the census judged{prose}, the other naming checks report 0 refused names, and '
        f'the crate\'s own checks pass.\n\n'
        f'**Dependencies:** none.\n\n'
        f'Filed by the caller census (`helpers/check_census.py`); a later census rewrites this '
        f'list, or closes this issue when it refuses no name.'
    )


def file_issue(api, caller, findings, check, version, template, sha, out=None, err=None):
    """Open, leave, or rewrite the caller's issue; return its number."""
    out, err = out or sys.stdout, err or sys.stderr
    repo = caller['repo']
    labels = ensure_label(api, repo, LABEL, LABEL_COLOR, LABEL_DESCRIPTION, err)
    existing = open_issue(api, repo, check, trusted_author=True)
    title = issue_title(check, len(findings), version)
    body = issue_body(check, template['repository'], len(findings), sha, findings,
                      caller['manifests'])
    if existing is None:
        got = api('POST', f'repos/{repo}/issues',
                  {'title': title, 'body': body, 'labels': labels}) or {}
        number = got.get('number')
        native_priority.set_priority(api, repo, number, 'medium', 'filed by the caller census')
        print(f'check-census: {repo}: opened issue #{number}', file=out)
        return number
    number = existing['number']
    old_bullets = scope_bullets(existing.get('body'))
    if old_bullets == findings_bullets(findings, check):
        if (existing.get('body') or '') == body and existing.get('title') == title:
            print(f'check-census: {repo}: issue #{number} already lists these names; left as it is',
                  file=out)
            return number
        api('PATCH', f'repos/{repo}/issues/{number}', {'title': title, 'body': body})
        print(f'check-census: {repo}: issue #{number} lists the same names; refreshed', file=out)
        return number
    api('PATCH', f'repos/{repo}/issues/{number}', {'title': title, 'body': body})
    api('POST', f'repos/{repo}/issues/{number}/comments',
        {'body': 'The census changed the list above.'})
    print(f'check-census: {repo}: updated issue #{number}', file=out)
    return number


def file_checklist_issue(api, repo, check, version, results, own, today, replace_owners,
                         out=None, err=None):
    """Open, leave, refresh or rewrite the template repository's checklist issue; return its number.
    `replace_owners` names the lowercase owners whose old checklist lines this run replaces; a line
    of any other owner is kept."""
    out, err = out or sys.stdout, err or sys.stderr
    existing = open_issue(api, repo, check, trusted_author=True)
    entries = {}
    if existing is not None:
        for bullet in scope_bullets(existing.get('body')):
            found = CHECKLIST_BULLET.match(bullet)
            if found:
                name = found.group(1)
                owner = name.split('/', 1)[0].lower()
                if owner not in replace_owners:
                    entries[name] = bullet
    for result in results:
        caller_repo = result['caller']['repo']
        key = caller_repo.lower()
        for old_key in [name for name in entries if name.lower() == key]:
            del entries[old_key]
        if result['findings'] and key not in own:
            entries[caller_repo] = checklist_line(check, caller_repo, result['findings'])
    lines = [entries[key] for key in sorted(entries)]
    judged = [(result['caller']['repo'], result['sha']) for result in results
              if result['findings'] and result['caller']['repo'].lower() not in own]
    if not lines:
        if existing is None:
            print(f'check-census: {repo}: no checklist issue is open', file=out)
            return None
        number = existing['number']
        if any(result['findings'] for result in results):
            text = 'No caller is left for this checklist; each refused caller has its own issue. Closing.'
        else:
            text = 'This census refuses no caller; closing.'
        api('POST', f'repos/{repo}/issues/{number}/comments', {'body': text})
        api('PATCH', f'repos/{repo}/issues/{number}',
            {'state': 'closed', 'state_reason': 'completed'})
        print(f'check-census: {repo}: closed checklist issue #{number}', file=out)
        return None
    title = checklist_title(check, version)
    body = checklist_body(check, repo, lines, judged, today)
    if existing is None:
        got = api('POST', f'repos/{repo}/issues',
                  {'title': title, 'body': body}) or {}
        number = got.get('number')
        native_priority.set_priority(api, repo, number, 'medium', 'filed by the caller census')
        api('POST', f'repos/{repo}/issues/{number}/comments',
            {'body': 'Blocked: waits until every line is ticked.'})
        print(f'check-census: {repo}: opened checklist issue #{number}', file=out)
        return number
    number = existing['number']
    if scope_bullets(existing.get('body')) == lines:
        if (existing.get('body') or '') == body and existing.get('title') == title:
            print(f'check-census: {repo}: checklist issue #{number} already lists these callers; '
                  f'left as it is', file=out)
            return number
        api('PATCH', f'repos/{repo}/issues/{number}', {'title': title, 'body': body})
        print(f'check-census: {repo}: checklist issue #{number} lists the same callers; refreshed',
              file=out)
        return number
    api('PATCH', f'repos/{repo}/issues/{number}', {'title': title, 'body': body})
    api('POST', f'repos/{repo}/issues/{number}/comments',
        {'body': 'The census changed the list above.'})
    print(f'check-census: {repo}: updated checklist issue #{number}', file=out)
    return number


def close_issue(api, repo, check, out=None):
    """Close the caller's open issue when this census refuses no name; return its number or None."""
    out = out or sys.stdout
    existing = open_issue(api, repo, check)
    if existing is None:
        print(f'check-census: {repo}: no issue is open', file=out)
        return None
    number = existing['number']
    text = ('This census refuses no finding; closing.' if check == 'caller_permissions'
            else 'This census refuses no name; closing.')
    api('POST', f'repos/{repo}/issues/{number}/comments', {'body': text})
    api('PATCH', f'repos/{repo}/issues/{number}',
        {'state': 'closed', 'state_reason': 'completed'})
    print(f'check-census: {repo}: closed issue #{number}', file=out)
    return number


def note_entry(repo, number, kind=None, template_repository=None):
    """One refused caller as the notes name it: an issue link when it has a number, else a span."""
    if number is None:
        return f'`{repo}`'
    target = template_repository if kind == 'checklist' else repo
    return f'[{target}#{number}](https://github.com/{target}/issues/{number})'


def write_notes(path, check, count, refused, today, template_repository, out=None):
    """Write the release-notes bullet for this run; return the text."""
    out = out or sys.stdout
    if refused:
        names = ', '.join(note_entry(repo, number, kind, template_repository)
                          for repo, number, kind, failed in refused)
        refuse = 'caller' if len(refused) == 1 else 'callers'
        any_failed = any(failed for repo, number, kind, failed in refused)
        if all(kind is None for repo, number, kind, failed in refused):
            sentence = f'It refuses {len(refused)} {refuse}: {names}.'
        elif any_failed:
            sentence = f'It refuses {len(refused)} {refuse}: {names}.'
        elif all(kind == 'checklist' for repo, number, kind, failed in refused):
            link = note_entry(refused[0][0], refused[0][1], 'checklist', template_repository)
            sentence = f'It refuses {len(refused)} {refuse}: {link}, one checklist line per caller.'
        elif all(kind == 'own' for repo, number, kind, failed in refused):
            kind_label = ('permission issue' if check == 'caller_permissions'
                          else 'rename issue')
            sentence = f'It refuses {len(refused)} {refuse}, each with a {kind_label}: {names}.'
        else:
            checklist = next(entry for entry in refused if entry[2] == 'checklist')
            link = note_entry(checklist[0], checklist[1], 'checklist', template_repository)
            own_links = ', '.join(
                note_entry(repo, number, 'own', template_repository)
                for repo, number, kind, failed in refused if kind == 'own')
            sentence = (f'It refuses {len(refused)} {refuse}: checklist {link}; own issues: '
                        f'{own_links}.')
        text = (f'- The `{check}` caller census covered {count} caller repositories on their main '
                f'on {today} UTC. {sentence}')
        if any_failed:
            unfiled = [repo for repo, number, kind, failed in refused if failed]
            text += f' No issue was filed for {", ".join(f"`{repo}`" for repo in unfiled)}.'
    else:
        text = (f'- The `{check}` caller census covered {count} caller repositories on their main '
                f'on {today} UTC and refused none.')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text + '\n')
    print(f'check-census: notes for the release are in {path}', file=out)
    return text


def census(args, api, fetch, today, out=None, err=None):
    """Run one census and return its exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    if args.check not in CHECKS:
        print(f'check-census: unknown check {args.check}; known checks: {", ".join(CHECKS)}',
              file=err)
        return 2
    if not args.org and not args.repo:
        print('check-census: --org OWNER is required when --repo is not given; the settings tables '
              'no longer name the organizations', file=err)
        return 2
    try:
        settings = organization.read_settings(args.settings)
        template = organization.template_from(settings, args.settings)
    except organization.OrganizationError as e:
        print(f'check-census: {e}', file=err)
        return 2
    try:
        callers = discover(api, template, served(settings, template, args.org), args.workflow,
                           args.repo, out)
    except (ApiError, CensusError) as e:
        print(f'check-census: {e}', file=err)
        return 2
    if args.work:
        try:
            workspace = tempfile.mkdtemp(prefix='check-census-', dir=args.work)
        except OSError as e:
            print(f'check-census: --work {args.work}: {e}', file=err)
            return 2
        cleanup = lambda: shutil.rmtree(workspace, ignore_errors=True)  # noqa: E731
    else:
        holder = tempfile.TemporaryDirectory()
        workspace, cleanup = holder.name, holder.cleanup
    results, errors = [], []
    try:
        for caller in callers:
            dest = os.path.join(workspace, caller['repo'].replace('/', '-'))
            try:
                sha = fetch(caller['repo'], caller['branch'], dest)
                if args.check == 'caller_permissions':
                    findings = judge_caller_permissions(caller['repo'], dest)
                else:
                    findings = []
                    for manifest in caller['manifests']:
                        findings += [found for found in judge_manifest(caller['repo'], dest,
                                                                       manifest, args.check)
                                     if found.get('kind') != 'kept' or found not in findings]
            except CensusError as e:
                errors.append(str(e))
                continue
            results.append({'caller': caller, 'sha': sha, 'findings': findings})
    finally:
        cleanup()
    for result in results:
        repo, sha, findings = result['caller']['repo'], result['sha'], result['findings']
        if findings and args.check == 'caller_permissions':
            print(f'check-census: {repo} ({sha}): refused {len(findings)} finding(s)', file=out)
            for found in findings:
                print(f'  - {found["message"]}', file=out)
        elif findings:
            print(f'check-census: {repo} ({sha}): refused {len(findings)} name(s)', file=out)
            for found in findings:
                print(f'  - {found["file"]}:{found["line"]} {found["kind"]} {found["name"]}',
                      file=out)
        else:
            print(f'check-census: {repo} ({sha}): passes', file=out)
    if errors:
        for message in errors:
            print(f'check-census: {message}', file=err)
        return 2
    refused, failed = [], False
    if args.file_issue:
        own = {name.lower() for name in args.own_issue}
        known = {result['caller']['repo'].lower() for result in results}
        for name in args.own_issue:
            if name.lower() not in known:
                print(f'check-census: --own-issue {name} names no caller in this run', file=err)
                return 2
        for result in results:
            repo = result['caller']['repo']
            if not result['findings'] or repo.lower() in own:
                continue
            try:
                existing = open_issue(api, repo, args.check, trusted_author=True)
            except ApiError as e:
                print(f'::error:: check-census: own issue not read for {repo}: {e}', file=err)
                failed = True
                continue
            if existing is not None:
                own.add(repo.lower())
        for result in results:
            caller, findings = result['caller'], result['findings']
            repo = caller['repo']
            if not findings or repo.lower() not in own:
                continue
            try:
                number = file_issue(api, caller, findings, args.check, args.version, template,
                                    result['sha'], out, err)
            except ApiError as e:
                print(f'::error:: check-census: issue not filed for {repo}: {e}', file=err)
                failed = True
                own.discard(repo.lower())
                continue
            refused.append((repo, number, 'own', False))
        replace_owners = set() if args.repo else {org.lower() for org in args.org}
        checklist_number = None
        if results:
            try:
                checklist_number = file_checklist_issue(
                    api, template['repository'], args.check, args.version, results, own, today,
                    replace_owners, out, err)
            except ApiError as e:
                print(f'::error:: check-census: checklist issue not filed in '
                      f'{template["repository"]}: {e}', file=err)
                failed = True
                checklist_number = None
        for result in results:
            repo = result['caller']['repo']
            if result['findings'] and repo.lower() not in own:
                refused.append((repo, checklist_number, 'checklist', checklist_number is None))
        for result in results:
            if result['findings']:
                continue
            repo = result['caller']['repo']
            try:
                close_issue(api, repo, args.check, out)
            except ApiError as e:
                print(f'::error:: check-census: issue not closed for {repo}: {e}', file=err)
                failed = True
    else:
        for result in results:
            if result['findings']:
                refused.append((result['caller']['repo'], None, None, False))
    if args.notes_file:
        write_notes(args.notes_file, args.check, len(results), refused, today,
                    template['repository'], out)
    if args.file_issue:
        return 1 if failed else 0
    return 1 if any(result['findings'] for result in results) else 0


def main(argv, api=gh_api, fetch=None, today=None):
    """Parse the command line and run it; `api`, `fetch` and `today` are the selftest's seams."""
    if argv[:1] == ['--selftest']:
        return selftest()
    parser = argparse.ArgumentParser(prog='check_census.py')
    sub = parser.add_subparsers(dest='command', required=True)
    census_parser = sub.add_parser('census', help='census one check over every caller')
    census_parser.add_argument('--check', required=True, help='the check to census')
    census_parser.add_argument('--workflow', default='check.yml',
                               help='the template workflow that runs the check')
    census_parser.add_argument('--org', action='append', default=[],
                               help='census this organization; repeatable')
    census_parser.add_argument('--repo', action='append', default=[],
                               help='census only this OWNER/NAME repository; repeatable')
    census_parser.add_argument('--own-issue', action='append', default=[],
                               help='file this refused caller\'s own issue instead of a checklist '
                                    'line; repeatable')
    census_parser.add_argument('--version', help='the release name, such as v34, for issue titles')
    census_parser.add_argument('--work', help='a directory to clone below instead of a temporary one')
    census_parser.add_argument('--file-issue', action='store_true',
                               help='open or update the checklist issue for the refused callers')
    census_parser.add_argument('--notes-file', help='write the release-notes bullet to this file')
    census_parser.add_argument('--settings', default=organization.SETTINGS,
                               help='the settings file that names the served organizations')
    args = parser.parse_args(argv)
    if today is None:
        today = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
    return census(args, api, fetch or default_fetch, today)


# The selftest's fixtures. Each is a local git repository, made here, read by a fake API and a fake
# fetch: no network, no remote, no cargo.


def fixture_git(path):
    """Initialize `path` as a git repository and commit every file in it."""
    for args in (['init', '-q', '-b', 'main', path],
                 ['-C', path, 'add', '-A'],
                 ['-C', path, '-c', 'user.name=census', '-c', 'user.email=census@example.com',
                  '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'fixture']):
        done = subprocess.run(['git'] + args, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise CensusError(f'fixture git {args[0]} failed: {last_line(done.stderr)}')


def fixture_commit(path):
    """Commit the working tree's changes in a fixture repository."""
    for args in (['-C', path, 'add', '-A'],
                 ['-C', path, '-c', 'user.name=census', '-c', 'user.email=census@example.com',
                  '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'change']):
        done = subprocess.run(['git'] + args, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise CensusError(f'fixture git {args[-1]} failed: {last_line(done.stderr)}')


def fake_workflow(template='example/template', workflow='check.yml', manifest=None):
    """A caller's workflow text that calls the template's workflow."""
    text = ('name: check\non: [push, pull_request]\njobs:\n  check:\n'
            f'    uses: {template}/.github/workflows/{workflow}@0123456789abcdef # v1\n')
    if manifest:
        text += f'    with:\n      manifest-path: {manifest}\n'
    return text


CALLER = ('[package]\nname = "caller"\nversion = "0.1.0"\nedition = "2021"\n\n'
          '[dependencies]\n')
CLEAN = '[package]\nname = "clean"\nversion = "0.1.0"\nedition = "2021"\n'


class FakeApi:
    """A stand-in for `gh_api` over fixtures: organization listings, contents, labels and issues."""

    def __init__(self):
        self.orgs = {}
        self.repos = {}
        self.workflows = {}
        self.labels = set()
        self.issues = {}
        self.comments = {}
        self.deny = set()
        self.calls = []

    def writes(self):
        return [call for call in self.calls if call[0] != 'GET']

    def find(self, full, number):
        for item in self.issues.get(full, []):
            if item['number'] == number:
                return item
        return None

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        for denied_method, denied_prefix in self.deny:
            if method == denied_method and path.startswith(denied_prefix):
                raise ApiError(f'{method} {path}: HTTP 403 Resource not accessible by integration')
        if method == 'POST' and path == 'graphql':
            query = (body or {}).get('query')
            variables = (body or {}).get('variables') or {}
            if query == native_priority.PRIORITY_QUERY:
                full = f"{variables['owner']}/{variables['name']}"
                field = {'id': 'FIELD_PRIORITY', 'name': 'Priority',
                         'options': [{'id': 'OPT_' + option.upper(), 'name': option}
                                     for option in ('Urgent', 'High', 'Medium', 'Low')]}
                return {'data': {
                    'organization': {'issueFields': {'nodes': [field]}},
                    'repository': {'issue': {'id': f"I_{full}#{variables['number']}"}}}}
            if query == native_priority.SET_PRIORITY_MUTATION:
                full, _, number = variables['issue'][len('I_'):].rpartition('#')
                item = self.find(full, int(number))
                option = variables['option']
                level = (option[len('OPT_'):].capitalize()
                         if option.startswith('OPT_') else option)
                if item is not None:
                    item['priority'] = level
                return {}
            raise ApiError(f'POST {path}: unknown query')
        if path.startswith('orgs/') and '/repos?' in path:
            org = path[len('orgs/'):path.index('/repos?')]
            query = path[path.index('?') + 1:]
            page = int(re.search(r'[?&]page=(\d+)', query).group(1))
            items = self.orgs.get(org, [])
            return items[(page - 1) * 100:page * 100]
        if not path.startswith('repos/'):
            raise ApiError(f'{method} {path}: no such path')
        parts = path[len('repos/'):].split('/')
        if len(parts) < 2:
            raise ApiError(f'{method} {path}: no such path')
        full = parts[0] + '/' + parts[1]
        tail, _, query = '/'.join(parts[2:]).partition('?')
        if not tail:
            entry = self.repos.get(full)
            if entry is None:
                raise ApiError(f'{method} {path}: HTTP 404', missing=True)
            return dict(entry, full_name=full)
        if tail.startswith('contents/.github/workflows'):
            name = tail[len('contents/.github/workflows'):].lstrip('/')
            if name:
                text = self.workflows.get(full, {}).get(name)
                if text is None:
                    raise ApiError(f'{method} {path}: HTTP 404', missing=True)
                return {'name': name, 'type': 'file',
                        'content': base64.b64encode(text.encode()).decode()}
            files = self.workflows.get(full)
            if files is None:
                raise ApiError(f'{method} {path}: HTTP 404', missing=True)
            return [{'name': name, 'type': 'file'} for name in sorted(files)]
        found = re.fullmatch(r'labels/([^/]+)', tail)
        if found and method == 'GET':
            label = found.group(1)
            if (full, label) not in self.labels:
                raise ApiError(f'{method} {path}: HTTP 404', missing=True)
            return {'name': label}
        if tail == 'labels' and method == 'POST':
            self.labels.add((full, body['name']))
            return {'name': body['name']}
        if tail == 'issues':
            if method == 'GET':
                page = int(re.search(r'[?&]page=(\d+)', query).group(1)) if 'page=' in query else 1
                items = [item for item in self.issues.get(full, []) if item['state'] == 'open']
                return items[(page - 1) * 100:page * 100]
            if method == 'POST':
                numbers = [item['number'] for item in self.issues.get(full, [])]
                number = (max(numbers) if numbers else 0) + 1
                item = {'number': number, 'title': body['title'], 'body': body['body'],
                        'state': 'open', 'author_association': 'OWNER', 'priority': None,
                        'labels': [{'name': name} for name in body.get('labels') or []]}
                self.issues.setdefault(full, []).append(item)
                return item
        found = re.fullmatch(r'issues/(\d+)', tail)
        if found:
            item = self.find(full, int(found.group(1)))
            if item is None:
                raise ApiError(f'{method} {path}: HTTP 404', missing=True)
            if method == 'PATCH':
                item.update(body)
            return item
        found = re.fullmatch(r'issues/(\d+)/comments', tail)
        if found and method == 'POST':
            self.comments.setdefault(full, []).append(body['body'])
            return {'id': len(self.comments[full])}
        found = re.fullmatch(r'issues/(\d+)/labels', tail)
        if found and method == 'POST':
            item = self.find(full, int(found.group(1)))
            if item is None:
                raise ApiError(f'{method} {path}: HTTP 404', missing=True)
            have = {label['name'] for label in item['labels']}
            for name in body.get('labels') or []:
                if name not in have:
                    item['labels'].append({'name': name})
                    have.add(name)
            return item['labels']
        raise ApiError(f'{method} {path}: no such path')


def selftest():
    """Prove discovery, judging, filing and the notes over fixtures; print ok and exit 0."""
    failures = []
    record = 'Priority set to medium: filed by the caller census.'

    def want(condition, message):
        if not condition:
            failures.append(message)
            print(f'check_census selftest: {message}', file=sys.stderr)

    def run(argv, api, fetch, root):
        if '--org' not in argv and '--repo' not in argv:
            argv = argv + ['--org', 'example']
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv + ['--settings', os.path.join(root, 'settings.json')],
                        api=api, fetch=fetch, today='2026-12-21')
        return code, out.getvalue(), err.getvalue()

    with tempfile.TemporaryDirectory() as root:
        fixtures = os.path.join(root, 'fixtures')
        os.makedirs(fixtures)
        settings = {'template': {'organization': 'example',
                                 'repository': 'example/template',
                                 'repositories_elsewhere': ['other/elsewhere']}}
        with open(os.path.join(root, 'settings.json'), 'w', encoding='utf-8') as handle:
            json.dump(settings, handle)
        api = FakeApi()
        api.orgs = {'example': [], 'other': []}
        repos = {}

        def add(full, files, workflows, private=False, archived=False, listed=True):
            path = os.path.join(fixtures, full.replace('/', '--'))
            os.makedirs(path, exist_ok=True)
            for rel, text in files.items():
                target = os.path.join(path, rel)
                os.makedirs(os.path.dirname(target) or path, exist_ok=True)
                with open(target, 'w', encoding='utf-8') as handle:
                    handle.write(text)
            fixture_git(path)
            repos[full] = path
            api.repos[full] = {'default_branch': 'main', 'private': private,
                               'archived': archived}
            api.workflows[full] = workflows
            if listed:
                api.orgs[full.split('/')[0]].append(
                    {'full_name': full, 'default_branch': 'main', 'private': private,
                     'archived': archived})

        add('example/template', {'README.md': 'the template\n'},
            {'check.yml': fake_workflow()})
        add('example/caller', {'Cargo.toml': CALLER,
                                    'src/lib.rs': 'pub fn second_boot() {}\n'},
            {'check.yml': fake_workflow()})
        add('example/caller_member', {'Cargo.toml': CALLER,
                                           'member/Cargo.toml': CALLER,
                                           'member/src/lib.rs': 'pub fn second_word() {}\n'},
            {'check.yml': fake_workflow(manifest='member/Cargo.toml')})
        add('example/clean', {'Cargo.toml': CLEAN, 'src/lib.rs': 'pub fn start() {}\n'},
            {'check.yml': fake_workflow()})
        add('example/exempt', {'Cargo.toml': CALLER,
                                    'src/lib.rs': 'pub fn second_boot() {}\n',
                                    '.github/name-exemptions': 'second_boot a fixture name\n'},
            {'check.yml': fake_workflow()})
        add('example/exempt_paths', {'Cargo.toml': CALLER,
                                          'src/lib.rs': 'pub fn second_boot() {}\n',
                                          '.github/naming-exempt-paths':
                                          'src/lib.rs another project owns this file\n'},
            {'check.yml': fake_workflow()})
        add('example/service', {'Cargo.toml': CLEAN,
                                     'src/lib.rs': 'pub fn start() {}\n',
                                     'README.md': 'a daemon is here\nsecond line\n'},
            {'check.yml': fake_workflow()})
        add('example/no_workflows', {'README.md': 'no workflows here\n'}, {})
        add('example/comment_only', {'README.md': 'comment only\n'},
            {'check.yml': '# uses: example/template/.github/workflows/check.yml@0123456\n'
                          'name: none\non: [push]\njobs: {}\n'})
        add('example/other_workflow', {'Cargo.toml': CLEAN,
                                            'src/lib.rs': 'pub fn start() {}\n'},
            {'proofs.yml': fake_workflow(workflow='proofs.yml')})
        add('example/private_caller', {'Cargo.toml': CALLER},
            {'check.yml': fake_workflow()}, private=True)
        add('example/archived_caller', {'Cargo.toml': CALLER},
            {'check.yml': fake_workflow()}, archived=True)
        add('example/unreachable', {'README.md': 'a caller the fetch fails for\n'},
            {'check.yml': fake_workflow()})
        add('example/refused', {'Cargo.toml': CALLER,
                                     'src/lib.rs': 'pub fn second_boot() {}\n'},
            {'check.yml': fake_workflow()})
        add('example/broken_exemptions', {'Cargo.toml': CALLER,
                                               'src/lib.rs': 'pub fn second_boot() {}\n',
                                               '.github/name-exemptions': 'second_boot\n'},
            {'check.yml': fake_workflow()})
        add('other/elsewhere', {'Cargo.toml': CALLER,
                                 'src/lib.rs': 'pub fn start() {}\n'},
            {'check.yml': fake_workflow()})
        add('other/plain', {'README.md': 'no call\n'}, {})
        permission_caller = (
            'name: release\non:\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n'
            '  release:\n    permissions:\n      contents: read\n      id-token: write\n'
            '    uses: example/template/.github/workflows/release.yml@0123456789abcdef # v1\n')
        permission_clean_caller = permission_caller.replace(
            '      id-token: write\n', '      actions: write\n      id-token: write\n')
        add('example/permission_refused',
            {'Cargo.toml': CLEAN, 'src/lib.rs': 'pub fn start() {}\n',
             '.github/workflows/check.yml': fake_workflow(),
             '.github/workflows/release.yml': permission_caller},
            {'check.yml': fake_workflow(), 'release.yml': permission_caller})
        add('example/permission_clean',
            {'Cargo.toml': CLEAN, 'src/lib.rs': 'pub fn start() {}\n',
             '.github/workflows/check.yml': fake_workflow(),
             '.github/workflows/release.yml': permission_clean_caller},
            {'check.yml': fake_workflow(), 'release.yml': permission_clean_caller})
        stale_exemption = 'src/lib.rs GONE_CONFIGURATION 2026-01-01 the rule was relaxed\n'
        add('example/register_stale_only',
            {'Cargo.toml': CLEAN,
             'src/lib.rs': 'pub const CONTROL_REGISTER: u64 = 0x00;\n',
             '.github/register-name-exemptions': stale_exemption},
            {'check.yml': fake_workflow()})
        add('example/register_stale_refused',
            {'Cargo.toml': CLEAN,
             'src/lib.rs': 'pub const OTHER_OFFSET: usize = 0x1004;\n',
             '.github/register-name-exemptions': stale_exemption},
            {'check.yml': fake_workflow()})
        add('example/register_stale_workspace',
            {'Cargo.toml': CLEAN,
             'src/lib.rs': 'pub const CONTROL_REGISTER: u64 = 0x00;\n',
             'member/Cargo.toml': CLEAN,
             'member/src/lib.rs': 'pub const CONTROL_REGISTER: u64 = 0x00;\n',
             '.github/register-name-exemptions': stale_exemption},
            {'check.yml': fake_workflow(),
             'member-check.yml': fake_workflow(manifest='member/Cargo.toml')})

        def fetch(repo, branch, dest):
            source = repos.get(repo)
            if source is None:
                raise CensusError(f'{repo}: git clone failed: no such repository')
            shutil.copytree(source, dest)
            done = subprocess.run(['git', '-C', dest, 'rev-parse', '--short=7', 'HEAD'],
                                  capture_output=True, text=True, check=False)
            if done.returncode != 0:
                raise CensusError(f'{repo}: git rev-parse failed')
            return done.stdout.strip()

        def failing_fetch(repo, branch, dest):
            if repo == 'example/unreachable':
                raise CensusError(f'{repo}: git clone failed: no such repository')
            return fetch(repo, branch, dest)

        def head_sha(repo):
            done = subprocess.run(['git', '-C', repos[repo], 'rev-parse', '--short=7', 'HEAD'],
                                  capture_output=True, text=True, check=False)
            return done.stdout.strip()

        def reset(state):
            state.issues.clear()
            state.comments.clear()
            state.labels.clear()
            state.calls.clear()

        def write_fixture(repo, rel, text):
            with open(os.path.join(repos[repo], rel), 'w', encoding='utf-8') as handle:
                handle.write(text)
            fixture_commit(repos[repo])

        # 1. Discovery over the fake API.
        template = organization.template_from(settings, 'settings.json')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            callers = discover(api, template, served(settings, template, ['example']),
                               'check.yml', [], out)
        names = [caller['repo'] for caller in callers]
        manifests = {caller['repo']: caller['manifests'] for caller in callers}
        want(names.count('other/elsewhere') == 1, 'an elsewhere entry must yield one caller')
        for excluded in ('example/template', 'example/no_workflows',
                         'example/comment_only', 'example/other_workflow',
                         'example/private_caller', 'example/archived_caller',
                         'other/plain'):
            want(excluded not in names, f'{excluded} must not be a caller')
        for found in ('example/caller', 'example/caller_member', 'example/clean',
                      'example/service', 'other/elsewhere'):
            want(found in names, f'{found} must be a caller')
        want(manifests.get('example/caller') == ['Cargo.toml'],
             'a call with no manifest-path must name Cargo.toml')
        want(manifests.get('example/caller_member') == ['member/Cargo.toml'],
             'a call with manifest-path must name that manifest')
        shown = out.getvalue()
        want('check-census: example/private_caller: skipped (private)' in shown,
             'a private repository must print the skipped (private) line')
        want('check-census: example/archived_caller: skipped (archived)' in shown,
             'an archived repository must print the skipped (archived) line')
        with contextlib.redirect_stdout(io.StringIO()):
            proofs = discover(api, template, served(settings, template, ['example']),
                              'proofs.yml', [])
        proof_names = [caller['repo'] for caller in proofs]
        want(proof_names == ['example/other_workflow'],
             f'--workflow proofs.yml must find only its caller, found {proof_names}')
        want(served(settings, template, ['example', 'beta']) == {'example', 'beta'},
             'served with --org names the given organizations')
        want(served(settings, template) == set(),
             'served without organizations returns an empty set')
        code, shown, errored = run(['census', '--check', 'ordinals', '--org', 'other'],
                                   api, fetch, root)
        want(code == 0, f'a --org other census must exit 0, got {code}: {errored}')
        want('other/elsewhere' in shown and 'example/' not in shown,
             f'--org other must census only the other caller: {shown}')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['census', '--check', 'ordinals',
                         '--settings', os.path.join(root, 'settings.json')],
                        api=api, fetch=fetch, today='2026-12-21')
        want(code == 2 and '--org' in err.getvalue() and
             'check-census: --org OWNER is required when --repo is not given' in err.getvalue(),
             f'a census with neither --org nor --repo must exit 2 naming --org, got '
             f'{code}: {err.getvalue()}')

        def response_api(payload):
            return lambda method, path, body=None: payload

        zero = workflow_text(response_api({'content': '', 'encoding': 'base64', 'size': 0}),
                             'example/caller', 'main', 'check.yml')
        want(zero == '', f'a zero-byte workflow file must decode to an empty string, got {zero!r}')
        for payload, label in (({'name': 'check.yml', 'type': 'file'}, 'no content'),
                               ({'content': '', 'encoding': 'none', 'size': 1048577},
                                'empty content with a nonzero size'),
                               ({'content': base64.b64encode(b'\xff\xfe').decode()},
                                'undecodable content')):
            try:
                workflow_text(response_api(payload), 'example/caller', 'main', 'check.yml')
                want(False, f'workflow_text must raise ApiError for a response with {label}')
            except ApiError as e:
                want('example/caller' in str(e) and 'check.yml' in str(e),
                     f'the {label} error must name the repo and file, got {e}')

        # 2. A finding, a clean crate, an exempt name, an exempt path and the prose run.
        def findings_of(repo, check='ordinals', manifest='Cargo.toml'):
            dest = os.path.join(root, f'dest-{repo.replace("/", "-")}-{check}')
            fetch(repo, 'main', dest)
            return judge_manifest(repo, dest, manifest, check)

        refused = findings_of('example/caller')
        want(len(refused) == 1 and refused[0]['name'] == 'second_boot'
             and refused[0]['file'] == 'src/lib.rs' and refused[0]['line'] == 1
             and refused[0]['kind'] == 'fn',
             f'one finding must name second_boot in src/lib.rs line 1, got {refused}')
        want(findings_of('example/clean') == [], 'a clean crate must yield no finding')
        want(findings_of('example/exempt') == [], 'an exempt name must yield no finding')
        want(findings_of('example/exempt_paths') == [],
             'an exempt path must yield no finding')
        prose = findings_of('example/service', 'service_model')
        want(len(prose) == 1 and prose[0]['file'] == 'README.md' and prose[0]['line'] == 1
             and prose[0]['kind'] == 'prose' and prose[0]['name'] == 'daemon',
             f'service_model must merge one prose finding, got {prose}')
        want(findings_of('example/clean', 'service_model') == [],
             'a clean service_model crate must yield no finding')

        # 3. Report mode, with no write call; a clean run exits 0.
        api.calls.clear()
        code, shown, errored = run(['census', '--check', 'ordinals', '--repo',
                                    'example/caller', '--repo', 'example/clean'],
                                   api, fetch, root)
        want(code == 1, f'report mode with a refusal must exit 1, got {code}: {errored}')
        want('example/caller (' in shown and 'refused 1 name(s)' in shown
             and 'example/clean (' in shown and 'passes' in shown,
             f'report mode must print both callers: {shown}')
        want(api.writes() == [], f'report mode must write nothing, wrote {api.writes()}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--repo',
                                    'example/clean'], api, fetch, root)
        want(code == 0, f'a clean report mode must exit 0, got {code}: {errored}')
        report_notes = os.path.join(root, 'report-notes.md')
        code, shown, errored = run(['census', '--check', 'ordinals', '--repo',
                                    'example/caller', '--notes-file', report_notes],
                                   api, fetch, root)
        want(code == 1, f'a refused report mode with notes must exit 1, got {code}: {errored}')
        report_text = open(report_notes, encoding='utf-8').read()
        want('It refuses 1 caller: `example/caller`.' in report_text,
             f'report mode notes must name the refused caller in a span: {report_text}')
        want('each with a rename issue' not in report_text,
             f'report mode notes must not claim a rename issue: {report_text}')

        # 4. Filing: checklist open, leave, refresh, rewrite, close, the notes and the member paths.
        reset(api)
        notes = os.path.join(root, 'notes.md')
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v34',
                                    '--file-issue', '--repo', 'example/caller', '--repo',
                                    'example/clean', '--notes-file', notes],
                                   api, fetch, root)
        want(code == 0, f'--file-issue must exit 0, got {code}: {errored}')
        opened = api.issues.get('example/template', [])
        want(len(opened) == 1,
             f'one checklist issue must be opened in the template repository, got {opened}')
        want(not api.issues.get('example/caller'),
             'no issue must be opened in the refused caller')
        caller_line = ('- [ ] `example/caller`: in `src/lib.rs`, rename the fn `second_boot` '
                       '(line 1) by the standing naming rule')
        wait_line = ('Waits for: every checklist line ticked; the repository owner looks again '
                     '2026-12-28.')
        if opened:
            issue = opened[0]
            want(issue['title'] ==
                 'Checklist: ordinals names refused by crate-workflows v34, one line per affected '
                 'repository',
                 f'the checklist title must name the check and release, got {issue["title"]}')
            want(issue['body'].splitlines()[0] == '<!-- check-census: ordinals -->',
                 'the checklist body must open with the marker')
            for heading in ('### Customer', '### Driver', '### Scope', '### Acceptance',
                            '### Dependencies', '### Details'):
                want(heading in issue['body'], f'the checklist body must carry {heading}')
            want(issue.get('priority') == 'Medium',
                 f'the checklist issue must have Priority set to Medium, got {issue.get("priority")}')
            want(issue['labels'] == [],
                 f'the checklist must carry no label, got {issue["labels"]}')
            want(wait_line in issue['body'],
                 f'the checklist must carry the wait line, got {issue["body"]}')
            want(not any(path.startswith('repos/example/template/labels')
                         for _method, path, _body in api.calls),
                 f'the checklist must touch no label, got {api.calls}')
            want(api.comments.get('example/template') ==
                 [record, 'Blocked: waits until every line is ticked.'],
                 f'the checklist must carry the record and blocked comments, got '
                 f'{api.comments.get("example/template")}')
            want(caller_line in issue['body'],
                 f'the checklist scope must carry the caller line: {issue["body"]}')
            want('--manifest <manifest>`' in issue['body'] and '--prose' not in issue['body'],
                 'the checklist acceptance line must name the literal manifest and no --prose')
        filed_notes = open(notes, encoding='utf-8').read()
        want('[example/template#1](https://github.com/example/template/issues/1)'
             in filed_notes,
             f'the notes must link the checklist issue: {filed_notes}')
        want('one checklist line per caller' in filed_notes,
             f'the notes must say one checklist line per caller: {filed_notes}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v34',
                                    '--file-issue', '--repo', 'example/caller'],
                                   api, fetch, root)
        want(code == 0, f'a second run must exit 0, got {code}: {errored}')
        want(len(api.issues.get('example/template', [])) == 1
             and api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.'],
             'a second run must open nothing and comment nothing')
        want('already lists these callers; left as it is' in shown,
             f'a second run must say the list is unchanged: {shown}')
        write_fixture('example/caller', 'NOTES.md', 'an unrelated change\n')
        moved_sha = head_sha('example/caller')
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v34',
                                    '--file-issue', '--repo', 'example/caller'],
                                   api, fetch, root)
        want(code == 0, f'the refresh run must exit 0, got {code}: {errored}')
        issue = api.issues['example/template'][0]
        want(f'`example/caller` at `{moved_sha}`' in issue['body'],
             f'the refreshed body must carry the new commit {moved_sha}, got {issue["body"]}')
        want('lists the same callers; refreshed' in shown,
             f'the refresh run must say it refreshed: {shown}')
        want(api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.'],
             f'the refresh run must post no comment, got '
             f'{api.comments.get("example/template")}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v35',
                                    '--file-issue', '--repo', 'example/caller'],
                                   api, fetch, root)
        want(code == 0, f'the version run must exit 0, got {code}: {errored}')
        issue = api.issues['example/template'][0]
        want(issue['title'] ==
             'Checklist: ordinals names refused by crate-workflows v35, one line per affected '
             'repository',
             f'a new --version must refresh the title, got {issue["title"]}')
        want(api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.'],
             f'a version change must post no comment, got '
             f'{api.comments.get("example/template")}')
        write_fixture('example/caller', 'src/lib.rs',
                      'pub fn second_boot() {}\npub fn third_boot() {}\n')
        api.calls.clear()
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v35',
                                    '--file-issue', '--repo', 'example/caller'],
                                   api, fetch, root)
        want(code == 0, f'the rewrite run must exit 0, got {code}: {errored}')
        issue = api.issues['example/template'][0]
        want('third_boot' in issue['body'], 'the rewritten body must carry the second name')
        want('updated checklist issue' in shown,
             f'the rewrite run must say it updated the checklist: {shown}')
        want(api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.',
              'The census changed the list above.'],
             f'one comment must note the change, got '
             f'{api.comments.get("example/template")}')
        want(issue['labels'] == [],
             f'the rewritten checklist must carry no label, got {issue["labels"]}')
        want(wait_line in issue['body'],
             f'the rewritten checklist must carry the wait line, got {issue["body"]}')
        want(not any(path.startswith('repos/example/template/labels')
                     for _method, path, _body in api.calls),
             f'the rewrite must touch no label, got {api.calls}')
        write_fixture('example/caller', 'src/lib.rs', 'pub fn start() {}\n')
        code, shown, errored = run(['census', '--check', 'ordinals', '--version', 'v34',
                                    '--file-issue', '--repo', 'example/caller'],
                                   api, fetch, root)
        want(code == 0, f'the closing run must exit 0, got {code}: {errored}')
        issue = api.issues['example/template'][0]
        want(issue['state'] == 'closed' and issue.get('state_reason') == 'completed',
             f'the checklist must close as completed, got {issue}')
        want('This census refuses no caller; closing.' in api.comments['example/template'],
             'the checklist must carry the closing comment')
        want('closed checklist issue #1' in shown,
             f'the closing run must say it closed the checklist: {shown}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/caller'], api, fetch, root)
        want(code == 0 and 'check-census: example/template: no checklist issue is open' in shown,
             f'a clean caller with no checklist open must say so: {shown}')

        # 4b. A clean caller closes an open marked issue in its own repository.
        reset(api)
        api.issues['example/clean'] = [{
            'number': 1, 'title': 'old checklist', 'state': 'open', 'priority': None,
            'author_association': 'OWNER', 'labels': [],
            'body': '<!-- check-census: ordinals -->\n\nold body'}]
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/clean'], api, fetch, root)
        want(code == 0, f'the clean caller run must exit 0, got {code}: {errored}')
        clean_issue = api.issues['example/clean'][0]
        want(clean_issue['state'] == 'closed'
             and clean_issue.get('state_reason') == 'completed',
             f'a clean caller must close its open marked issue, got {clean_issue}')
        want('This census refuses no name; closing.' in
             api.comments.get('example/clean', []),
             'the clean caller issue must carry the closing comment')
        want('check-census: example/clean: closed issue #1' in shown,
             f'a clean caller must print its closed issue: {shown}')
        want('check-census: example/template: no checklist issue is open' in shown,
             f'a clean caller must say no checklist issue is open: {shown}')

        # 4c. The member caller's checklist line, the service_model checklist, and clean notes.
        reset(api)
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/caller_member'], api, fetch, root)
        want(code == 0, f'the member caller must exit 0, got {code}: {errored}')
        member = api.issues.get('example/template', [])
        want(len(member) == 1, f'one member checklist must be opened, got {member}')
        if member:
            want('- [ ] `example/caller_member`: in `member/src/lib.rs`, rename the fn '
                 '`second_word` (line 1) by the standing naming rule' in member[0]['body'],
                 f'the member checklist line must name its file and name: {member[0]["body"]}')
            want(member[0].get('priority') == 'Medium',
                 f'the member checklist issue must have Priority set to Medium, got '
                 f'{member[0].get("priority")}')
        code, shown, errored = run(['census', '--check', 'service_model', '--file-issue',
                                    '--repo', 'example/service'], api, fetch, root)
        want(code == 0, f'the prose caller must exit 0, got {code}: {errored}')
        service = [item for item in api.issues.get('example/template', [])
                   if item['body'].splitlines()[0] == '<!-- check-census: service_model -->']
        want(len(service) == 1, f'one service_model checklist must be opened, got {service}')
        if service:
            want(service[0]['title'] ==
                 'Checklist: service_model names refused by crate-workflows, one line per '
                 'affected repository',
                 f'the prose checklist title must name service_model, got {service[0]["title"]}')
            want(service[0].get('priority') == 'Medium',
                 f'the service_model checklist issue must have Priority set to Medium, got '
                 f'{service[0].get("priority")}')
            want('`helpers/service_model.py --prose`' in service[0]['body'],
                 'the prose acceptance line must name the prose run')
            want('in `README.md`, replace the wording at line 1' in service[0]['body'],
                 f'the prose line must name the prose finding, got {service[0]["body"]}')
        clean_notes = os.path.join(root, 'clean-notes.md')
        code, shown, errored = run(['census', '--check', 'ordinals', '--repo',
                                    'example/clean', '--notes-file', clean_notes],
                                   api, fetch, root)
        want(code == 0 and 'refused none' in open(clean_notes, encoding='utf-8').read(),
             'the notes must say refused none when no caller is refused')

        # 5. A refused POST to the template: the error line, exit 1 and the notes naming the failure.
        reset(api)
        api.deny.add(('POST', 'repos/example/template/issues'))
        broken_notes = os.path.join(root, 'broken-notes.md')
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/refused', '--notes-file', broken_notes],
                                   api, fetch, root)
        want(code == 1, f'a refused POST must exit 1, got {code}')
        want('::error:: check-census: checklist issue not filed in example/template:'
             in errored,
             f'a refused POST must print the checklist error line, got {errored}')
        broken = open(broken_notes, encoding='utf-8').read()
        want('It refuses 1 caller: `example/refused`.' in broken,
             f'the notes must name the refused caller in a span: {broken}')
        want('No issue was filed for `example/refused`.' in broken,
             f'the notes must say no issue was filed: {broken}')
        want('one checklist line per caller' not in broken,
             f'the notes must not claim a checklist line after a failed filing: {broken}')
        want('each with a rename issue' not in broken,
             f'the notes must not claim a rename issue after a failed filing: {broken}')
        api.deny.discard(('POST', 'repos/example/template/issues'))

        # 6. A caller that cannot be judged exits 2, files nothing; an unknown check exits 2.
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/unreachable'], api, failing_fetch, root)
        want(code == 2 and 'example/unreachable' in errored,
             f'a failed fetch must exit 2 naming the repo, got {code}: {errored}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/broken_exemptions'], api, fetch, root)
        want(code == 2 and 'example/broken_exemptions' in errored,
             f'a malformed exemptions file must exit 2 naming the repo, got {code}: {errored}')
        want(not api.issues.get('example/broken_exemptions'),
             'a caller that cannot be judged must file no issue')
        code, shown, errored = run(['census', '--check', 'unknown'], api, fetch, root)
        want(code == 2 and 'check-census: unknown check unknown' in errored,
             f'an unknown check must exit 2, got {code}: {errored}')

        # 7. --repo censuses only the repositories it names.
        code, shown, errored = run(['census', '--check', 'ordinals', '--repo',
                                    'example/clean'], api, fetch, root)
        want('example/clean' in shown and 'example/caller' not in shown
             and 'other/elsewhere' not in shown,
             f'--repo must census only its repository: {shown}')

        # 8. caller_permissions: a direct judge, the report, a checklist and its rerun.
        refused_dest = os.path.join(root, 'permission-refused-dest')
        fetch('example/permission_refused', 'main', refused_dest)
        got = judge_caller_permissions('example/permission_refused', refused_dest)
        want(len(got) == 1 and '.github/workflows/release.yml' in got[0]['message']
             and "'release'" in got[0]['message'] and 'actions: write' in got[0]['message'],
             f'a refused permission caller must yield one finding naming the file, job and '
             f'permission, got {got}')
        clean_dest = os.path.join(root, 'permission-clean-dest')
        fetch('example/permission_clean', 'main', clean_dest)
        want(judge_caller_permissions('example/permission_clean', clean_dest) == [],
             'a clean permission caller must yield no finding')
        code, shown, errored = run(['census', '--check', 'caller_permissions', '--repo',
                                    'example/permission_refused', '--repo',
                                    'example/permission_clean'], api, fetch, root)
        want(code == 1, f'a permission census with a refusal must exit 1, got {code}: {errored}')
        lines = shown.splitlines()
        want(any(line.startswith('check-census: example/permission_refused (')
                 and 'refused 1 finding(s)' in line for line in lines),
             f'the refused permission caller must print refused 1 finding(s): {shown}')
        want(any(line.startswith('check-census: example/permission_clean (')
                 and line.endswith(': passes') for line in lines),
             f'the clean permission caller must print passes: {shown}')
        reset(api)
        code, shown, errored = run(['census', '--check', 'caller_permissions', '--version', 'v37',
                                    '--file-issue', '--repo', 'example/permission_refused'],
                                   api, fetch, root)
        want(code == 0, f'a permission --file-issue must exit 0, got {code}: {errored}')
        opened = api.issues.get('example/template', [])
        want(len(opened) == 1, f'one permission checklist must be open, got {opened}')
        want(not api.issues.get('example/permission_refused'),
             'a permission checklist must not open an issue in the caller')
        if opened:
            issue = opened[0]
            want(issue['body'].splitlines()[0] == '<!-- check-census: caller_permissions -->',
                 'the permission checklist body must open with the marker')
            want(issue['title'] ==
                 'Checklist: caller permission findings refused by crate-workflows v37, one line '
                 'per affected repository',
                 f'the permission checklist title must name the finding and release, got '
                 f'{issue["title"]}')
            want(issue['labels'] == [],
                 f'the permission checklist must carry no label, got {issue["labels"]}')
            want(wait_line in issue['body'],
                 f'the permission checklist must carry the wait line, got {issue["body"]}')
            for heading in ('### Customer', '### Driver', '### Scope', '### Acceptance',
                            '### Dependencies', '### Details'):
                want(heading in issue['body'],
                     f'the permission checklist body must carry {heading}')
            want(issue.get('priority') == 'Medium',
                 f'the permission checklist issue must have Priority set to Medium, got '
                 f'{issue.get("priority")}')
            want('in `.github/workflows/release.yml`, grant `actions: write` to the `release` job, '
                 'which the pinned `release.yml` asks for' in issue['body'],
                 f'the permission checklist line must name the file, job and permission: '
                 f'{issue["body"]}')
            want('Rename' not in issue['body'],
                 f'the permission checklist body must not ask for a rename: {issue["body"]}')
        want(api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.'],
             f'the permission checklist must carry the record and blocked comments, got '
             f'{api.comments.get("example/template")}')
        api.calls.clear()
        code, shown, errored = run(['census', '--check', 'caller_permissions', '--version', 'v37',
                                    '--file-issue', '--repo', 'example/permission_refused'],
                                   api, fetch, root)
        want(code == 0, f'a permission rerun must exit 0, got {code}: {errored}')
        want(len(api.issues.get('example/template', [])) == 1
             and api.comments.get('example/template') ==
             [record, 'Blocked: waits until every line is ticked.'],
             'the permission rerun must open no issue and post no comment')
        want('already lists these callers; left as it is' in shown,
             f'the permission rerun must say the list is unchanged: {shown}')

        # 8b. The merge scenario: a narrowed run leaves other lines, a full run rebuilds them.
        write_fixture('example/caller', 'src/lib.rs', 'pub fn second_boot() {}\n')
        merge_api = FakeApi()
        merge_api.repos = api.repos
        merge_api.workflows = api.workflows
        merge_api.orgs = {'example': [
            {'full_name': full, 'default_branch': 'main', 'private': False, 'archived': False}
            for full in ('example/caller', 'example/caller_member',
                         'example/clean')], 'other': []}
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue'],
                                   merge_api, fetch, root)
        want(code == 0, f'a full merge census must exit 0, got {code}: {errored}')
        merged = merge_api.issues.get('example/template', [])
        want(len(merged) == 1, f'one merge checklist must be opened, got {merged}')
        if merged:
            scoped = scope_bullets(merged[0]['body'])
            want(len(scoped) == 2 and all(
                line.startswith(f'- [ ] `example/{name}`: ')
                for line, name in zip(scoped, ('caller', 'caller_member'))),
                f'the full checklist must list both refused callers, got {scoped}')
            ticked = scoped[1].replace('- [ ] ', '- [x] ', 1)
            merged[0]['body'] = merged[0]['body'].replace(scoped[1], ticked, 1)
            code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue',
                                        '--repo', 'example/caller'], merge_api, fetch, root)
            want(code == 0, f'a narrowed merge census must exit 0, got {code}: {errored}')
            scoped = scope_bullets(merged[0]['body'])
            want(ticked in scoped, f'a narrowed run must keep the ticked caller_member line, '
                                   f'got {scoped}')
            write_fixture('example/caller', 'src/lib.rs', 'pub fn start() {}\n')
            code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue',
                                        '--repo', 'example/caller'], merge_api, fetch, root)
            want(code == 0, f'the narrowed removal must exit 0, got {code}: {errored}')
            scoped = scope_bullets(merged[0]['body'])
            want(scoped == [ticked] and merged[0]['state'] == 'open',
                 f'a narrowed run must remove only the passing caller line, got {scoped}')
            code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue'],
                                       merge_api, fetch, root)
            want(code == 0, f'the rebuilding merge census must exit 0, got {code}: {errored}')
            scoped = scope_bullets(merged[0]['body'])
            want(len(scoped) == 1 and scoped[0].startswith('- [ ] `example/caller_member`: ')
                 and merged[0]['state'] == 'open',
                 f'a full census must rebuild the list from its own results, got {scoped}')
            write_fixture('example/caller_member', 'member/src/lib.rs',
                          'pub fn start() {}\n')
            code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue'],
                                       merge_api, fetch, root)
            want(code == 0, f'the closing merge census must exit 0, got {code}: {errored}')
            want(merged[0]['state'] == 'closed'
                 and merged[0].get('state_reason') == 'completed'
                 and 'This census refuses no caller; closing.'
                 in merge_api.comments.get('example/template', []),
                 f'the merge checklist must close once every caller passes, got {merged[0]}')

        # 8b2. A run narrowed with --org keeps the other organizations' checklist lines.
        reset(api)
        write_fixture('example/caller', 'src/lib.rs', 'pub fn second_boot() {}\n')
        write_fixture('other/elsewhere', 'src/lib.rs', 'pub fn second_boot() {}\n')
        org_api = FakeApi()
        org_api.repos = api.repos
        org_api.workflows = api.workflows
        org_api.orgs = {
            'example': [
                {'full_name': 'example/caller', 'default_branch': 'main',
                 'private': False, 'archived': False}],
            'other': [
                {'full_name': 'other/elsewhere', 'default_branch': 'main',
                 'private': False, 'archived': False}],
        }
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue'],
                                   org_api, fetch, root)
        want(code == 0, f'a full --org census setup must exit 0, got {code}: {errored}')
        checklist = org_api.issues.get('example/template', [])
        want(len(checklist) == 1, f'one full checklist must be opened, got {checklist}')
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue',
                                    '--org', 'other'], org_api, fetch, root)
        want(code == 0, f'a --org other census must exit 0, got {code}: {errored}')
        lines = scope_bullets(checklist[0]['body'])
        want(any(line.startswith('- [ ] `example/caller`: ') for line in lines),
             f'a --org narrowed run must keep the example/caller line, got {lines}')
        want(checklist[0]['state'] == 'open',
             f'a --org narrowed run must leave the checklist open, got {checklist[0]}')
        write_fixture('other/elsewhere', 'src/lib.rs', 'pub fn start() {}\n')
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue',
                                    '--org', 'other'], org_api, fetch, root)
        want(code == 0, f'a passing --org other census must exit 0, got {code}: {errored}')
        lines = scope_bullets(checklist[0]['body'])
        want(any(line.startswith('- [ ] `example/caller`: ') for line in lines),
             f'a passing --org run must keep the example/caller line, got {lines}')
        want(checklist[0]['state'] == 'open',
             f'a passing --org run must leave the checklist open, got {checklist[0]}')
        write_fixture('example/caller', 'src/lib.rs', 'pub fn start() {}\n')

        # 8b3. A full census of the served organizations drops a stale line and closes the issue.
        close_api = FakeApi()
        close_api.repos = api.repos
        close_api.workflows = api.workflows
        close_api.orgs = {
            'example': [
                {'full_name': 'example/clean', 'default_branch': 'main',
                 'private': False, 'archived': False},
                {'full_name': 'example/archived_caller', 'default_branch': 'main',
                 'private': False, 'archived': True}],
            'other': [],
        }
        close_api.issues['example/template'] = [{
            'number': 1, 'title': 'old checklist', 'state': 'open', 'priority': None,
            'author_association': 'OWNER', 'labels': [],
            'body': '<!-- check-census: ordinals -->\n\n### Scope\n\n'
                    '- [ ] `example/archived_caller`: in `src/lib.rs`, rename the fn '
                    '`second_boot` (line 1) by the standing naming rule\n\n'
                    '### Acceptance\n\nnone'}]
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue',
                                    '--org', 'example', '--org', 'other'],
                                   close_api, fetch, root)
        want(code == 0, f'a full census closing a stale line must exit 0, got {code}: {errored}')
        stale = close_api.issues['example/template'][0]
        want(stale['state'] == 'closed' and stale.get('state_reason') == 'completed' and
             'This census refuses no caller; closing.'
             in close_api.comments.get('example/template', []),
             f'a full census must drop a stale line from an archived repository and close the '
             f'issue, got {stale} and {close_api.comments.get("example/template")}')

        # 8c. The design-or-decision exception: --own-issue files the caller's own triaged issue.
        write_fixture('example/caller', 'src/lib.rs', 'pub fn second_boot() {}\n')
        write_fixture('example/caller_member', 'member/src/lib.rs',
                      'pub fn second_word() {}\n')
        reset(api)
        design_notes = os.path.join(root, 'design-notes.md')
        code, shown, errored = run(['census', '--check', 'ordinals', '--own-issue',
                                    'example/caller', '--repo', 'example/caller',
                                    '--repo', 'example/caller_member', '--version', 'v34',
                                    '--file-issue', '--notes-file', design_notes],
                                   api, fetch, root)
        want(code == 0, f'the design exception must exit 0, got {code}: {errored}')
        template_issues = api.issues.get('example/template', [])
        caller_issues = api.issues.get('example/caller', [])
        want(len(template_issues) == 1,
             f'the design exception must open one template checklist, got {template_issues}')
        want(len(caller_issues) == 1,
             f'the design exception must open one own issue, got {caller_issues}')
        if template_issues:
            scoped = scope_bullets(template_issues[0]['body'])
            want(len(scoped) == 1 and scoped[0].startswith(
                '- [ ] `example/caller_member`: '),
                f'the template checklist must list only caller_member, got {scoped}')
        if caller_issues:
            issue = caller_issues[0]
            want(issue['title'] == 'Rename the 1 ordinal name refused by crate-workflows v34',
                 f'the own issue title must name the release, got {issue["title"]}')
            want(issue['body'].splitlines()[0] == '<!-- check-census: ordinals -->',
                 'the own issue body must open with the marker')
            want('second_boot' in issue['body'], 'the own issue body must carry the refused name')
            want(issue.get('priority') == 'Medium',
                 f'the own issue must have Priority set to Medium, got {issue.get("priority")}')
            want([label['name'] for label in issue['labels']] == ['triaged'],
                 f'the own issue must carry the triaged label, got {issue["labels"]}')
        design_text = open(design_notes, encoding='utf-8').read()
        want('[example/template#1](https://github.com/example/template/issues/1)'
             in design_text and
             '[example/caller#1](https://github.com/example/caller/issues/1)'
             in design_text,
             f'the notes must link the checklist and the own issue: {design_text}')
        api.calls.clear()
        code, shown, errored = run(['census', '--check', 'ordinals', '--own-issue',
                                    'example/caller', '--repo', 'example/caller',
                                    '--repo', 'example/caller_member', '--version', 'v34',
                                    '--file-issue'], api, fetch, root)
        want(code == 0, f'the design rerun must exit 0, got {code}: {errored}')
        want(len(api.issues.get('example/template', [])) == 1
             and len(api.issues.get('example/caller', [])) == 1,
             'the design rerun must open no issue')
        want('already lists these callers; left as it is' in shown
             and 'already lists these names; left as it is' in shown,
             f'the design rerun must leave both issues unchanged: {shown}')
        want(api.writes() == [], 'the design rerun must write nothing')
        api.calls.clear()
        code, shown, errored = run(['census', '--check', 'ordinals', '--own-issue',
                                    'example/missing', '--repo', 'example/caller',
                                    '--file-issue'], api, fetch, root)
        want(code == 2 and
             'check-census: --own-issue example/missing names no caller in this run'
             in errored,
             f'an unknown --own-issue must exit 2 naming it, got {code}: {errored}')
        want(len(api.issues.get('example/template', [])) == 1
             and len(api.issues.get('example/caller', [])) == 1
             and api.writes() == [],
             'an unknown --own-issue must open nothing')

        # 8d. An outsider's marked issue in the template is not adopted.
        reset(api)
        outsider_body = ('<!-- check-census: ordinals -->\n\n### Scope\n\n'
                         '- [ ] `example/refused`: an outsider line\n')
        api.issues['example/template'] = [{
            'number': 1, 'title': 'outsider checklist', 'state': 'open', 'priority': None,
            'author_association': 'NONE', 'labels': [], 'body': outsider_body}]
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/refused'], api, fetch, root)
        want(code == 0, f'the outsider run must exit 0, got {code}: {errored}')
        issues = api.issues.get('example/template', [])
        want(len(issues) == 2, f'an outsider issue must not stop a new checklist, got {issues}')
        if len(issues) == 2:
            want(issues[0]['body'] == outsider_body,
                 'the outsider issue body must be left unchanged')
            want(issues[1]['number'] == 2 and
                 issues[1].get('author_association') == 'OWNER',
                 f'the new checklist must be a higher-numbered owned issue, got {issues[1]}')

        # 8e. A denied read of the caller's own issues keeps the caller on the checklist.
        reset(api)
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/caller'], api, fetch, root)
        want(code == 0, f'the own-read setup must exit 0, got {code}: {errored}')
        api.deny.add(('GET', 'repos/example/caller/issues'))
        code, shown, errored = run(['census', '--check', 'ordinals', '--file-issue', '--repo',
                                    'example/caller'], api, fetch, root)
        want(code == 1, f'a denied own issue read must exit 1, got {code}: {errored}')
        want('::error:: check-census: own issue not read for example/caller:' in errored,
             f'a denied own issue read must print the error line, got {errored}')
        issues = api.issues.get('example/template', [])
        want(len(issues) == 1 and issues[0]['state'] == 'open'
             and any(line.startswith('- [ ] `example/caller`: ')
                     for line in scope_bullets(issues[0]['body'])),
             f'the checklist must keep the caller line and stay open, got {issues}')
        api.deny.discard(('GET', 'repos/example/caller/issues'))

        # 8f. A denied POST of the caller's own issue moves the caller to the checklist.
        reset(api)
        api.deny.add(('POST', 'repos/example/caller/issues'))
        code, shown, errored = run(['census', '--check', 'ordinals', '--own-issue',
                                    'example/caller', '--file-issue', '--repo',
                                    'example/caller'], api, fetch, root)
        want(code == 1, f'a denied own issue POST must exit 1, got {code}: {errored}')
        want('::error:: check-census: issue not filed for example/caller:' in errored,
             f'a denied own issue POST must print the error line, got {errored}')
        issues = api.issues.get('example/template', [])
        want(len(issues) == 1
             and any(line.startswith('- [ ] `example/caller`: ')
                     for line in scope_bullets(issues[0]['body'])),
             f'the template checklist must carry the caller line, got {issues}')
        api.deny.discard(('POST', 'repos/example/caller/issues'))

        # 9. The error_names issue body offers a rename or one per-name exemption line.
        body = issue_body('error_names', 'example/template', 1, 'abc123',
                          [{'file': 'src/lib.rs', 'line': 1, 'kind': 'type',
                            'name': 'UnsupportedLink', 'why': 'an error type name'}],
                          ['Cargo.toml'])
        want('**Scope:** Rename each type to end in `Error` and each variant to open with '
             '`Duplicate`, or keep a name with one `<path> <name> <reason>` line in '
             '`.github/error-name-exemptions`; no other name changes.' in body,
             f'the error_names body must offer a rename or one exemption line: {body}')
        want('No exemption is added' not in body and 'standing naming rule' not in body,
             f'the error_names body must not forbid the exemption the check offers: {body}')

        type_line = checklist_line(
            'error_names', 'example/caller',
            [{'file': 'src/lib.rs', 'line': 1, 'kind': 'type', 'name': 'UnsupportedLink',
              'why': 'an error type name'}])
        want(type_line ==
             '- [ ] `example/caller`: in `src/lib.rs`, rename the type `UnsupportedLink` to '
             'end in `Error`, or keep it with one `<path> <name> <reason>` line in '
             '`.github/error-name-exemptions`',
             f'the error_names type line must name the file and the change, got {type_line}')
        kept_line = checklist_line(
            'error_names', 'example/caller',
            [{'file': '.github/error-name-exemptions', 'line': 1, 'kind': 'kept', 'name': 'Gone',
              'why': 'this kept name no longer breaks the rule; remove the stale entry.'}])
        want('remove the stale entry for `Gone` at line 1' in kept_line,
             f'the kept finding must ask to remove the stale entry, got {kept_line}')
        want('rename' not in kept_line,
             f'the kept finding must not ask for a rename, got {kept_line}')
        permission_line = checklist_line(
            'caller_permissions', 'example/caller',
            [{'message': ".github/workflows/release.yml: the 'release' job grants actions: "
                         'nothing, but release.yml asks for actions: write'}])
        want(permission_line ==
             '- [ ] `example/caller`: in `.github/workflows/release.yml`, grant '
             '`actions: write` to the `release` job, which the pinned `release.yml` asks for',
             f'the permission line must name the file, job and permission, got {permission_line}')

        # 10. A stale register_names exemption is a kept finding, alone, with a refused name, and in a two-manifest caller.
        stale_line = ('register_names: register-name-exemptions:1: src/lib.rs GONE_CONFIGURATION '
                      'matches no refused name in the files judged here; remove the entry')
        got = parse_naming(stale_line)
        want(got == [{'file': '.github/register-name-exemptions', 'line': 1, 'kind': 'kept',
                      'name': 'GONE_CONFIGURATION',
                      'why': 'matches no refused name in the files judged here; remove the entry'}],
             f'a stale register_names line must parse as a kept finding, got {got}')
        reset(api)
        code, shown, errored = run(
            ['census', '--check', 'register_names', '--version', 'v50', '--file-issue',
             '--repo', 'example/register_stale_only',
             '--repo', 'example/register_stale_refused',
             '--repo', 'example/register_stale_workspace'], api, fetch, root)
        want(code == 0, f'a register_names stale-entry census must exit 0, got {code}: {errored}')
        opened = api.issues.get('example/template', [])
        want(len(opened) == 1, f'one register_names checklist must be open, got {opened}')
        if opened:
            scoped = scope_bullets(opened[0]['body'])
            only = ('- [ ] `example/register_stale_only`: in `.github/register-name-exemptions`, '
                    'remove the stale entry for `GONE_CONFIGURATION` at line 1')
            both = ('- [ ] `example/register_stale_refused`: in '
                    '`.github/register-name-exemptions`, remove the stale entry for '
                    '`GONE_CONFIGURATION` at line 1; in `src/lib.rs`, rename the const '
                    '`OTHER_OFFSET` (line 1) by the standing naming rule')
            workspace = ('- [ ] `example/register_stale_workspace`: in '
                         '`.github/register-name-exemptions`, remove the stale entry for '
                         '`GONE_CONFIGURATION` at line 1')
            stale_only_lines = [line for line in scoped
                                if line.startswith('- [ ] `example/register_stale_only`: ')]
            stale_refused_lines = [line for line in scoped
                                   if line.startswith('- [ ] `example/register_stale_refused`: ')]
            workspace_lines = [line for line in scoped
                               if line.startswith('- [ ] `example/register_stale_workspace`: ')]
            want(stale_only_lines == [only] and 'rename' not in stale_only_lines[0],
                 f'the stale-only checklist line must ask to remove the stale entry, got '
                 f'{stale_only_lines}')
            want(stale_refused_lines == [both],
                 f'the stale-and-refused checklist line must ask for both changes, got '
                 f'{stale_refused_lines}')
            want(workspace_lines == [workspace],
                 f'the two-manifest checklist line must ask to remove the stale entry once, got '
                 f'{workspace_lines}')
        body = issue_body('register_names', 'example/template', 1, 'abc123',
                          [{'file': '.github/register-name-exemptions', 'line': 1, 'kind': 'kept',
                            'name': 'GONE_CONFIGURATION',
                            'why': 'matches no refused name in the files judged here; remove the entry'}],
                          ['Cargo.toml'])
        want('No exemption is added, and no other name changes. Remove each stale entry the list '
             'names from `.github/register-name-exemptions`.' in body,
             f'the stale-entry issue body must ask to remove the stale entry, got {body}')
        want('A pin bump cannot be green until it is renamed or its stale entry removed.' in body,
             f'the stale-entry issue body must say the entry is removed as well as renamed, got '
             f'{body}')

    for message in failures:
        print(f'check_census selftest: {message}', file=sys.stderr)
    if failures:
        return 1
    print('check_census selftest: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
