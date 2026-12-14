#!/usr/bin/env python3
"""The rules of stale-pull-requests.yml that this repository owns (name provisional).

    python3 helpers/stale_pull_requests.py exempt-labels --extra TEXT [--github-output PATH]
    python3 helpers/stale_pull_requests.py removals --repository OWNER/REPO --exempt LIST
    python3 helpers/stale_pull_requests.py --selftest

`exempt-labels` prints `exempt labels: <list>`, the labels that exempt a pull request in this run:
`needs-architect`, then each label of TEXT in order, where TEXT separates labels by commas or
newlines, blanks around a label are dropped and so is an empty one. The list is joined by commas.
With `--github-output PATH`, `labels=<list>` is also appended to PATH. It reads no pull request, so
the list is the same whatever the repository holds.

`removals` needs GH_TOKEN in the environment. It reads the repository's open pull requests labeled
`stalled` and prints one line, `<number><TAB><reason>`, for each one whose label should come off;
it changes nothing. LIST is what `exempt-labels` printed. A pull request loses `stalled` when:

- it carries a label of LIST, compared without case (`actions/stale` skips an exempt pull request
  before it handles labels, so it never removes one); or
- it was updated more than MARGIN_SECONDS after the newest `labeled` event that put `stalled` on
  it. That is the update `actions/stale` misses (actions/stale#1378): a push makes no issue event.
  The margin keeps the label on a pull request whose last update was the stale comment itself,
  which `actions/stale` posts just before it adds the label.

A pull request with no such event keeps its label. The exit code is 0 whatever is printed, 1 when
gh fails or answers something this helper cannot read, 2 for bad usage.
"""

import argparse
import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile

ALWAYS_EXEMPT = 'needs-architect'  # the hold label; a pull request carrying it waits on a ruling
LABEL = 'stalled'
MARGIN_SECONDS = 60
LIMIT = 500  # the most open stalled pull requests one run reads


def exempt_labels(extra):
    """[labels]: needs-architect, then the caller's, split on commas and newlines."""
    names = [part.strip() for part in extra.replace('\n', ',').split(',')]
    return [ALWAYS_EXEMPT] + [name for name in names if name]


def moment(text):
    """A GitHub timestamp (`2026-12-14T03:13:00Z`) as an aware datetime."""
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))


def removal(pull_request, exempt, labeled_at):
    """The reason to remove `stalled` from one pull request, or None to keep it.

    pull_request is one entry of `gh pr list --json number,labels,updatedAt`; exempt is the list
    from exempt_labels; labeled_at(number) returns the newest time `stalled` went on, or None. It is
    called only for a pull request no exempt label covers, since each call costs API requests.
    """
    names = {name.lower() for name in exempt}
    for label in pull_request['labels']:
        if label['name'].lower() in names:
            return f'carries the exempt label {label["name"]}'
    labeled = labeled_at(pull_request['number'])
    if labeled is None:
        return None
    seconds = (moment(pull_request['updatedAt']) - moment(labeled)).total_seconds()
    if seconds > MARGIN_SECONDS:
        return f'updated {int(seconds)} seconds after {LABEL} went on'
    return None


def newest_labeled(events):
    """The newest created_at of a `labeled` event for `stalled`, or None."""
    times = [event['created_at'] for event in events
             if event.get('event') == 'labeled' and (event.get('label') or {}).get('name') == LABEL]
    return max(times, key=moment) if times else None


def gh(arguments):
    """gh's standard output; a failure raises."""
    return subprocess.run(['gh', *arguments], check=True, capture_output=True, text=True).stdout


