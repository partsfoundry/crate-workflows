#!/usr/bin/env python3
"""The rules of stale-pull-requests.yml that this repository owns (name provisional).

    python3 helpers/stale_pull_requests.py exempt-labels --extra TEXT [--github-output PATH]
    python3 helpers/stale_pull_requests.py idle-window [--idle-hours H] [--idle-days D] [--github-output PATH]
    python3 helpers/stale_pull_requests.py stalled --exempt-labels LABELS --pull-requests PATH
        --events-dir DIR [--idle-hours H] [--idle-days D] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py blocked --label LABEL --minutes M --pull-requests PATH
        [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py pool --runs PATH --run-id ID [--minutes M] [--issue N]
        [--body-output PATH] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py --selftest

`exempt-labels` prints `exempt labels: <list>`, the labels that exempt a pull request in this run:
`needs-architect`, then each label of TEXT in order, where TEXT separates labels by commas or
newlines, blanks around a label are dropped and so is an empty one. The list is joined by commas.
With `--github-output PATH`, `labels=<list>` is also appended to PATH. It reads no pull request, so
the list is the same whatever the repository holds.

`idle-window` prints `idle window: <days> days (<hours> hours)` and, with `--github-output PATH`,
writes `hours=<hours>` and `days=<days>` there. `days` is what actions/stale is given as
`days-before-pr-stale`, so the action and `stalled` below count the same window. `idle-days` is a
compatibility alias: a value above zero wins and is converted at 24 hours a day, so a caller
passing `idle-days: 7` keeps 168 hours; the alias at 0 means unset and `idle-hours` is used. A
window of zero or less is refused.

`stalled` says which open pull requests the run labels `stalled` and which lose it, for the step of
`.github/workflows/stale-pull-requests.yml` that corrects actions/stale. The action works around
#1378 badly: it leaves the label on a pull request whose only update made no issue event, such as
a push, and it skips a pull request its saved state already passed. PATH is the flattened answer of
the workflow's GraphQL query, the output of `gh api graphql --paginate --slurp`, one page per entry
with `data.repository.pullRequests.nodes`; DIR/<number>.json is the output of
`gh api --paginate --slurp repos/<owner>/<repo>/issues/<number>/events`, an array of pages, each an
array of events; LABELS is the exempt labels joined by commas. It reads no token and makes no
network call.

A pull request carrying `stalled` loses it when:

- it carries a label of LABELS, compared without case (`actions/stale` skips an exempt pull request
  before it handles labels, so it never removes one); or
- it was updated more than MARGIN_SECONDS after the newest `labeled` event that put `stalled` on
  it. That is the update `actions/stale` misses (actions/stale#1378): a push makes no issue event.
  The margin keeps the label on a pull request whose last update was the stale comment itself,
  which `actions/stale` posts just before it adds the label.

A pull request carrying no `stalled` and no exempt label gains it when its `updatedAt` is at least
the idle window before `--now`, which is the one case the action's own saved state can hide. A
window in hours is why this rule exists: an hour is the working definition of a stall, and the
action is handed that window as `hours / 24` days.

`blocked` says which open pull requests the run labels `blocked`, and which lose it again. It reads
the same PATH and no events. A pull request gets `blocked` when any of these holds:

- `mergeable` is `CONFLICTING`, with no window: the branch cannot merge and nothing else says so;
- `mergeStateStatus` is `BEHIND` and `autoMergeRequest` is set, for at least M minutes since the
  request was made: it waits on a rule or a queue that will never fire;
- `mergeStateStatus` is `BLOCKED` and `autoMergeRequest` is set, and a failed check completed at
  least M minutes ago. GitHub reports `BLOCKED` when a required check fails or a required review is
  missing, and the failing check is what dates the wait. A failing check under any other merge
  state is not required and does not count;
- it is a draft whose body carries no `Blocked on:` line, and no window: it is invisible to
  auto-merge until someone states the blocker.

The label comes off a pull request that carries it when none of the four holds.

A pull request in the base branch's merge queue is not blocked by either armed shape. GitHub clears
`autoMergeRequest` when it enqueues one, so a rule that reads only that field calls a queued pull
request unarmed; `mergeQueueEntry` is read beside it for that reason. The queue is working the
entry at the position it gives, so the label comes off a queued pull request with that position
named, and a pull request that is neither armed nor queued keeps the reason it had.

`pool` says whether this repository's runner pool is starved, and what the sweep should do about the
one tracking issue that records it. PATH is the answer of
`gh api repos/<owner>/<repo>/actions/runs?per_page=100`, one page, or the array of pages its
`--slurp` form makes; each page carries `workflow_runs`. It is read with the same token and the same
permissions the rest of the job uses. ID is the run the sweep is executing in; it is left out of the
count, because the sweep's own run is in progress whenever this step runs, and counting it would hide
every starvation.

The pool is starved when at least one run is `queued`, no run is `in_progress`, and the oldest
queued run was created more than M minutes before `--now`. M defaults to 20. A queued run has no
runner assigned, so nothing in the repository moves until one is free, and every pull request
waiting on a check waits on the ceiling rather than on its own code. That is why the finding is on
the repository and not on a pull request: eleven armed pull requests can each be green on an earlier
head while the pool they share holds nothing.

`pool` prints one line and writes no label:

- `open issue: <n> queued, none in progress, the oldest for <m> minutes` when the pool is starved
  and ISSUE is 0 or absent. The step opens the tracking issue with the body `--body-output` writes.
- `keep issue #<N>: still starved, <n> queued, none in progress, the oldest for <m> minutes` when it
  is starved and N is open. The issue already names this episode, and one finding per episode is the
  rule, so the step writes nothing.
- `close issue #<N>: <n> runs in progress`, `close issue #<N>: nothing has waited more than <m>
  minutes` or `close issue #<N>: no open runs` when it is not starved and N is open. The step
  comments and closes.

`--body-output PATH` writes the issue's body whenever the pool is starved: the state, the recovery
(keep the change that unblocks, cancel the rest by id, re-run those ids once it lands) and one row
per queued run with its id, the time it was queued and how long it has waited.

`stalled` prints one line per pull request it would change on standard output and nothing else,
`add #<number>: <reason>`, `remove #<number>: <reason>` or `keep #<number>: <reason>`; `blocked`
prints `blocked on #<number>: <shapes>` or `blocked off #<number>: <reason>`. A pull request neither
rule would change and that carries no label gets no line. Each exits 0 when every pull request was
decided, and 1, with one line `stale_pull_requests: <what failed>` on standard error, when a file
cannot be read or parsed, a pull request lacks a field the rules read, a `labeled` event for stalled
lacks `created_at`, or a time does not parse; `pool` exits 1 the same way when a run lacks `id`,
`status` or, queued, `created_at`, or its window is not above zero; it prints the decisions made
before the failure. Bad usage exits 2.
"""

