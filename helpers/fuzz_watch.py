#!/usr/bin/env python3
"""Keep one issue that lists every crate repository whose newest weekly fuzz run is not green.

    python3 fuzz_watch.py --owner ORG --repository OWNER/NAME [--dry-run]
    python3 fuzz_watch.py --selftest

The fuzz run files nothing itself: it holds no write permission, because it runs a crate's code. So
a red run would wait for someone to open the Actions page. This reads the runs from outside, with a
token that can write issues in this repository alone, and runs no crate's code.

For each public repository of ORG that is not archived and has the workflow in WATCHED, it looks at
the newest scheduled or dispatched run on the default branch that ended in a verdict. A cancelled or
skipped run is no verdict and is passed over. While a run or a new attempt is still going, a
repository keeps the row it had. A failure, a timeout or a startup failure is listed
with a link to the run, and so is a workflow GitHub or a person has disabled, which no longer runs.
The issue holds links and outcomes only, never a run's output.

The issue is found by its label and the marker on a line of its own. It is opened when the list
is not empty, and closed when the list is empty. Its marker block is rewritten, with any triage
text kept above it, when the body differs from what the run would write, even when the list is the
same; a comment is added only when the list changes. A repository that could not be read keeps the
row it had, the issue is not closed, and the exit code is 1. Closing the issue by hand, or taking
its label off, opens a new one the next day while anything is red.

A rewrite drops text a person puts below the rendered paragraph, and an edit to that paragraph or
its rows. Triage text goes above the marker.

Exit codes: 0 done; 1 something could not be read or the issue could not be written; 2 a mistake in
the arguments. Workflow, label, marker and file names are provisional.
"""
import argparse
import json
import subprocess
import sys

WATCHED = ('fuzz.yml',)
LABEL = 'fuzz-red'
LABEL_COLOR = 'b60205'
LABEL_DESCRIPTION = 'A weekly fuzz run is red (helpers/fuzz_watch.py)'
MARKER = '<!-- fuzz-watch -->'
TITLE = 'A weekly fuzz run is red'
VERDICTS = ('success', 'failure', 'timed_out', 'startup_failure', 'action_required')
EVENTS = ('schedule', 'workflow_dispatch')


class ApiError(Exception):
    """A call to the API that did not succeed; `missing` when the answer was 404."""

    def __init__(self, message, missing=False):
        super().__init__(message)
        self.missing = missing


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


def every_page(api, path):
    out, page = [], 1
    while True:
        got = api('GET', f'{path}&per_page=100&page={page}') or []
        out += got
        if len(got) < 100:
            return out
        page += 1


def newest_verdict(api, full_name, branch, workflow):
    """(the newest run with a verdict or None, whether a newer one or a new attempt still runs)."""
    runs = []
    for event in EVENTS:
        got = api('GET', f'repos/{full_name}/actions/workflows/{workflow}/runs?branch={branch}'
                  f'&event={event}&per_page=20') or {}
        runs += got.get('workflow_runs', [])
    runs.sort(key=lambda r: r['created_at'])
    verdicts = [r for r in runs if r['conclusion'] in VERDICTS]
    return (verdicts[-1] if verdicts else None), bool(runs) and runs[-1]['status'] != 'completed'


def row_of(api, repo, workflow):
    """(this repository's row or None, whether its newest run is still going)."""
    name, branch = repo['full_name'], repo['default_branch']
    try:
        state = api('GET', f'repos/{name}/actions/workflows/{workflow}')['state']
    except ApiError as e:
        if e.missing:
            return None, False
        raise
    if state != 'active':
        return f'- {name}: `{workflow}` is `{state}`, so it does not run', False
    run, going = newest_verdict(api, name, branch, workflow)
    if run is None or run['conclusion'] == 'success':
        return None, going
    return (f'- {name}: [{workflow} of {run["created_at"][:10]}]({run["html_url"]}) ended '
            f'`{run["conclusion"]}`'), going


def collect(api, owner):
    """(rows, problems, going): the rows, {repository: why unread}, and the ones still running."""
    rows, problems, going = [], {}, set()
    repos = every_page(api, f'orgs/{owner}/repos?type=public')
    if not repos:
        problems[owner] = 'lists no public repository'
    for repo in sorted(repos, key=lambda r: r['full_name']):
        if repo.get('archived'):
            continue
        for workflow in WATCHED:
            try:
                row, running = row_of(api, repo, workflow)
            except (ApiError, KeyError, TypeError) as e:
                problems[repo['full_name']] = str(e)
                continue
            if running:
                going.add(repo['full_name'])
            if row:
                rows.append(row)
    return rows, problems, going