def removals(repository, exempt, run=gh):
    """[(number, reason)] for the open stalled pull requests whose label should come off."""
    pull_requests = json.loads(run(['pr', 'list', '--repo', repository, '--state', 'open',
                                    '--label', LABEL, '--limit', str(LIMIT),
                                    '--json', 'number,labels,updatedAt']))

    def labeled_at(number):
        pages = json.loads(run(['api', '--paginate', '--slurp',
                                f'repos/{repository}/issues/{number}/events']))
        return newest_labeled([event for page in pages for event in page])

    out = []
    for pull_request in pull_requests:
        reason = removal(pull_request, exempt, labeled_at)
        if reason is not None:
            out.append((pull_request['number'], reason))
    return out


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

    # removal: one pull request at a time, with a stub for the event lookup.
    asked = []

    def at(time):
        def lookup(number):
            asked.append(number)
            return time
        return lookup

    exempt = exempt_labels('needs-bench')

    def pull(number, updated, *labels):
        return {'number': number, 'updatedAt': updated,
                'labels': [{'name': name} for name in (LABEL,) + labels]}

    check('an exempt label removes stalled',
          removal(pull(1, '2026-12-14T00:00:00Z', 'needs-bench'), exempt, at(None)),
          'carries the exempt label needs-bench')
    check('the exempt match ignores case',
          removal(pull(2, '2026-12-14T00:00:00Z', 'Needs-Architect'), exempt, at(None)),
          'carries the exempt label Needs-Architect')
    check('an exempt pull request costs no event lookup', asked, [])
    check('updated 61 seconds after the label: removed',
          removal(pull(3, '2026-12-14T00:01:01Z'), exempt, at('2026-12-14T00:00:00Z')),
          'updated 61 seconds after stalled went on')
    check('updated 60 seconds after the label: kept (the stale comment)',
          removal(pull(4, '2026-12-14T00:01:00Z'), exempt, at('2026-12-14T00:00:00Z')), None)
    check('updated before the label: kept',
          removal(pull(5, '2026-12-13T00:00:00Z'), exempt, at('2026-12-14T00:00:00Z')), None)
    check('no labeled event: kept',
          removal(pull(6, '2026-12-14T09:00:00Z'), exempt, at(None)), None)
    check('a pull request with no exempt label is looked up', asked, [3, 4, 5, 6])

    # newest_labeled: the newest stalled event wins, other events and labels do not count.
    events = [
        {'event': 'labeled', 'label': {'name': LABEL}, 'created_at': '2026-12-10T00:00:00Z'},
        {'event': 'labeled', 'label': {'name': 'held'}, 'created_at': '2026-12-15T00:00:00Z'},
        {'event': 'unlabeled', 'label': {'name': LABEL}, 'created_at': '2026-12-12T00:00:00Z'},
        {'event': 'labeled', 'label': {'name': LABEL}, 'created_at': '2026-12-13T00:00:00Z'},
        {'event': 'closed', 'created_at': '2026-12-16T00:00:00Z'},
    ]
    check('the newest stalled event', newest_labeled(events), '2026-12-13T00:00:00Z')
    check('no stalled event', newest_labeled(events[1:3] + events[4:]), None)

    # removals: the whole path from gh's answers to the lines printed, with gh stubbed.
    listed = [
        pull(10, '2026-12-14T00:00:00Z', 'held'),
        pull(11, '2026-12-14T05:00:00Z'),
        pull(12, '2026-12-14T00:00:30Z'),
    ]
    answers = {
        ('pr', 'list', '--repo', 'o/r', '--state', 'open', '--label', LABEL, '--limit', str(LIMIT),
         '--json', 'number,labels,updatedAt'): json.dumps(listed),
        ('api', '--paginate', '--slurp', 'repos/o/r/issues/11/events'): json.dumps(
            [[events[0]], [events[3]]]),
        ('api', '--paginate', '--slurp', 'repos/o/r/issues/12/events'): json.dumps(
            [[{'event': 'labeled', 'label': {'name': LABEL},
               'created_at': '2026-12-14T00:00:00Z'}]]),
    }
    calls = []

    def run(arguments):
        calls.append(tuple(arguments))
        return answers[tuple(arguments)]

    check('removals over two pages of events',
          removals('o/r', exempt_labels('held'), run),
          [(10, 'carries the exempt label held'),
           (11, 'updated 104400 seconds after stalled went on')])
    check('removals read the events of the two pull requests no label exempts',
          [call[-1] for call in calls[1:]],
          ['repos/o/r/issues/11/events', 'repos/o/r/issues/12/events'])

    # main: the command lines the workflow runs, with the same stub, down to the lines printed.
    with tempfile.TemporaryDirectory() as scratch:
        output = os.path.join(scratch, 'output')
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = main(['stale_pull_requests.py', 'exempt-labels', '--extra=held, -dash',
                           '--github-output', output], run)
        check('main exempt-labels exits 0', status, 0)
        check('main exempt-labels prints the list', printed.getvalue(),
              'exempt labels: needs-architect,held,-dash\n')
        with open(output) as written:
            check('main exempt-labels writes the output', written.read(),
                  'labels=needs-architect,held,-dash\n')
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = main(['stale_pull_requests.py', 'removals', '--repository=o/r',
                       '--exempt=needs-architect,held'], run)
    check('main removals exits 0', status, 0)
    check('main removals prints a number and a reason per line, split by a tab',
          printed.getvalue(),
          '10\tcarries the exempt label held\n11\tupdated 104400 seconds after stalled went on\n')

    print('stale_pull_requests selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv, run=gh):
    if argv[1:] == ['--selftest']:
        return selftest()
    parser = argparse.ArgumentParser(prog='stale_pull_requests.py', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('exempt-labels')
    listing.add_argument('--extra', required=True)
    listing.add_argument('--github-output')
    reading = commands.add_parser('removals')
    reading.add_argument('--repository', required=True)
    reading.add_argument('--exempt', required=True)
    arguments = parser.parse_args(argv[1:])
    if arguments.command == 'exempt-labels':
        joined = ','.join(exempt_labels(arguments.extra))
        print(f'exempt labels: {joined}')
        if arguments.github_output:
            with open(arguments.github_output, 'a') as out:
                out.write(f'labels={joined}\n')
        return 0
    try:
        found = removals(arguments.repository, arguments.exempt.split(','), run)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
        detail = getattr(error, 'stderr', '') or error
        print(f'stale_pull_requests: cannot read the stalled pull requests: {detail}',
              file=sys.stderr)
        return 1
    for number, reason in found:
        print(f'{number}\t{reason}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
