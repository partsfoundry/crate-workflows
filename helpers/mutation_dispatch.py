#!/usr/bin/env python3
"""The release gate's mutation run: dispatch one when the released commit has none, wait, judge.

    python3 mutation_dispatch.py ensure OWNER/NAME SHA [--workflow mutation.yml]
        [--manifest-path PATH] [--branch main] [--wait-minutes N] [--poll-seconds N]
    python3 mutation_dispatch.py --selftest

WHY. mutation.yml runs on a schedule and a dispatch, and no event a merge produces starts it, so a
release cut from a fresh merge commit has no mutation run there. A person used to dispatch it by
hand, wait for it, and dispatch the release again. The release does that now: when the commit has
no run at all, the gate dispatches mutation.yml on the branch, waits a bounded time for the run,
and judges it by the reading it uses on a run that was already there (THE JUDGMENT, below).

WHAT COUNTS. Only a run at this commit. The listing names the commit and every run is filtered by
its own head_sha before it is counted, so a run at another commit (a parent commit, an earlier
merge, or a dispatch that landed after the branch moved) is never accepted. A dispatch runs at the
tip of the branch, so the tip is read before the dispatch and refused when it does not stand at
this commit: a run started there would be recorded at another commit and prove nothing about this
one.

WHEN NOT TO DISPATCH. A run at this commit, green or not, is the gate's to read and not to
duplicate. A red run is fixed in the code, a deferred or repeat run tested nothing and needs a
person's dispatch, and a run still in flight is waited for only when this gate started it.

THE WAIT. Bounded by --wait-minutes (80). The release workflow's gate job pairs it with its
95-minute timeout and the 90-minute `gate` default in helpers/job_budget.py. The poll is every 20
seconds, and the run is judged after it completes, never before: a gate that waits on a run that
may yet fail has decided nothing, which is why the refusal for a run the gate did not start stays a
refusal.

THE JUDGMENT. `mutation_plan.live_verdict` lists runs with `status=success`, and that filtered
listing can lag the gate's own listing. A green dispatched run is therefore read again up to
`JUDGE_TRIES` readings at `poll_seconds` apart before the gate refuses it, while a red run is judged
once.
"""

import argparse
import subprocess
import sys
import time

import mutation_plan as plan

RUNS = 'repos/%s/actions/workflows/%s/runs?head_sha=%s&per_page=100'
BRANCH_TIP = 'repos/%s/git/ref/heads/%s'
DISPATCH = 'repos/%s/actions/workflows/%s/dispatches'
# Bounds how many readings of the judge's verdict the gate takes for a dispatched green run;
# poll_seconds separates the readings: nine waits of 20 seconds, 180 seconds, about the longest
# interval after which a refused run was seen to count (#484).
JUDGE_TRIES = 10


def runs_at(repository, sha, workflow, fetch=plan.gh_json):
    """Every run of the workflow the API records at exactly this commit, whatever its state."""
    listing = fetch(RUNS % (repository, workflow, sha))
    return [r for r in listing.get('workflow_runs', []) if r.get('head_sha') == sha]


def branch_tip(repository, branch, fetch=plan.gh_json):
    """The commit the branch stands at, or None when it cannot be read."""
    try:
        return fetch(BRANCH_TIP % (repository, branch)).get('object', {}).get('sha')
    except subprocess.CalledProcessError:
        return None


def newest(runs):
    return max(runs, key=lambda r: r['id']) if runs else None


def describe(run):
    return 'run %d (%s, %s)' % (run['id'], run.get('status'), run.get('conclusion') or 'no conclusion')


def start_run(repository, workflow, branch, run=subprocess.run):
    """Start the workflow at the branch tip. gh answers 204 with no body, so only the code is read."""
    return run(['gh', 'api', '-X', 'POST', DISPATCH % (repository, workflow),
                '-f', 'ref=%s' % branch], capture_output=True, text=True)