def render(rows):
    return '\n'.join([
        MARKER, '', 'The newest weekly fuzz run of each repository below is not green. A run is red '
        'when a target crashed or hung, when the crate opted in but its targets could reach `unsafe` code, or when a job '
        'before the fuzzing failed, such as the lag check; the run says which.', ''] + rows + [
        '', '### How to resolve each', '',
        '- A crash or a hang: read it as a possible security flaw first. One that may be a security flaw '
        'goes to the private channel in the repository\'s `SECURITY.md`, never here, and whoever '
        'suspects it deletes the run and its artifact. Otherwise fix the crate, or the target when '
        'the crate is right, and dispatch the workflow.',
        '- `unsafe` the targets could reach: set `public-crash-inputs: false` in the caller.',
        '- A disabled workflow: enable it.', '',
        'This issue closes by itself when every newest run is green.', ''])


def triage_text(body):
    """The triage text of an issue body, or None when no line of the body is the marker.

    It is the text above the marker line, then any text between the marker line and the rendered
    paragraph, which starts `The newest weekly fuzz run`. A body without that paragraph gives only
    the text above the marker. Lines are compared after CRLF is read as LF.
    """
    lines = (body or '').replace('\r\n', '\n').split('\n')
    if MARKER not in lines:
        return None
    at = lines.index(MARKER)
    rest = lines[at + 1:]
    end = next((n for n, line in enumerate(rest) if line.startswith('The newest weekly fuzz run')), 0)
    between = '\n'.join(rest[:end]).strip('\n')
    return ''.join(line + '\n' for line in lines[:at]) + (between + '\n\n' if between else '')


def rows_in(body):
    lines = (body or '').replace('\r\n', '\n').split('\n')
    at = lines.index(MARKER) if MARKER in lines else 0
    start = next((n for n in range(at, len(lines))
                  if lines[n].startswith('The newest weekly fuzz run')), at)
    block = '\n'.join(lines[start:]).split('### How to resolve')[0]
    return [x for x in block.splitlines() if x.startswith('- ')]


def name_in(row):
    return row[2:].split(':')[0]


def act(api, repository, rows, unread=(), going=frozenset()):
    """What the list asks of the issue. Returns a line saying what was done."""
    issues = every_page(api, f'repos/{repository}/issues?labels={LABEL}&state=open')
    mine = [i for i in issues if 'pull_request' not in i
            and triage_text(i.get('body')) is not None]
    issue = min(mine, key=lambda i: i['number'], default=None)
    path = f'repos/{repository}/issues'
    before = rows_in(issue['body']) if issue else []
    listed = {name_in(r) for r in rows}
    kept = [r for r in before if name_in(r) not in listed
            and name_in(r) in unread]
    stay = {name_in(r) for r in before} & going
    rows = sorted([r for r in rows if name_in(r) not in stay]
                  + [r for r in before if name_in(r) in stay or r in kept])
    if rows:
        if issue is None:
            try:
                api('GET', f'repos/{repository}/labels/{LABEL}')
            except ApiError as e:
                if not e.missing:
                    raise
                api('POST', f'repos/{repository}/labels', {
                    'name': LABEL, 'color': LABEL_COLOR, 'description': LABEL_DESCRIPTION})
            made = api('POST', path, {'title': TITLE, 'body': render(rows), 'labels': [LABEL]})
            return f'opened issue #{made["number"]}'
        n = issue['number']
        current = (issue.get('body') or '').replace('\r\n', '\n')
        body = (triage_text(current) or '') + render(rows)
        if current == body:
            return f'issue #{n} already says this'
        api('PATCH', f'{path}/{n}', {'body': body})
        gone, new = [r for r in before if r not in rows], [r for r in rows if r not in before]
        said = (['New:', ''] + new + [''] if new else []) + (['No longer listed:', ''] + gone if gone else [])
        if said:
            api('POST', f'{path}/{n}/comments', {'body': '\n'.join(said)})
        return f'updated issue #{n}'
    if issue is None:
        return 'every newest run is green, and no issue is open'
    if unread:
        return f'issue #{issue["number"]} left open, since not everything could be read'
    n = issue['number']
    api('POST', f'{path}/{n}/comments', {'body': 'Every newest weekly fuzz run is green. Closing.'})
    api('PATCH', f'{path}/{n}', {'state': 'closed', 'state_reason': 'completed'})
    return f'closed issue #{n}'


def main(argv, api=gh_api):
    if '--selftest' in argv[1:]:
        return selftest()
    p = argparse.ArgumentParser(prog='fuzz_watch.py')
    p.add_argument('--owner', required=True)
    p.add_argument('--repository', required=True)
    p.add_argument('--dry-run', action='store_true', help='print the list; write nothing')
    args = p.parse_args(argv[1:])
    try:
        rows, problems, going = collect(api, args.owner)
        for row in rows:
            print(row)
        if args.dry_run:
            print(f'==> {len(rows)} row(s); dry run, nothing written')
        else:
            print(f'==> fuzz watch: {act(api, args.repository, rows, problems, going)}')
    except ApiError as e:
        problems = {args.owner: str(e)}
    for name, why in problems.items():
        print(f'::error::fuzz watch: {name}: {why}')
    return 1 if problems else 0