import argparse
import contextlib
import datetime
import io
import json
import os
import re
import sys
import tempfile

ALWAYS_EXEMPT = 'needs-architect'  # the hold label; a pull request carrying it waits on a ruling
LABEL = 'stalled'
BLOCKED = 'blocked'
MARGIN_SECONDS = 60
HOUR_SECONDS = 3600
CONFLICTING = 'CONFLICTING'
BEHIND = 'BEHIND'
BLOCKED_STATE = 'BLOCKED'
FAILED_CONCLUSIONS = ('FAILURE', 'TIMED_OUT', 'ACTION_REQUIRED', 'STARTUP_FAILURE')
FAILED_STATES = ('FAILURE', 'ERROR')
QUEUED = 'queued'
IN_PROGRESS = 'in_progress'
STARVED_MINUTES = 20  # the queue a pool may hold before it is starved rather than provisioned
POOL_MARKER = '<!-- starved-pool -->'  # the first line of the one issue an episode gets
# `Blocked on: #267`, `**Blocked on:** #267` and a quoted line all state the blocker.
BLOCKED_ON = re.compile(r'^[\s>*_]*\**\s*blocked on\s*:')
STALLED_FIELDS = ('number', 'updatedAt', 'labels')
BLOCKED_FIELDS = ('number', 'updatedAt', 'labels', 'isDraft', 'body', 'mergeable',
                  'mergeStateStatus', 'autoMergeRequest', 'mergeQueueEntry', 'commits')


def exempt_labels(extra):
    """[labels]: needs-architect, then the caller's, split on commas and newlines."""
    names = [part.strip() for part in extra.replace('\n', ',').split(',')]
    return [ALWAYS_EXEMPT] + [name for name in names if name]


def resolved_hours(idle_hours, idle_days):
    """The idle window in hours; the days alias wins when it is above zero."""
    if idle_days < 0:
        raise ValueError('idle-days cannot be less than zero')
    hours = idle_days * 24 if idle_days > 0 else idle_hours
    if hours <= 0:
        raise ValueError('the idle window must be more than zero hours')
    return float(hours)


def moment(text):
    """A GitHub timestamp (`2026-12-14T03:13:00Z`) as an aware datetime."""
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))


def now_of(text):
    """`--now` as an aware datetime, or the current time in UTC."""
    return moment(text) if text else datetime.datetime.now(datetime.timezone.utc)


def pages_of(path):
    """The JSON array of pages in PATH, one per graphql page."""
    with open(path, encoding='utf-8') as source:
        pages = json.load(source)
    if not isinstance(pages, list) or not pages:
        raise ValueError(f'{path} is not a non-empty array of pages')
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError(f'{path} holds a page that is not an object')
    return pages