def live_judge(repository, sha, workflow, manifest):
    """The same reading the release gate uses on a run that already exists (mutation_plan.py)."""
    return plan.live_verdict(repository, sha, workflow, manifest)


def ensure(repository, sha, workflow='mutation.yml', manifest=plan.ROOT_MANIFEST, branch='main',
           wait_minutes=80, poll_seconds=20, fetch=plan.gh_json, start=start_run,
           judge=live_judge, sleep=time.sleep, clock=time.time, out=sys.stdout, err=sys.stderr):
    """0 when a green run that counts is at this commit, 1 with the reason nothing is.

    Every read is at this commit. `fetch` answers the Actions API, `start` dispatches, and `judge`
    returns (ok, message) for the runs at this commit, so the selftest runs the whole path with no
    network and no runner behind it.
    """

    def say(text):
        print('release-gate: %s' % text, file=out)

    def complain(text):
        print('release-gate: %s' % text, file=err)

    ok, message = judge(repository, sha, workflow, manifest)
    if ok:
        say('%s: %s' % (workflow, message))
        return 0

    try:
        runs = runs_at(repository, sha, workflow, fetch)
    except subprocess.CalledProcessError:
        # The judge already named the failed read; say what it means for a dispatch.
        complain('%s: %s' % (workflow, message))
        complain('nothing can be dispatched: the gate reads and dispatches .github/workflows/%s, '
                 'the scaffold filename, so a caller that renamed it has no run this gate can '
                 'find.' % workflow)
        return 1
    if runs:
        complain('%s: %s' % (workflow, message))
        run = newest(runs)
        if run.get('status') != 'completed':
            complain('%s at this commit is still %s; the gate waits only for a run it started '
                     'itself. Dispatch the release again when it finishes.'
                     % (describe(run), run.get('status')))
        elif run.get('conclusion') == 'success':
            complain('%s at this commit tested this tree as deferred or repeat, so it counts for '
                     'nothing. Dispatch %s on %s at this commit and let it test every mutant.'
                     % (describe(run), workflow, branch))
        else:
            complain('%s at this commit concluded %s. A red run is fixed in the code, and the '
                     'commit that fixes it is released; the gate starts no second run here.'
                     % (describe(run), run.get('conclusion') or 'with no conclusion'))
        return 1

    tip = branch_tip(repository, branch, fetch)
    if tip is None:
        complain('no run of %s is at this commit, and the tip of %s could not be read, so the gate '
                 'cannot tell which commit a dispatch would run at. Dispatch %s on %s at this '
                 'commit by hand.' % (workflow, branch, workflow, branch))
        return 1
    if tip != sha:
        complain('no run of %s is at this commit, and %s stands at %s, so a dispatch would run '
                 'there and record nothing about this commit. Merge %s first, or release the '
                 'commit %s stands at.' % (workflow, branch, tip, branch, branch))
        return 1

    done = start(repository, workflow, branch)
    if done.returncode != 0:
        complain('dispatching %s on %s at this commit was refused: %s'
                 % (workflow, branch, (done.stderr or '').strip() or 'no message'))
        complain('the gate needs actions: write for the dispatch. The release workflow gate job '
                 'holds it and the caller release job grants it (scaffold/caller-workflows/'
                 'release.yml); a caller on an older pin holds neither.')
        return 1
    say('no run of %s is at this commit; dispatched it on %s and waiting up to %d minutes'
        % (workflow, branch, wait_minutes))

    deadline = clock() + wait_minutes * 60
    completed = []
    while True:
        try:
            runs = runs_at(repository, sha, workflow, fetch)
        except subprocess.CalledProcessError as e:
            complain('the runs of %s could not be read while the gate waited for the one it '
                     'dispatched: %s' % (workflow, (e.stderr or '').strip()))
            return 1
        completed = [r for r in runs if r.get('status') == 'completed']
        if completed or clock() >= deadline:
            break
        sleep(poll_seconds)

    if not completed:
        pending = newest(runs)
        if pending:
            complain('the run this gate dispatched, %s, was still %s after the %d-minute wait. It '
                     'is at this commit and it tests every mutant, so dispatch the release again '
                     'when it finishes.' % (describe(pending), pending.get('status'), wait_minutes))
        else:
            tip = branch_tip(repository, branch, fetch)
            complain('the gate dispatched %s on %s %d minutes ago and no run at this commit has '
                     'appeared. %s stands at %s now, and a dispatch runs there; dispatch the '
                     'release again once %s is back at this commit.'
                     % (workflow, branch, wait_minutes, branch, tip or 'the branch', branch))
        return 1

    run = newest(completed)
    for attempt in range(JUDGE_TRIES):
        ok, message = judge(repository, sha, workflow, manifest)
        if ok:
            say('the run this gate dispatched at this commit, %s, is green: %s'
                % (describe(run), message))
            return 0
        if run.get('conclusion') != 'success' or attempt == JUDGE_TRIES - 1:
            break
        sleep(poll_seconds)
    complain('%s at this commit, which this gate dispatched, did not count: %s'
             % (describe(run), message))
    if run.get('conclusion') == 'success':
        complain('it finished green but tested nothing that counts (a deferred or repeat run). '
                 'Dispatch %s on %s at this commit again.' % (workflow, branch))
    else:
        complain('it concluded %s; its log says why. Fix what it names, then release the commit '
                 'that fixes it.' % (run.get('conclusion') or 'with no conclusion'))
    return 1