def selftest():
    import contextlib
    import io
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def run(conclusion, day, event='schedule', status='completed'):
        return {'status': status, 'conclusion': conclusion, 'created_at': f'2026-11-{day:02}T00:00:00Z', 'event': event,
                'html_url': f'https://example.invalid/{day}'}

    class Fake:
        """The organization's repositories and runs, and this repository's issues, in memory."""

        def __init__(self, runs, states=(), unread=(), archived=()):
            self.runs, self.states, self.unread = runs, dict(states), set(unread)
            self.archived, self.issues, self.labels = set(archived), {}, set()
            self.writes = 0

        def __call__(self, method, path, body=None):
            path, _, query = path.partition('?')
            q = dict(x.split('=') for x in query.split('&') if x)
            parts = path.split('/')
            if method != 'GET':
                self.writes += 1
            if parts[0] == 'orgs':
                full = [{'full_name': f'o/{n}', 'default_branch': 'main', 'archived': n in self.archived}
                        for n in self.runs]
                at = (int(q['page']) - 1) * 100
                return full[at:at + 100]
            name = parts[2]
            if parts[3] == 'actions':
                if name in self.unread:
                    raise ApiError('HTTP 502')
                if self.runs[name] is None:
                    raise ApiError('HTTP 404', missing=True)
                if len(parts) == 6:
                    return {'state': self.states.get(name, 'active')}
                return {'workflow_runs': [r for r in self.runs[name] if r['event'] == q['event']]}
            if parts[3] == 'labels':
                if method == 'GET' and parts[4] not in self.labels:
                    raise ApiError('HTTP 404', missing=True)
                if method == 'POST':
                    self.labels.add(body['name'])
                return {}
            if method == 'GET':
                return [i for i in self.issues.values() if i['state'] == 'open' and LABEL in i['labels']]
            if len(parts) == 4:
                n = len(self.issues) + 1
                self.issues[n] = dict(body, number=n, state='open', comments=[])
                return {'number': n}
            n = int(parts[4])
            if len(parts) == 6:
                self.issues[n]['comments'].append(body['body'])
            else:
                self.issues[n].update(body)
            return {}

    def go(fake, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(['fuzz_watch.py', '--owner', 'o', '--repository', 'o/w', *extra], api=fake)
        return rc, out.getvalue()

    fake = Fake({'green': [run('success', 24)], 'none': None, 'never': [],
                 'red': [run('success', 17), run('failure', 24)],
                 'mended': [run('failure', 24), run('success', 25, 'workflow_dispatch')],
                 'cut': [run('failure', 24), run('cancelled', 25)], 'old': [run('failure', 24)]},
                archived={'old'})
    rc, out = go(fake, '--dry-run')
    expect('dry run writes nothing', (rc, fake.writes), (0, 0))
    rc, out = go(fake)
    expect('opened', (rc, 'opened issue #1' in out), (0, True))
    rows = rows_in(fake.issues[1]['body'])
    expect('the rows', [r.split(':')[0] for r in rows], ['- o/cut', '- o/red'])
    expect('the run is linked', 'https://example.invalid/24' in rows[1], True)
    expect('labeled', (fake.labels, fake.issues[1]['labels']), ({LABEL}, [LABEL]))
    expect('marker first', fake.issues[1]['body'].splitlines()[0], MARKER)
    rc, out = go(fake)
    expect('no change: left alone', ('already says' in out, fake.issues[1]['comments']), (True, []))
    fake.runs['cut'].append(run('success', 26))
    rc, out = go(fake)
    expect('a change: one comment, one issue', (len(fake.issues), len(fake.issues[1]['comments'])), (1, 1))
    expect('the comment names the one gone', 'No longer listed:\n\n- o/cut' in fake.issues[1]['comments'][0], True)
    fake.runs['red'][-1].update(status='in_progress', conclusion=None)
    rc, out = go(fake)
    expect('a new attempt of the red run hides nothing', rows_in(fake.issues[1]['body']), rows[1:])
    fake.runs['red'].append(run('success', 27))
    fake.unread = {'red', 'green'}
    rc, out = go(fake)
    expect('unreadable: exit 1, the old row kept, no new one',
           (rc, fake.issues[1]['state'], rows_in(fake.issues[1]['body'])), (1, 'open', rows[1:]))
    fake.unread = {'green'}
    rc, out = go(fake)
    expect('nothing red but one unread: left open', (rc, fake.issues[1]['state']), (1, 'open'))
    fake.unread = set()
    rc, out = go(fake)
    expect('all green: closed', (rc, fake.issues[1]['state']), (0, 'closed'))
    rc, out = go(fake)
    expect('all green, none open', (rc, 'no issue is open' in out), (0, True))
    fake.states['green'] = 'disabled_inactivity'
    rc, out = go(fake)
    expect('a disabled workflow is listed', rows_in(fake.issues[2]['body']),
           ['- o/green: `fuzz.yml` is `disabled_inactivity`, so it does not run'])
    expect('a timeout and a startup failure are red', [
        len(collect(Fake({'a': [run(c, 1)]}), 'o')[0]) for c in ('timed_out', 'startup_failure')], [1, 1])
    expect('an empty organization is a problem', go(Fake({}))[0], 1)
    many = Fake({f'r{n:03}': None for n in range(150)} | {'z': [run('failure', 1)]})
    expect('the second page is read', len(collect(many, 'o')[0]), 1)

    # A triaged issue: the marker line sits below the triage fields. The watch finds it and
    # rewrites only its marker block, keeping the triage text; a second run leaves it alone, and a
    # green run closes it.
    triage = ('**Customer:** the maintainer triaging a fuzz-red issue\n'
              '**Driver:** triage moves the marker below the six fields\n'
              '**Scope:** helpers/fuzz_watch.py\n'
              '**Acceptance:** a triaged issue is found, updated and closed\n'
              '**Dependencies:** none\n'
              '**Priority:** medium\n\n')
    old_row = '- o/red: [fuzz.yml of 2026-11-17](https://example.invalid/17) ended `failure`'
    new_row = '- o/red: [fuzz.yml of 2026-11-24](https://example.invalid/24) ended `failure`'
    expect('rows_in ignores bullet lines above the paragraph',
           rows_in('- a triage bullet\n\n' + render(['- o/red: x'])), ['- o/red: x'])
    expect('rows_in reads past triage text that quotes the rendered text',
           rows_in('### How to resolve\n\nThe newest weekly fuzz run is red.\n- a note\n\n'
                   + render([new_row])), [new_row])
    look = Fake({'red': [run('failure', 24)], 'green': [run('success', 24)]})
    look.issues[3] = {'number': 3, 'state': 'open', 'labels': [LABEL], 'comments': [],
                      'body': triage + render([old_row])}
    rc, out = go(look)
    expect('triaged issue: marker block rewritten, triage text kept',
           (rc, 'updated issue #3' in out, len(look.issues), look.issues[3]['body'].startswith(triage),
            '2026-11-17' not in look.issues[3]['body'], new_row in look.issues[3]['body'],
            len(look.issues[3]['comments'])),
           (0, True, 1, True, True, True, 1))
    kept = look.issues[3]['body']
    rc, out = go(look)
    expect('triaged issue unchanged: left alone, no new comment',
           (rc, 'already says' in out, look.issues[3]['body'] == kept,
            len(look.issues[3]['comments'])), (0, True, True, 1))
    look.runs['red'] = [run('success', 24)]
    rc, out = go(look)
    expect('triaged issue closed when green, triage text kept',
           (rc, 'closed issue #3' in out, look.issues[3]['state'],
            look.issues[3]['body'] == kept, len(look.issues[3]['comments'])),
           (0, True, 'closed', True, 2))
    quoted = Fake({'red': [run('failure', 24)]})
    quoted.issues[1] = {'number': 1, 'state': 'open', 'labels': [LABEL], 'comments': [],
                        'body': 'The marker `<!-- fuzz-watch -->` is missing.\n'}
    rc, out = go(quoted)
    expect('marker on a line of its own only', ('opened issue #2' in out, len(quoted.issues)),
           (True, 2))
    head = MARKER + '\n'
    below = Fake({'red': [run('failure', 24)]})
    below.issues[1] = {'number': 1, 'state': 'open', 'labels': [LABEL], 'comments': [],
                       'body': head + triage + render([old_row])[len(MARKER) + 2:]}
    rc, out = go(below)
    expect('triage text between the marker and the paragraph: kept, moved above the marker',
           ('updated issue #1' in out, len(below.issues), below.issues[1]['body'] == kept),
           (True, 1, True))
    same = Fake({'red': [run('failure', 24)]})
    same.issues[1] = {'number': 1, 'state': 'open', 'labels': [LABEL], 'comments': [],
                      'body': head + triage + render([new_row])[len(MARKER) + 2:]}
    rc, out = go(same)
    expect('same rows, triage text below the marker: moved above it, no comment',
           (rc, same.issues[1]['body'] == kept, same.issues[1]['comments']), (0, True, []))

    print('fuzz_watch selftest: ok' if ok else 'fuzz_watch selftest: FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