def open_pull_requests(path):
    """[pull request nodes] from the graphql pages in PATH, every page flattened into one list."""
    nodes = []
    for page in pages_of(path):
        try:
            nodes.extend(page['data']['repository']['pullRequests']['nodes'])
        except KeyError as error:
            raise ValueError(f'{path} lacks {error}') from None
        except TypeError:
            raise ValueError(f'{path} holds a page whose pull requests are not a list') from None
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError(f'{path} holds a pull request that is not an object')
    return nodes


def labels_of(pull_request):
    """[label names] on one pull request, as the graphql node lists them."""
    labels = pull_request['labels']
    if not isinstance(labels, dict) or not isinstance(labels.get('nodes'), list):
        raise ValueError(f'pull request #{pull_request["number"]} has a labels field without nodes')
    for label in labels['nodes']:
        if not isinstance(label, dict) or 'name' not in label:
            raise ValueError(f'pull request #{pull_request["number"]} has a label without a name')
    return [label['name'] for label in labels['nodes']]


def removal(pull_request, exempt, labeled_at):
    """The reason to remove `stalled` from one pull request, or None to keep it.

    pull_request is one node of the workflow's graphql answer; exempt is the lowercased list
    `stalled` builds from LABELS; labeled_at() returns the newest time `stalled` went on, or None,
    and is called only after the exempt labels are checked, so the events file is not read for an
    exempt pull request.
    """
    names = {name.lower() for name in exempt}
    for name in labels_of(pull_request):
        if name.lower() in names:
            return f'carries the exempt label {name}'
    at = labeled_at()
    if at is None:
        return None
    seconds = (moment(pull_request['updatedAt']) - moment(at)).total_seconds()
    if seconds > MARGIN_SECONDS:
        return f'updated {int(seconds)} seconds after {LABEL} went on'
    return None


def stalled_decision(pull_request, exempt, window_seconds, now, labeled_at):
    """The line for one pull request, or None when the run would leave it alone.

    labeled_at() is the newest time `stalled` went on, or None; it caches, so the keep line below
    reads the same answer removal did.
    """
    number = pull_request['number']
    carried = {name.lower() for name in labels_of(pull_request)}
    if LABEL in carried:
        reason = removal(pull_request, exempt, labeled_at)
        if reason is not None:
            return f'remove #{number}: {reason}'
        at = labeled_at()
        if at is not None:
            seconds = int((moment(pull_request['updatedAt']) - moment(at)).total_seconds())
            return f'keep #{number}: updated {seconds} seconds after {LABEL} went on'
        return f'keep #{number}: no labeled event for {LABEL}'
    if carried & {name.lower() for name in exempt}:
        return None
    seconds = (now - moment(pull_request['updatedAt'])).total_seconds()
    if seconds >= window_seconds:
        return f'add #{number}: idle {int(seconds // 60)} minutes'
    return None


def newest_labeled(events):
    """The newest created_at of a `labeled` event for `stalled`, or None."""
    times = [event['created_at'] for event in events
             if event.get('event') == 'labeled' and (event.get('label') or {}).get('name') == LABEL]
    return max(times, key=moment) if times else None


def newest_failure(pull_request):
    """The newest completedAt of a failed check on the head commit, or None.

    A check run carries `completedAt`; a legacy commit status carries `createdAt`, which is when it
    reported that state, so the two are read in that order.
    """
    times = []
    for node in pull_request['commits']['nodes']:
        commit = node.get('commit') or {}
        rollup = commit.get('statusCheckRollup') or {}
        contexts = (rollup.get('contexts') or {}).get('nodes') or []
        for context in contexts:
            failed = (context.get('conclusion') in FAILED_CONCLUSIONS
                      or context.get('state') in FAILED_STATES)
            when = context.get('completedAt') or context.get('createdAt')
            if failed and when:
                times.append(when)
    return max(times, key=moment) if times else None


def blocked_on(body):
    """True when the body carries a line that names the blocker."""
    return any(BLOCKED_ON.match(line.lower()) for line in body.splitlines())


def queue_position(pull_request):
    """The position of the pull request's merge queue entry, or None when it has none."""
    entry = pull_request['mergeQueueEntry']
    if entry is None:
        return None
    if not isinstance(entry, dict) or 'position' not in entry:
        raise ValueError(f'pull request #{pull_request["number"]} has a queue entry without a '
                         f'position')
    try:
        return int(entry['position'])
    except (TypeError, ValueError):
        raise ValueError(f'pull request #{pull_request["number"]} has a queue position that is '
                         f'not a number') from None