def selftest():
    import io
    ok = True
    sha = 'a' * 40
    other = 'b' * 40

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print('FAIL %s: got %r want %r' % (label, got, want), file=sys.stderr)

    class Api:
        """The Actions API as the cases need it: a fixed tip, listings that repeat their last
        answer, and a dispatch counter."""

        def __init__(self, listings, tip=sha, dispatch_code=0, dispatch_error='', read_error=''):
            self.listings = list(listings)
            self.tip = tip
            self.dispatched = 0
            self.dispatch_code = dispatch_code
            self.dispatch_error = dispatch_error
            self.read_error = read_error

        def fetch(self, path):
            if '/git/ref/heads/' in path:
                return {'object': {'sha': self.tip}}
            if self.read_error:
                raise subprocess.CalledProcessError(1, 'gh', '', self.read_error)
            runs = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
            return {'workflow_runs': runs}

        def start(self, repository, workflow, branch):
            self.dispatched += 1
            return subprocess.CompletedProcess([], self.dispatch_code, '', self.dispatch_error)

    def case(label, listings, verdicts, want_code, want_dispatched, want_text, tip=sha,
             wait_minutes=1, dispatch_code=0, dispatch_error='', read_error='',
             want_judge_calls=None):
        api = Api(listings, tip, dispatch_code, dispatch_error, read_error)
        pending = list(verdicts)
        ticks = {'now': 0}
        calls = {'judge': 0}
        slept = []

        def judge(*_):
            calls['judge'] += 1
            return pending.pop(0) if len(pending) > 1 else pending[0]

        def clock():
            ticks['now'] += 20
            return ticks['now']

        out, err = io.StringIO(), io.StringIO()
        code = ensure('o/r', sha, 'mutation.yml', 'Cargo.toml', 'main', wait_minutes, 20,
                      fetch=api.fetch, start=api.start, judge=judge, sleep=slept.append,
                      clock=clock, out=out, err=err)
        text = out.getvalue() + err.getvalue()
        expect('%s: exit' % label, code, want_code)
        expect('%s: runs dispatched' % label, api.dispatched, want_dispatched)
        for phrase in want_text:
            expect('%s: says %r' % (label, phrase), phrase in text, True)
        if want_judge_calls is not None:
            expect('%s: judge readings' % label, calls['judge'], want_judge_calls)
            expect('%s: waits between readings' % label, slept, [20] * (want_judge_calls - 2))

    green = (True, 'run 5 tested every mutant at this commit and was green')
    red = (False, 'no green full mutation run at this commit')

    case('a green run at this commit is judged', [[{'id': 5, 'status': 'completed',
          'conclusion': 'success', 'head_sha': sha}]], [green], 0, 0,
         ['mutation.yml: run 5'])
    case('a red run at this commit is not duplicated', [[{'id': 6, 'status': 'completed',
          'conclusion': 'failure', 'head_sha': sha}]], [red], 1, 0,
         ['run 6 (completed, failure)', 'concluded failure'])
    case('a run still in flight is refused, not waited on', [[{'id': 7, 'status': 'in_progress',
          'conclusion': None, 'head_sha': sha}]], [red], 1, 0, ['still in_progress'])
    case('a green run that tested nothing is sent to a dispatch', [[{'id': 8, 'status': 'completed',
          'conclusion': 'success', 'head_sha': sha}]], [red], 1, 0,
         ['deferred or repeat', 'let it test every mutant'])
    # The hole the failure exposed: a green full run at the parent commit proves nothing here.
    case('a run at another commit is not a run at this one',
         [[{'id': 9, 'status': 'completed', 'conclusion': 'success', 'head_sha': other}],
          [{'id': 10, 'status': 'completed', 'conclusion': 'success', 'head_sha': sha}]],
         [red, (True, 'run 10 tested every mutant at this commit and was green')], 0, 1,
         ['dispatched it on main'])
    case('a moved branch is refused before any dispatch', [[]], [red], 1, 0, [other], tip=other)
    case('a dispatch refused for want of actions: write says so', [[]], [red], 1, 1,
         ['was refused', 'actions: write', 'Resource not accessible'], dispatch_code=1,
         dispatch_error='gh: Resource not accessible by integration (HTTP 403)')
    case('a dispatched run that goes red says the gate dispatched it',
         [[], [{'id': 11, 'status': 'completed', 'conclusion': 'failure', 'head_sha': sha}]],
         [red, red], 1, 1, ['which this gate dispatched', 'concluded failure'],
         want_judge_calls=2)
    case('a judge counts a dispatched green run on a later reading',
         [[], [{'id': 14, 'status': 'completed', 'conclusion': 'success', 'head_sha': sha}]],
         [red, red, (True, 'run 14 tested every mutant at this commit and was green')], 0, 1,
         ['run 14 (completed, success), is green'], want_judge_calls=3)
    case('a dispatched run still going when the wait ends',
         [[], [{'id': 12, 'status': 'in_progress', 'conclusion': None, 'head_sha': sha}]],
         [red], 1, 1, ['was still in_progress after the 1-minute wait'])
    case('a renamed mutation workflow is named for what it blocks', [[]],
         [(False, 'the runs could not be read (gh: Not Found (HTTP 404))')], 1, 0,
         ['the runs could not be read', '.github/workflows/mutation.yml', 'renamed'],
         read_error='gh: Not Found (HTTP 404)')
    case('a dispatched run that finished green but tested nothing',
         [[], [{'id': 13, 'status': 'completed', 'conclusion': 'success', 'head_sha': sha}]],
         [red, red], 1, 1,
         ['run 13 (completed, success) at this commit, which this gate dispatched, did not count',
          'tested nothing that counts'], want_judge_calls=1 + JUDGE_TRIES)

    print('mutation_dispatch selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if '--selftest' in argv[1:]:
        return selftest()
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='command', required=True)
    e = sub.add_parser('ensure')
    e.add_argument('repository')
    e.add_argument('sha')
    e.add_argument('--workflow', default='mutation.yml')
    e.add_argument('--manifest-path', default=plan.ROOT_MANIFEST)
    e.add_argument('--branch', default='main')
    e.add_argument('--wait-minutes', type=int, default=80)
    e.add_argument('--poll-seconds', type=int, default=20)
    a = p.parse_args(argv[1:])
    return ensure(a.repository, a.sha, a.workflow, a.manifest_path, a.branch,
                  a.wait_minutes, a.poll_seconds)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
