#!/usr/bin/env python3
"""The rules of stale-pull-requests.yml that this repository owns (name provisional).

    python3 helpers/stale_pull_requests.py exempt-labels --extra TEXT [--github-output PATH]
    python3 helpers/stale_pull_requests.py decide --exempt-labels LABELS --pull-requests PATH --events-dir DIR
    python3 helpers/stale_pull_requests.py --selftest

`exempt-labels` prints `exempt labels: <list>`, the labels that exempt a pull request in this run:
`needs-architect`, then each label of TEXT in order, where TEXT separates labels by commas or
newlines, blanks around a label are dropped and so is an empty one. The list is joined by commas.
With `--github-output PATH`, `labels=<list>` is also appended to PATH. It reads no pull request, so
the list is the same whatever the repository holds.

`decide` says which open pull requests labeled `stalled` lose the label, for the last step of
`.github/workflows/stale-pull-requests.yml`, which works around actions/stale#1378: the action
leaves the label on a pull request whose only update made no issue event, such as a push. PATH is
the output of `gh pr list --label stalled --json number,labels,updatedAt`; DIR/<number>.json is the
output of `gh api --paginate --slurp repos/<owner>/<repo>/issues/<number>/events`, an array of
pages, each an array of events; LABELS is the exempt labels joined by commas. It reads no token and
makes no network call.

A pull request loses `stalled` when:

- it carries a label of LABELS, compared without case (`actions/stale` skips an exempt pull request
  before it handles labels, so it never removes one); or
- it was updated more than MARGIN_SECONDS after the newest `labeled` event that put `stalled` on
  it. That is the update `actions/stale` misses (actions/stale#1378): a push makes no issue event.
  The margin keeps the label on a pull request whose last update was the stale comment itself,
  which `actions/stale` posts just before it adds the label.

A pull request with no such event keeps its label. `decide` prints one line per pull request on
standard output and nothing else, `remove #<number>: <reason>` or `keep #<number>: <reason>`. It
exits 0 when every pull request was decided, and 1, with one line `stale_pull_requests: <what
failed>` on standard error, when a file cannot be read or parsed, a pull request lacks a field the
rules read, a `labeled` event for stalled lacks `created_at`, or a time does not parse; it prints
the decisions made before the failure. Bad usage exits 2.
"""

import argparse
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile

ALWAYS_EXEMPT = 'needs-architect'  # the hold label; a pull request carrying it waits on a ruling
LABEL = 'stalled'
MARGIN_SECONDS = 60


def exempt_labels(extra):
    """[labels]: needs-architect, then the caller's, split on commas and newlines."""
    names = [part.strip() for part in extra.replace('\n', ',').split(',')]
    return [ALWAYS_EXEMPT] + [name for name in names if name]


def moment(text):
    """A GitHub timestamp (`2026-12-14T03:13:00Z`) as an aware datetime."""
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))