def blocked_shapes(pull_request, minutes, now):
    """[shapes] that make one pull request blocked, in the order they are read."""
    shapes = []
    if pull_request['mergeable'] == CONFLICTING:
        shapes.append(f'mergeable {CONFLICTING}')
    # A queued entry is one GitHub has already cleared auto-merge for, and the queue is working it:
    # neither armed shape holds, so reading `autoMergeRequest` alone would call it unarmed.
    if queue_position(pull_request) is not None:
        return shapes
    armed_at = (pull_request['autoMergeRequest'] or {}).get('enabledAt')
    state = pull_request['mergeStateStatus']
    if state == BEHIND and armed_at:
        if (now - moment(armed_at)).total_seconds() >= minutes * 60:
            shapes.append(f'armed and {BEHIND} since {armed_at}')
    if state == BLOCKED_STATE and armed_at:
        failed = newest_failure(pull_request)
        if failed is not None and (now - moment(failed)).total_seconds() >= minutes * 60:
            shapes.append(f'armed with a failing required check since {failed}')
    if pull_request['isDraft'] and not blocked_on(pull_request['body'] or ''):
        shapes.append('draft with no Blocked on: line')
    return shapes


def checked(pull_request, fields):
    """Raise ValueError unless the pull request carries every field the rules read."""
    if not isinstance(pull_request, dict):
        raise ValueError('a pull request is not an object')
    for field in fields:
        if field not in pull_request:
            raise ValueError(f'a pull request lacks {field}')
    labels_of(pull_request)


def events_of(number, events_dir):
    """The events in DIR/<number>.json, every page flattened into one list."""
    path = os.path.join(events_dir, f'{number}.json')
    with open(path, encoding='utf-8') as source:
        pages = json.load(source)
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise ValueError(f'{path} is not an array of pages')
    events = [event for page in pages for event in page]
    if any(not isinstance(event, dict) for event in events):
        raise ValueError(f'{path} holds an event that is not an object')
    return events


def stalled(exempt_labels_text, pull_requests_path, events_dir, idle_hours, idle_days, now, out):
    """Write a stalled decision line per pull request to out; return the exit code."""
    exempt = [part.strip().lower() for part in exempt_labels_text.split(',') if part.strip()]
    try:
        window = resolved_hours(idle_hours, idle_days) * HOUR_SECONDS
        for pull_request in open_pull_requests(pull_requests_path):
            checked(pull_request, STALLED_FIELDS)
            labeled = {}

            def labeled_at(number=pull_request['number']):
                labeled['at'] = newest_labeled(events_of(number, events_dir))
                return labeled['at']

            line = stalled_decision(pull_request, exempt, window, now, labeled_at)
            if line is not None:
                print(line, file=out)
    except OSError as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    except KeyError as error:
        print(f'stale_pull_requests: an event lacks {error}', file=sys.stderr)
        return 1
    except (ValueError, TypeError) as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    return 0


def blocked(label, minutes, pull_requests_path, now, out):
    """Write a blocked decision line per pull request to out; return the exit code."""
    try:
        if minutes <= 0:
            raise ValueError('the blocked window must be more than zero minutes')
        for pull_request in open_pull_requests(pull_requests_path):
            checked(pull_request, BLOCKED_FIELDS)
            number = pull_request['number']
            shapes = blocked_shapes(pull_request, minutes, now)
            if shapes:
                print(f'blocked on #{number}: ' + '; '.join(shapes), file=out)
            elif label.lower() in {name.lower() for name in labels_of(pull_request)}:
                position = queue_position(pull_request)
                reason = 'none of the blocked shapes holds'
                if position is not None:
                    reason = f'queued at position {position}, and the queue is working it'
                print(f'blocked off #{number}: {reason}', file=out)
    except OSError as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    except KeyError as error:
        print(f'stale_pull_requests: an event lacks {error}', file=sys.stderr)
        return 1
    except (ValueError, TypeError) as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    return 0


def quantity(count, one, many):
    """`1 run`, `3 runs`: the count with the word that fits it."""
    return f'{count} {one if count == 1 else many}'


def window_text(minutes):
    """`20 minutes`, `1.5 minutes`: a window as the lines and the body state it."""
    if float(minutes).is_integer():
        return quantity(int(minutes), 'minute', 'minutes')
    return f'{minutes:g} minutes'


def run_pages(path):
    """[pages] from PATH: one page as `gh api` answers it, or the array `--slurp` makes of several."""
    with open(path, encoding='utf-8') as source:
        answer = json.load(source)
    pages = answer if isinstance(answer, list) else [answer]
    if not pages or any(not isinstance(page, dict) for page in pages):
        raise ValueError(f'{path} is neither a page nor an array of pages')
    return pages


def workflow_runs(path):
    """[workflow runs] from the actions runs pages in PATH, every page flattened into one list."""
    runs = []
    for page in run_pages(path):
        if not isinstance(page.get('workflow_runs'), list):
            raise ValueError(f'{path} holds a page without a workflow_runs list')
        runs.extend(page['workflow_runs'])
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError(f'{path} holds a workflow run that is not an object')
        for field in ('id', 'status'):
            if field not in run:
                raise ValueError(f'a workflow run lacks {field}')
    return runs


