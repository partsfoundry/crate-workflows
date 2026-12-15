#!/usr/bin/env python3
"""The rules of stale-pull-requests.yml that this repository owns (name provisional).

    python3 helpers/stale_pull_requests.py exempt-labels --extra TEXT [--github-output PATH]
    python3 helpers/stale_pull_requests.py idle-window [--idle-hours H] [--idle-days D] [--github-output PATH]
    python3 helpers/stale_pull_requests.py stalled --exempt-labels LABELS --pull-requests PATH
        --events-dir DIR [--idle-hours H] [--idle-days D] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py blocked --label LABEL --minutes M --pull-requests PATH
        [--now TIMESTAMP]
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

`stalled` prints one line per pull request it would change on standard output and nothing else,
`add #<number>: <reason>`, `remove #<number>: <reason>` or `keep #<number>: <reason>`; `blocked`
prints `blocked on #<number>: <shapes>` or `blocked off #<number>: <reason>`. A pull request neither
rule would change and that carries no label gets no line. Each exits 0 when every pull request was
decided, and 1, with one line `stale_pull_requests: <what failed>` on standard error, when a file
cannot be read or parsed, a pull request lacks a field the rules read, a `labeled` event for stalled
lacks `created_at`, or a time does not parse; it prints the decisions made before the failure. Bad
usage exits 2.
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
# `Blocked on: #267`, `**Blocked on:** #267` and a quoted line all state the blocker.
BLOCKED_ON = re.compile(r'^[\s>*_]*\**\s*blocked on\s*:')
STALLED_FIELDS = ('number', 'updatedAt', 'labels')
BLOCKED_FIELDS = ('number', 'updatedAt', 'labels', 'isDraft', 'body', 'mergeable',
                  'mergeStateStatus', 'autoMergeRequest', 'commits')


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


def blocked_shapes(pull_request, minutes, now):
    """[shapes] that make one pull request blocked, in the order they are read."""
    shapes = []
    if pull_request['mergeable'] == CONFLICTING:
        shapes.append(f'mergeable {CONFLICTING}')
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
                print(f'blocked off #{number}: none of the blocked shapes holds', file=out)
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

    # The four stalled failures, a blocked one, and the shapes a bad answer takes.
    pages = lambda nodes: [{"data": {"repository": {"pullRequests": {"nodes": nodes}}}}]  # noqa: E731
    node = lambda **extra: dict({  # noqa: E731
        'number': 1, 'updatedAt': '2026-12-01T00:00:10Z',
        'labels': {'nodes': [{'name': 'stalled'}]}, 'isDraft': False, 'body': '',
        'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN', 'autoMergeRequest': None,
        'commits': {'nodes': []}}, **extra)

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
    return blocked(arguments.label, arguments.minutes, arguments.pull_requests,
                   now_of(arguments.now), sys.stdout)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