def removal(pull_request, exempt, labeled_at):
    """The reason to remove `stalled` from one pull request, or None to keep it.

    pull_request is one entry of `gh pr list --json number,labels,updatedAt`; exempt is the
    lowercased list `decide` builds from LABELS; labeled_at(number) returns the newest time `stalled`
    went on, or None. It is called only for a pull request no exempt label covers, so the events
    file is not read for an exempt one.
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


def checked(pull_request):
    """Raise ValueError unless the pull request carries every field the rules read."""
    if not isinstance(pull_request, dict):
        raise ValueError('a pull request is not an object')
    for field in ('number', 'updatedAt', 'labels'):
        if field not in pull_request:
            raise ValueError(f'a pull request lacks {field}')
    for label in pull_request['labels']:
        if 'name' not in label:
            raise ValueError(f'pull request #{pull_request["number"]} has a label without a name')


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


def decide(exempt_labels_text, pull_requests_path, events_dir, out):
    """Write a decision line per pull request to out; return the exit code."""
    exempt = [part.strip().lower() for part in exempt_labels_text.split(',') if part.strip()]
    try:
        with open(pull_requests_path, encoding='utf-8') as source:
            pull_requests = json.load(source)
        if not isinstance(pull_requests, list):
            raise ValueError(f'{pull_requests_path} is not a list of pull requests')
        for pull_request in pull_requests:
            checked(pull_request)
            number = pull_request['number']
            labeled = {}

            def labeled_at(number=number):
                labeled['at'] = newest_labeled(events_of(number, events_dir))
                return labeled['at']

            reason = removal(pull_request, exempt, labeled_at)
            if reason is not None:
                print(f'remove #{number}: {reason}', file=out)
            elif labeled['at'] is not None:
                seconds = int((moment(pull_request['updatedAt'])
                               - moment(labeled['at'])).total_seconds())
                print(f'keep #{number}: updated {seconds} seconds after {LABEL} went on', file=out)
            else:
                print(f'keep #{number}: no labeled event for {LABEL}', file=out)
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

    # decide: the fixtures, then the four failures that must not traceback.
    fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures',
                            'stale-pull-requests')
    so_far = io.StringIO()
    status = decide(' needs-architect, needs-bench ,',
                    os.path.join(fixtures, 'pull-requests.json'),
                    os.path.join(fixtures, 'events'), so_far)
    with open(os.path.join(fixtures, 'expected.txt'), encoding='utf-8') as source:
        expected = source.read().splitlines()
    difference = first_difference(expected, so_far.getvalue().splitlines())
    if difference is not None:
        print(f'stale_pull_requests selftest FAILED at fixtures: expected {difference[0]!r}, '
              f'got {difference[1]!r}')
        return 1
    if status != 0:
        print(f'stale_pull_requests selftest FAILED at fixtures: expected return 0, got {status}')
        return 1

    failures = [
        ('(a)',
         [{"number": 1, "labels": [{"name": "stalled"}], "updatedAt": "2026-12-01T00:00:10Z"}],
         None),
        ('(b)',
         [{"number": 1, "labels": [{"name": "needs-architect"}]}],
         [[{"event": "labeled", "created_at": "2026-12-01T00:00:00Z",
            "label": {"name": "stalled"}}]]),
        ('(c)',
         [{"number": 1, "labels": [{"name": "stalled"}], "updatedAt": "2026-12-01T00:00:10Z"}],
         [{"event": "labeled", "created_at": "2026-12-01T00:00:00Z",
           "label": {"name": "stalled"}}]),
        ('(d)',
         [{"number": 1, "labels": [{"name": "stalled"}], "updatedAt": "2026-12-01T00:00:10Z"}],
         [[{"event": "labeled", "label": {"name": "stalled"}}]]),
    ]
    for case, pull_requests, events in failures:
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
                status = decide('needs-architect', os.path.join(scratch, 'pull-requests.json'),
                                events_dir, io.StringIO())
        if status != 1:
            print(f'stale_pull_requests selftest FAILED at {case}: expected 1, got {status}')
            return 1
        lines = noise.getvalue().splitlines()
        if len(lines) != 1 or 'Traceback' in noise.getvalue():
            print(f'stale_pull_requests selftest FAILED at {case}: expected one line on stderr and '
                  f'no traceback, got {noise.getvalue()!r}')
            return 1

    # main: the exempt-labels command line the workflow runs, down to the lines printed.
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
    deciding = commands.add_parser('decide')
    deciding.add_argument('--exempt-labels', required=True)
    deciding.add_argument('--pull-requests', required=True)
    deciding.add_argument('--events-dir', required=True)
    arguments = parser.parse_args(argv[1:])
    if arguments.command == 'exempt-labels':
        joined = ','.join(exempt_labels(arguments.extra))
        print(f'exempt labels: {joined}')
        if arguments.github_output:
            with open(arguments.github_output, 'a') as out:
                out.write(f'labels={joined}\n')
        return 0
    return decide(arguments.exempt_labels, arguments.pull_requests, arguments.events_dir,
                  sys.stdout)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
