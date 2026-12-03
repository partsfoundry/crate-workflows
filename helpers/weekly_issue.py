#!/usr/bin/env python3
"""A red weekly run files one issue in the crate's repository; a later green one closes it.

    python3 weekly_issue.py file --needs-json JSON --manifest-path PATH --repository OWNER/NAME
        --run-url URL --branch BRANCH --sha SHA
    python3 weekly_issue.py --selftest

weekly.yml's `weekly-issue` job runs `file` on a scheduled or dispatched run on the default branch,
after every other job. The weekly is not a pull request gate, so without this a red run reaches
nobody: a Miri job cancelled at its time limit sat unread for days.

# THE RULE

- `--needs-json` is the `needs` context of the job (`toJSON(needs)`): each job's name and result.
  A job that ended `failure` or `cancelled` is red. `cancelled` counts because a job that reaches
  its `timeout-minutes` ends `cancelled` without cancelling the run. The job's `if:` uses
  `!cancelled()`, so a person's `gh run cancel`, which leaves every job `cancelled`, skips this job
  and files nothing. A `skipped` job is not red.
- One open issue for each crate, labeled `weekly-failure` (provisional) and told apart by the marker
  `<!-- weekly-issue: <manifest-path> -->` on the body's first line. A red run opens it, or rewrites
  its body and adds one comment that links the run. A green run comments and closes it.
- Filing never changes the run's conclusion. Every refusal of the API (a caller whose token lacks
  `issues: write` is the usual one) is one `::warning::` line and exit 0, and the job carries
  `continue-on-error`.
- The issue states what to do: read the failing job's log in the run, fix the cause, and dispatch
  the weekly on the default branch, whose green run closes the issue.
"""

import argparse
import json
import sys

import mutation_issue as mi

LABEL = 'weekly-failure'
LABEL_COLOR = 'd93f0b'
LABEL_DESCRIPTION = 'The weekly run is red: read the failing job, fix it, dispatch the weekly.'
RED = ('failure', 'cancelled')
# compared-crates reports in its summary and never decides the run; it is not a verdict job.
IGNORED = ('weekly-issue', 'compared-crates')


def red_jobs(needs):
    """The sorted names of the jobs whose result is red, from the needs context (a dict or JSON)."""
    if isinstance(needs, str):
        needs = json.loads(needs or '{}')
    return sorted((name, job.get('result')) for name, job in needs.items()
                  if name not in IGNORED and job.get('result') in RED)


def marker(manifest_path):
    return f'<!-- weekly-issue: {mi.crate_key(manifest_path)} -->'


def title(manifest_path):
    key = mi.crate_key(manifest_path)
    if key == 'Cargo.toml':
        return 'The weekly run is red'
    return f'The weekly run is red for {key.rsplit("/Cargo.toml", 1)[0]}'


def render(red, manifest_path, run_url, branch, sha):
    rows = [f'| `{name}` | {"hit its time limit or was cancelled" if result == "cancelled" else "failed"} |'
            for name, result in red]
    return '\n'.join([
        marker(manifest_path), '',
        f'The [weekly run]({run_url}) on `{branch}` at `{sha[:12]}` is red. The weekly is not a pull '
        'request gate, so this issue holds what failed until a later weekly run is green, which '
        'closes it. Each red run rewrites this list.', '',
        '| job | result |', '| --- | --- |', *rows, '',
        '### What to do', '',
        '- Open the failing job in the run and read its log.',
        '- Fix the cause in this repository (or, for a shared check, in the template), by a pull request.',
        '- Dispatch the weekly workflow on the default branch to check the fix. A green run closes '
        'this issue.', ''])


def ensure_label(api, repository):
    try:
        api('GET', f'repos/{repository}/labels/{LABEL}')
    except mi.ApiError:
        try:
            api('POST', f'repos/{repository}/labels',
                {'name': LABEL, 'color': LABEL_COLOR, 'description': LABEL_DESCRIPTION})
        except mi.ApiError as e:
            print(f'==> label {LABEL} not created ({e}); the issue names it anyway')


def find_issue(api, repository, manifest_path):
    out, page = [], 1
    while True:
        got = api('GET', f'repos/{repository}/issues?labels={LABEL}&state=open&per_page=100'
                  f'&page={page}') or []
        out += [i for i in got if 'pull_request' not in i]
        if len(got) < 100:
            break
        page += 1
    mine = [i for i in out if (i.get('body') or '').startswith(marker(manifest_path))]
    return min(mine, key=lambda i: i['number']) if mine else None


def act(api, args):
    red = red_jobs(args.needs_json)
    issue = find_issue(api, args.repository, args.manifest_path)
    if red:
        body = render(red, args.manifest_path, args.run_url, args.branch, args.sha)
        if issue is None:
            ensure_label(api, args.repository)
            made = api('POST', f'repos/{args.repository}/issues',
                       {'title': title(args.manifest_path), 'body': body, 'labels': [LABEL]})
            return f'opened issue #{made["number"]}'
        n = issue['number']
        api('PATCH', f'repos/{args.repository}/issues/{n}',
            {'title': title(args.manifest_path), 'body': body})
        api('POST', f'repos/{args.repository}/issues/{n}/comments',
            {'body': f'The [weekly run]({args.run_url}) at `{args.sha[:12]}` is red again. The list '
                     'above is this run\'s.'})
        return f'updated issue #{n}'
    if issue is None:
        return 'green, and no issue is open'
    n = issue['number']
    api('POST', f'repos/{args.repository}/issues/{n}/comments',
        {'body': f'The [weekly run]({args.run_url}) at `{args.sha[:12]}` is green. Closing.'})
    api('PATCH', f'repos/{args.repository}/issues/{n}',
        {'state': 'closed', 'state_reason': 'completed'})
    return f'closed issue #{n}'