def pool_queues(runs, run_id):
    """([queued runs], the number in progress), with the sweep's own run left out.

    The sweep's run is in progress for as long as this rule is being read, so counting it would
    make every answer say the pool is running and no starvation would ever be seen.
    """
    queued, running = [], 0
    for run in runs:
        if run['id'] == run_id:
            continue
        if run['status'] == QUEUED:
            if 'created_at' not in run:
                raise ValueError(f'queued run {run["id"]} lacks created_at')
            queued.append(run)
        elif run['status'] == IN_PROGRESS:
            running += 1
    return queued, running


def waited(run, now):
    """Whole minutes one queued run has waited at NOW."""
    return int((now - moment(run['created_at'])).total_seconds() // 60)


def by_queue_time(queued):
    """[runs] oldest first, ties by id, so the same answer reads the same twice."""
    return sorted(queued, key=lambda run: (run['created_at'], run['id']))


def pool_body(queued, now):
    """The tracking issue's body for one starved pool: the state and the recovery."""
    oldest = by_queue_time(queued)[0]
    rows = [f'| {run["id"]} | {run["created_at"]} | '
            f'{quantity(waited(run, now), "minute", "minutes")} |'
            for run in by_queue_time(queued)]
    return '\n'.join([
        POOL_MARKER, '',
        f'The runner pool is starved: {quantity(len(queued), "run is", "runs are")} queued and none '
        f'is in progress, and the oldest has waited '
        f'{quantity(waited(oldest, now), "minute", "minutes")} (run {oldest["id"]}).',
        'A queued run holds no runner, so nothing in this repository moves until one is free, and '
        'every pull request waiting on a check is waiting on this rather than on its own code.', '',
        '### Recovery', '',
        '1. Keep the change that unblocks the rest, and nothing else.',
        '2. Cancel every other queued run by id: `gh run cancel <id>`. A cancelled run holds no '
        'slot.',
        '3. Once the unblocker has landed, re-run each cancelled id: `gh run rerun <id>`. It '
        'rebuilds against the new base.', '',
        '| run | queued since | waited |',
        '| --- | --- | --- |',
        *rows, ''])


def pool_decision(runs, run_id, minutes, issue, now):
    """(the step's line or None, the issue body when starved or None) for one repository's runs."""
    queued, running = pool_queues(runs, run_id)
    oldest = max((waited(run, now) for run in queued), default=0)
    longest = max((now - moment(run['created_at'])).total_seconds() for run in queued) if queued \
        else 0
    if queued and running == 0 and longest > minutes * 60:
        state = (f'{len(queued)} queued, none in progress, '
                 f'the oldest for {quantity(oldest, "minute", "minutes")}')
        if issue:
            return f'keep issue #{issue}: still starved, {state}', pool_body(queued, now)
        return f'open issue: {state}', pool_body(queued, now)
    if not issue:
        return None, None
    if running:
        return f'close issue #{issue}: {quantity(running, "run is", "runs are")} in progress', None
    if queued:
        return f'close issue #{issue}: nothing has waited more than {window_text(minutes)}', None
    return f'close issue #{issue}: no open runs', None


def pool(runs_path, run_id, minutes, issue, body_path, now, out):
    """Write the pool decision line to out and the issue body to body_path; return the exit code."""
    try:
        if minutes <= 0:
            raise ValueError('the pool window must be more than zero minutes')
        if issue < 0:
            raise ValueError('the issue number cannot be less than zero')
        line, body = pool_decision(workflow_runs(runs_path), run_id, minutes, issue, now)
        if line is not None:
            print(line, file=out)
        if body is not None and body_path:
            with open(body_path, 'w', encoding='utf-8') as written:
                written.write(body)
    except OSError as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    except (KeyError, ValueError, TypeError) as error:
        print(f'stale_pull_requests: {error}', file=sys.stderr)
        return 1
    return 0


def first_difference(expected, got):
    """(expected line, got line) for the first line that differs, or None; <end of output> is None."""
    for index in range(max(len(expected), len(got))):
        want = expected[index] if index < len(expected) else None
        have = got[index] if index < len(got) else None
        if want != have:
            return (want if want is not None else '<end of output>',
                    have if have is not None else '<end of output>')
    return None


def selftest():
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    # exempt-labels: the configured list, needs-architect first.
    check('no caller labels: needs-architect alone', exempt_labels(''), ['needs-architect'])
    check('commas and newlines both split, blanks dropped',
          exempt_labels('needs-bench, bump-blocked\nheld\n'),
          ['needs-architect', 'needs-bench', 'bump-blocked', 'held'])
    check('empty entries dropped', exempt_labels(' , ,\n\n'), ['needs-architect'])

    # the idle window: an hour by default, the days alias converted, zero and less refused.
    check('an hour is the default window', resolved_hours(1, 0), 1.0)
    check('a fraction of an hour passes through', resolved_hours(0.5, 0), 0.5)
    check('seven days is 168 hours', resolved_hours(1, 7), 168.0)
    for bad in ((0, 0), (-1, 0), (1, -1), (0, 0.0)):
        try:
            resolved_hours(*bad)
        except ValueError:
            pass
        else:
            check(f'the window {bad} is refused', 'accepted', 'refused')

    # the fixtures: a fixed --now, so an hour is a number here rather than the clock.
    fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures',
                            'stale-pull-requests')
    now = now_of('2026-12-01T02:00:00Z')
    for name, run, expected_file in (
            ('stalled', lambda out: stalled(' needs-architect, needs-bench ,',
                                            os.path.join(fixtures, 'pull-requests.json'),
                                            os.path.join(fixtures, 'events'), 1, 0, now, out),
             'expected.txt'),
            ('blocked', lambda out: blocked(BLOCKED, 60, os.path.join(fixtures, 'pull-requests.json'),
                                            now, out),
             'expected-blocked.txt')):
        so_far = io.StringIO()
        status = run(so_far)
        with open(os.path.join(fixtures, expected_file), encoding='utf-8') as source:
            expected = source.read().splitlines()
        difference = first_difference(expected, so_far.getvalue().splitlines())
        if difference is not None:
            print(f'stale_pull_requests selftest FAILED at {name} fixtures: '
                  f'expected {difference[0]!r}, got {difference[1]!r}')
            return 1
        if status != 0:
            print(f'stale_pull_requests selftest FAILED at {name} fixtures: expected return 0, '
                  f'got {status}')
            return 1

    # The pool: every case's line, the body it writes once, and the twenty-minute edge. Its
    # fixtures are dated 2026-12-15, so they read their own --now rather than the stalled ones'.
    pool_dir = os.path.join(fixtures, 'pool')
    pool_now = now_of('2026-12-15T03:10:00Z')
    for name, run_id, issue, expected in (
            ('runs-starved.json', 9006, 0,
             'open issue: 3 queued, none in progress, the oldest for 31 minutes'),
            ('runs-starved.json', 9006, 12,
             'keep issue #12: still starved, 3 queued, none in progress, the oldest for 31 minutes'),
            ('runs-starved.json', 9999, 0, ''),
            ('runs-running.json', 9014, 12, 'close issue #12: 1 run is in progress'),
            ('runs-young.json', 9024, 7, 'close issue #7: nothing has waited more than 20 minutes'),
            ('runs-idle.json', 9033, 7, 'close issue #7: no open runs')):
        with tempfile.TemporaryDirectory() as scratch:
            body = os.path.join(scratch, 'body.md')
            printed = io.StringIO()
            status = pool(os.path.join(pool_dir, name), run_id, float(STARVED_MINUTES), issue,
                          body, pool_now, printed)
            wrote = os.path.exists(body)
        if status != 0:
            print(f'stale_pull_requests selftest FAILED at the pool {name}: expected 0, got {status}')
            return 1
        check(f'the pool line for {name} with issue {issue}', printed.getvalue().splitlines(),
              [expected] if expected else [])
        check(f'the pool body for {name} with issue {issue} is written only when starved',
              wrote, bool(expected.startswith(('open', 'keep'))))

    with tempfile.TemporaryDirectory() as scratch:
        body = os.path.join(scratch, 'body.md')
        status = pool(os.path.join(pool_dir, 'runs-starved.json'), 9006, float(STARVED_MINUTES), 0,
                      body, pool_now, io.StringIO())
        got = None
        if status == 0 and os.path.exists(body):
            with open(body, encoding='utf-8') as written:
                got = written.read()
    with open(os.path.join(pool_dir, 'expected-body.md'), encoding='utf-8') as source:
        check('the pool body names the state and the recovery', got, source.read())

    # One page, as `gh api` answers without --paginate, reads the same as its slurped array.
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, 'runs.json')
        with open(os.path.join(pool_dir, 'runs-starved.json'), encoding='utf-8') as source:
            first_page = json.load(source)[0]
        with open(path, 'w', encoding='utf-8') as out:
            json.dump(first_page, out)
        printed = io.StringIO()
        status = pool(path, 9006, float(STARVED_MINUTES), 0, None, pool_now, printed)
    check('a single page reads like the slurped array', (status, printed.getvalue().splitlines()),
          (0, ['open issue: 3 queued, none in progress, the oldest for 31 minutes']))

    # Twenty minutes exactly is a busy pool; one second more is a starved one.
    queued_at = lambda created: {'id': 1, 'status': QUEUED, 'created_at': created}  # noqa: E731
    check('a run queued 20 minutes is not starved',
          pool_decision([queued_at('2026-12-15T02:50:00Z')], 0, float(STARVED_MINUTES), 0,
                        pool_now)[0], None)
    check('a run queued 20 minutes and a second is starved',
          pool_decision([queued_at('2026-12-15T02:49:59Z')], 0, float(STARVED_MINUTES), 0,
                        pool_now)[0],
          'open issue: 1 queued, none in progress, the oldest for 20 minutes')

    # The pool's failures: one line on stderr, no traceback, exit 1.
    for case, document, minutes in (
            ('(g) a page without workflow_runs', [{'total_count': 0}], float(STARVED_MINUTES)),
            ('(h) a run without a status',
             [{'total_count': 1, 'workflow_runs': [
                 {'id': 1, 'created_at': '2026-12-15T02:00:00Z'}]}], float(STARVED_MINUTES)),
            ('(i) a queued run without created_at',
             [{'total_count': 1, 'workflow_runs': [{'id': 1, 'status': QUEUED}]}],
             float(STARVED_MINUTES)),
            ('(j) a window of zero minutes',
             [{'total_count': 1, 'workflow_runs': [
                 {'id': 1, 'status': QUEUED, 'created_at': '2026-12-15T02:00:00Z'}]}], 0.0)):
        with tempfile.TemporaryDirectory() as scratch:
            path = os.path.join(scratch, 'runs.json')
            with open(path, 'w', encoding='utf-8') as out:
                json.dump(document, out)
            noise = io.StringIO()
            with contextlib.redirect_stderr(noise):
                status = pool(path, 0, minutes, 0, None, pool_now, io.StringIO())
        if status != 1:
            print(f'stale_pull_requests selftest FAILED at {case}: expected 1, got {status}')
            return 1
        lines = noise.getvalue().splitlines()
        if len(lines) != 1 or 'Traceback' in noise.getvalue():
            print(f'stale_pull_requests selftest FAILED at {case}: expected one line on stderr and '
                  f'no traceback, got {noise.getvalue()!r}')
            return 1

    # The four stalled failures, a blocked one, and the shapes a bad answer takes.
    pages = lambda nodes: [{"data": {"repository": {"pullRequests": {"nodes": nodes}}}}]  # noqa: E731
    node = lambda **extra: dict({  # noqa: E731
        'number': 1, 'updatedAt': '2026-12-01T00:00:10Z',
        'labels': {'nodes': [{'name': 'stalled'}]}, 'isDraft': False, 'body': '',
        'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN', 'autoMergeRequest': None,
        'mergeQueueEntry': None, 'commits': {'nodes': []}}, **extra)

    def run_stalled(path, events_dir, out):
        return stalled('needs-architect', path, events_dir, 1, 0, now, out)

    def run_blocked(path, events_dir, out):
        return blocked(BLOCKED, 60, path, now, out)

    failures = [
        ('(a) no updatedAt',
         pages([{k: v for k, v in node().items() if k != 'updatedAt'}]),
         None, run_stalled),
        ('(b) an exempt pull request lacks a field',
         pages([{'number': 1, 'labels': {'nodes': [{'name': 'needs-architect'}]}}]),
         [[{"event": "labeled", "created_at": "2026-12-01T00:00:00Z",
            "label": {"name": "stalled"}}]], run_stalled),
        ('(c) events are not pages',
         pages([node()]),
         [{"event": "labeled", "created_at": "2026-12-01T00:00:00Z",
           "label": {"name": "stalled"}}], run_stalled),
        ('(d) a labeled event lacks created_at',
         pages([node()]),
         [[{"event": "labeled", "label": {"name": "stalled"}}]], run_stalled),
        ('(e) a blocked pull request lacks mergeable',
         pages([{k: v for k, v in node(labels={'nodes': []}).items() if k != 'mergeable'}]),
         None, run_blocked),
        ('(f) the answer is not pages of pull requests',
         [{"data": {"repository": {"pullRequests": None}}}],
         None, run_blocked),
        ('(g) a queue entry without a position',
         pages([node(labels={'nodes': []}, mergeQueueEntry={'state': 'QUEUED'})]),
         None, run_blocked),
    ]
    for case, pull_requests, events, rule in failures:
        with tempfile.TemporaryDirectory() as scratch:
            events_dir = os.path.join(scratch, 'events')
            os.mkdir(events_dir)
            with open(os.path.join(scratch, 'pull-requests.json'), 'w', encoding='utf-8') as out:
                json.dump(pull_requests, out)
            if events is not None:
                with open(os.path.join(events_dir, '1.json'), 'w', encoding='utf-8') as out:
                    json.dump(events, out)
            noise = io.StringIO()
            with contextlib.redirect_stderr(noise):
                status = rule(os.path.join(scratch, 'pull-requests.json'), events_dir,
                              io.StringIO())
        if status != 1:
            print(f'stale_pull_requests selftest FAILED at {case}: expected 1, got {status}')
            return 1
        lines = noise.getvalue().splitlines()
        if len(lines) != 1 or 'Traceback' in noise.getvalue():
            print(f'stale_pull_requests selftest FAILED at {case}: expected one line on stderr and '
                  f'no traceback, got {noise.getvalue()!r}')
            return 1

    # main: the command lines the workflow runs, down to the lines printed.
    with tempfile.TemporaryDirectory() as scratch:
        output = os.path.join(scratch, 'output')
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = main(['stale_pull_requests.py', 'exempt-labels', '--extra=held, -dash',
                           '--github-output', output])
        check('main exempt-labels exits 0', status, 0)
        check('main exempt-labels prints the list', printed.getvalue(),
              'exempt labels: needs-architect,held,-dash\n')
        with open(output) as written:
            check('main exempt-labels writes the output', written.read(),
                  'labels=needs-architect,held,-dash\n')

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = main(['stale_pull_requests.py', 'idle-window', '--idle-hours', '1',
                           '--idle-days', '0', '--github-output', output])
        check('main idle-window exits 0', status, 0)
        check('main idle-window prints an hour', printed.getvalue(),
              'idle window: 0.041666666666666664 days (1.0 hours)\n')
        with open(output) as written:
            check('main idle-window writes the output, appended', written.read(),
                  'labels=needs-architect,held,-dash\n'
                  'hours=1.0\ndays=0.041666666666666664\n')

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = main(['stale_pull_requests.py', 'pool', '--runs',
                           os.path.join(pool_dir, 'runs-starved.json'), '--run-id', '9006',
                           '--now', '2026-12-15T03:10:00Z'])
        check('main pool exits 0', status, 0)
        check('main pool prints the open line', printed.getvalue(),
              'open issue: 3 queued, none in progress, the oldest for 31 minutes\n')

        noise = io.StringIO()
        with contextlib.redirect_stderr(noise):
            status = main(['stale_pull_requests.py', 'pool', '--runs',
                           os.path.join(pool_dir, 'runs-starved.json'), '--run-id', '9006',
                           '--minutes', '0'])
        check('main pool refuses a window of zero', status, 1)
        check('main pool says why', noise.getvalue().splitlines(),
              ['stale_pull_requests: the pool window must be more than zero minutes'])

    print('stale_pull_requests selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if '--selftest' in argv[1:]:
        return selftest()
    parser = argparse.ArgumentParser(prog='stale_pull_requests.py', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('exempt-labels')
    listing.add_argument('--extra', required=True)
    listing.add_argument('--github-output')
    window = commands.add_parser('idle-window')
    window.add_argument('--idle-hours', type=float, default=1.0)
    window.add_argument('--idle-days', type=float, default=0.0)
    window.add_argument('--github-output')
    stalling = commands.add_parser('stalled')
    stalling.add_argument('--exempt-labels', required=True)
    stalling.add_argument('--pull-requests', required=True)
    stalling.add_argument('--events-dir', required=True)
    stalling.add_argument('--idle-hours', type=float, default=1.0)
    stalling.add_argument('--idle-days', type=float, default=0.0)
    stalling.add_argument('--now')
    blocking = commands.add_parser('blocked')
    blocking.add_argument('--label', default=BLOCKED)
    blocking.add_argument('--minutes', type=float, default=60.0)
    blocking.add_argument('--pull-requests', required=True)
    blocking.add_argument('--now')
    pooling = commands.add_parser('pool')
    pooling.add_argument('--runs', required=True)
    pooling.add_argument('--run-id', type=int, required=True)
    pooling.add_argument('--minutes', type=float, default=float(STARVED_MINUTES))
    pooling.add_argument('--issue', type=int, default=0)
    pooling.add_argument('--body-output')
    pooling.add_argument('--now')
    arguments = parser.parse_args(argv[1:])
    if arguments.command == 'exempt-labels':
        joined = ','.join(exempt_labels(arguments.extra))
        print(f'exempt labels: {joined}')
        if arguments.github_output:
            with open(arguments.github_output, 'a') as out:
                out.write(f'labels={joined}\n')
        return 0
    if arguments.command == 'idle-window':
        try:
            hours = resolved_hours(arguments.idle_hours, arguments.idle_days)
        except ValueError as error:
            print(f'stale_pull_requests: {error}', file=sys.stderr)
            return 1
        days = hours / 24
        print(f'idle window: {days!r} days ({hours!r} hours)')
        if arguments.github_output:
            with open(arguments.github_output, 'a') as out:
                out.write(f'hours={hours!r}\ndays={days!r}\n')
        return 0
    if arguments.command == 'stalled':
        return stalled(arguments.exempt_labels, arguments.pull_requests, arguments.events_dir,
                       arguments.idle_hours, arguments.idle_days, now_of(arguments.now),
                       sys.stdout)
    if arguments.command == 'pool':
        return pool(arguments.runs, arguments.run_id, arguments.minutes, arguments.issue,
                    arguments.body_output, now_of(arguments.now), sys.stdout)
    return blocked(arguments.label, arguments.minutes, arguments.pull_requests,
                   now_of(arguments.now), sys.stdout)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