def main(argv, api=mi.gh_api):
    if '--selftest' in argv[1:]:
        return selftest()
    p = argparse.ArgumentParser(prog='weekly_issue.py')
    p.add_argument('command', choices=('file',))
    for name in ('needs-json', 'manifest-path', 'repository', 'run-url', 'branch', 'sha'):
        p.add_argument(f'--{name}', default='')
    args = p.parse_args(argv[1:])
    args.manifest_path = args.manifest_path or 'Cargo.toml'
    try:
        print(f'==> weekly issue: {act(api, args)}')
    except mi.ApiError as e:
        print(f'::warning::weekly issue: not filed ({e}). The caller\'s weekly job grants '
              '`issues: write` for this; the run\'s own result stands either way.')
    except Exception as e:  # noqa: BLE001 - a fault here must never turn the run red
        print(f'::warning::weekly issue: not filed ({type(e).__name__}: {e}); the run\'s own '
              'result stands either way.')
    return 0


def selftest():
    import contextlib
    import io
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def needs(**results):
        return json.dumps({k.replace('_', '-'): {'result': v} for k, v in results.items()})

    expect('green', red_jobs(needs(lag='success', miri='success', semver='skipped')), [])
    expect('failure and timeout are red',
           red_jobs(needs(lag='success', miri='cancelled', semver='failure')),
           [('miri', 'cancelled'), ('semver', 'failure')])
    expect('compared-crates never counts', red_jobs(needs(compared_crates='failure')), [])
    url = 'https://github.com/o/r/actions/runs/9'
    body = render([('miri', 'cancelled')], 'Cargo.toml', url, 'main', 'a' * 40)
    expect('marker first', body.splitlines()[0], '<!-- weekly-issue: Cargo.toml -->')
    for want in (f'({url})', '| `miri` | hit its time limit or was cancelled |', 'aaaaaaaaaaaa',
                 'Dispatch the weekly workflow'):
        expect(f'body holds {want!r}', want in body, True)
    expect('nested title', title('./a_crate/Cargo.toml'), 'The weekly run is red for a_crate')

    class Fake:
        def __init__(self, refuse=False):
            self.issues, self.labels, self.refuse = {}, set(), refuse

        def __call__(self, method, path, body=None):
            if self.refuse:
                raise mi.ApiError('HTTP 403: Resource not accessible by integration')
            parts = path.split('?')[0].split('/')
            if parts[3] == 'labels':
                if method == 'GET':
                    if parts[4] not in self.labels:
                        raise mi.ApiError('HTTP 404')
                    return {}
                self.labels.add(body['name'])
                return {}
            if method == 'GET':
                if 'page=1' not in path:
                    return []
                return [i for i in self.issues.values() if i['state'] == 'open']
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

    def go(fake, jobs, manifest='Cargo.toml', sha='e' * 40):
        argv = ['weekly_issue.py', 'file', '--needs-json', jobs, '--manifest-path', manifest,
                '--repository', 'o/r', '--run-url', url, '--branch', 'main', '--sha', sha]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(argv, api=fake)
        return rc, out.getvalue()

    red, green = needs(miri='cancelled', lag='success'), needs(miri='success', lag='success')
    fake = Fake()
    rc, out = go(fake, red)
    expect('red, none open: opened', (rc, 'opened issue #1' in out, fake.issues[1]['labels']),
           (0, True, [LABEL]))
    expect('label made', LABEL in fake.labels, True)
    rc, out = go(fake, red, sha='f' * 40)
    expect('red again: updated', ('updated issue #1' in out, len(fake.issues), len(fake.issues[1]['comments'])),
           (True, 1, 1))
    rc, out = go(fake, green)
    expect('green: closed', ('closed issue #1' in out, fake.issues[1]['state']), (True, 'closed'))
    rc, out = go(fake, green)
    expect('green, none open', 'no issue is open' in out, True)
    other = Fake()
    go(other, red, manifest='b_crate/Cargo.toml')
    rc, out = go(other, red)
    expect('a second crate gets its own issue', ('opened issue #2' in out, len(other.issues)), (True, 2))
    rc, out = go(other, green)
    expect('green closes only its own', (other.issues[1]['state'], other.issues[2]['state']),
           ('open', 'closed'))

    class Paged(Fake):
        def __call__(self, method, path, body=None):
            if method == 'GET' and 'issues?' in path:
                page = int(path.rsplit('page=', 1)[1])
                filler = [{'number': 1000 + n, 'body': 'x', 'state': 'open'} for n in range(100)]
                mine = [{'number': 5, 'body': marker('Cargo.toml') + '\n', 'state': 'open'}]
                return filler if page == 1 else mine
            return super().__call__(method, path, body)

    paged = Paged()
    paged.issues[5] = {'number': 5, 'state': 'open', 'comments': [], 'body': 'x'}
    rc, out = go(paged, red)
    expect('an issue on page two is found', 'updated issue #5' in out, True)

    class Broken(Fake):
        def __call__(self, method, path, body=None):
            raise KeyError('boom')

    rc, out = go(Broken(), red)
    expect('any fault is a warning, exit 0', (rc, '::warning::weekly issue' in out), (0, True))
    rc, out = go(Fake(refuse=True), red)
    expect('refused: a warning, exit 0', (rc, '::warning::weekly issue' in out), (0, True))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
