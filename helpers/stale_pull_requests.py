#!/usr/bin/env python3
"""The rules of stale-pull-requests.yml that this repository owns (name provisional).

    python3 helpers/stale_pull_requests.py exempt-labels --extra TEXT [--github-output PATH]
    python3 helpers/stale_pull_requests.py idle-window [--idle-hours H] [--idle-days D] [--github-output PATH]
    python3 helpers/stale_pull_requests.py stalled --exempt-labels LABELS --pull-requests PATH
        --events-dir DIR --comments-dir DIR --repository OWNER/REPO --message TEXT
        [--items PATH] [--blocked-label LABEL] [--idle-hours H] [--idle-days D] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py blocked --label LABEL --pull-requests PATH
        --events-dir DIR --comments-dir DIR --repository OWNER/REPO --message TEXT
        [--items PATH] [--idle-hours H] [--idle-days D] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py waits --pull-requests PATH --comments-dir DIR
        --repository OWNER/REPO
    python3 helpers/stale_pull_requests.py pool --runs PATH --run-id ID [--minutes M] [--issue N]
        [--body-output PATH] [--now TIMESTAMP]
    python3 helpers/stale_pull_requests.py --selftest

`exempt-labels` prints `exempt labels: <list>`, the labels that exempt a pull request in this run:
`needs-architect`, then each label of TEXT in order, where TEXT separates labels by commas or
newlines, blanks around a label are dropped and so is an empty one. The list is joined by commas.
With `--github-output PATH`, `labels=<list>` is also appended to PATH. It reads no pull request, so
the list is the same whatever the repository holds.

`idle-window` prints `idle window: <days> days (<hours> hours)` and, with `--github-output PATH`,
writes `hours=<hours>` and `days=<days>` there. The default window is three hours. `days` is
`hours / 24`, kept in the output for callers. `idle-days` is a compatibility alias: a value above
zero wins and is converted at 24 hours a day, so a caller passing `idle-days: 7` keeps 168 hours;
the alias at 0 means unset and `idle-hours` is used. A window of zero or less is refused.

`stalled` says which open pull requests the run labels `stalled` and which lose it. It is the only
writer of `stalled` and its comment. PATH is the flattened answer of the workflow's GraphQL query,
the output of `gh api graphql --paginate --slurp`, one page per entry with
`data.repository.pullRequests.nodes`; DIR/<number>.json is the output of
`gh api --paginate --slurp repos/<owner>/<repo>/issues/<number>/events` (or `.../comments`), an
array of pages, each an array of events (or comments); LABELS is the exempt labels joined by commas;
`--items` is a JSON object mapping canonical item references to their state (`open`, `closed`,
`merged` or `unknown`), and an absent file or absent reference counts as `unknown`. It reads no token
and makes no network call.

A pull request has activity at the newest of a push (the head commit's `committedDate`), a comment
(each comment's `updated_at`, or its `created_at` when that is absent), a body or title edit
(`lastEditedAt`), a review (the newest non-null `submittedAt` in the pull request's `reviews` nodes),
an issue event whose actor is not the sweep (its `created_at`, not only `labeled` and `unlabeled`),
and any other update not made by the sweep (`updatedAt` when there is no sweep action, or when it is
later than the newest sweep action by more than MARGIN_SECONDS). A sweep event is a `labeled` or
`unlabeled` event by `github-actions[bot]` for `stalled` or the second label; a sweep comment is a
comment by `github-actions[bot]` whose stripped body equals `--message`. With no sweep action,
`updatedAt` is activity. A pull request is silent when it has no activity, or when `--now` minus its
last activity is at least the window.

A named wait is a `Blocked on:` or `Blocked-by:` line, or a `WAITING` line, on a visible line of the
body outside fenced code blocks and HTML comments, or the last visible `WAITING` line of the newest
comment that carries one; the text is skipped when it begins with `none` or `nothing`. A named wait
is open when it names an item whose state is `open` or `unknown`, including an item absent from the
item map; a `closed` or `merged` item is not open, and a reference to the pull request itself is
ignored.

A pull request carrying `stalled` loses it when it carries an exempt label (compared without case),
when it has a named wait on an open item, or when its last activity is more than MARGIN_SECONDS after
the newest `labeled` event for `stalled`. A pull request carrying no `stalled`, no exempt label and
no open named wait gains it when it is silent.

`blocked` says which open pull requests the run labels with the name `--label` gives (default
`blocked`), and which lose it again. It reads the same PATH, events and comments. A pull request gets
that label when it is silent, has no open named wait, and at least one of these shapes holds:

- `mergeable` is `CONFLICTING`;
- `mergeStateStatus` is `BEHIND`, `autoMergeRequest` is set, and it has no merge queue entry;
- `mergeStateStatus` is `BLOCKED`, `autoMergeRequest` is set, it has no merge queue entry, and the
  head commit has a failed check.

A pull request in the base branch's merge queue loses the label with the queue position named; a
conflict still counts beside a queue entry. GitHub clears `autoMergeRequest` when it enqueues one,
so `mergeQueueEntry` is read beside it. No draft shape remains. The label comes off when it carries
the label and an open named wait appears, when it has no shape, or when it has a shape but is not
silent. The shared window is the resolved idle window; `blocked-minutes` and `--minutes` are gone.

`waits` prints the canonical item references from the wait lines of every open pull request, sorted
and unique, one per line, excluding self-references. It reads the pull-requests pages and the
comments directory and makes no network call.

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
prints `blocked on #<number>: <shapes>; silent <M> minutes` or
`blocked off #<number>: <reason>`. A pull request neither
rule would change and that carries no label gets no line. Each exits 0 when every pull request was
decided, and 1, with one line `stale_pull_requests: <what failed>` on standard error, when a file
cannot be read or parsed, a pull request lacks a field the rules read, a `labeled` event for stalled
lacks `created_at`, or a time does not parse; `pool` exits 1 the same way when a run lacks `id`,
`status` or, queued, `created_at`, or its window is not above zero; it prints the decisions made
before the failure. Bad usage exits 2.

The `waits` subcommand and the new helper names are provisional.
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

from draft_blocked_on import LINE, visible_lines

ALWAYS_EXEMPT = 'needs-architect'  # the hold label; a pull request carrying it waits on a ruling
LABEL = 'stalled'
BLOCKED = 'blocked'
DEFAULT_IDLE_HOURS = 3.0
SWEEP_LOGIN = 'github-actions[bot]'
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
BLOCKED_ON_LINE = LINE
BLOCKED_BY_LINE = re.compile(r'^[>*\s-]*Blocked-by[ \t]*:[ \t]*(.*)$', re.IGNORECASE)
WAITING_LINE = re.compile(r'^[>*\s-]*WAITING[ \t]+(.*)$')
URL_REF = re.compile(
    r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(?:issues|pull)/([0-9]+)')
LINK_REF = re.compile(r'\[[^\]]*\]\((' + URL_REF.pattern + r')[^)]*\)')  # provisional name
REPO_REF = re.compile(
    r'(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#([0-9]+)')
BARE_REF = re.compile(r'(?<![A-Za-z0-9_./-])#([0-9]+)')
NO_WAIT = re.compile(r'^\s*(?:none|nothing)\b', re.IGNORECASE)
STALLED_FIELDS = ('number', 'updatedAt', 'labels', 'body', 'reviews', 'commits')
BLOCKED_FIELDS = ('number', 'updatedAt', 'labels', 'body', 'reviews', 'mergeable',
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


def wait_texts(body, comments):
    """Wait-line texts from the body, then the last WAITING line of the newest comment with one."""
    texts = []
    for shown in visible_lines(body or ''):
        for pattern in (BLOCKED_ON_LINE, BLOCKED_BY_LINE, WAITING_LINE):
            match = pattern.match(shown)
            if match:
                texts.append(match.group(1).strip())
                break
    newest = None
    newest_at = None
    for comment in comments:
        if 'created_at' not in comment:
            raise ValueError('a comment lacks created_at')
        when = moment(comment['created_at'])
        waitings = []
        for shown in visible_lines(comment.get('body') or ''):
            match = WAITING_LINE.match(shown)
            if match:
                waitings.append(match.group(1).strip())
        if waitings and (newest_at is None or when > newest_at):
            newest = waitings[-1]
            newest_at = when
    if newest is not None:
        texts.append(newest)
    return texts


def refs_in(text, repository, number):
    """Canonical item references in text, in order, unique, excluding the pull request itself."""
    if NO_WAIT.match(text):
        return []
    text = LINK_REF.sub(lambda match: match.group(1), text)
    owner, name = repository.split('/', 1)
    self_ref = f'{repository.lower()}#{number}'
    found = []
    for match in URL_REF.finditer(text):
        found.append((match.start(), match.end(),
                      f'{match.group(1).lower()}/{match.group(2).lower()}#{match.group(3)}'))
    for match in REPO_REF.finditer(text):
        found.append((match.start(), match.end(),
                      f'{match.group(1).lower()}/{match.group(2).lower()}#{match.group(3)}'))
    for match in BARE_REF.finditer(text):
        found.append((match.start(), match.end(),
                      f'{owner.lower()}/{name.lower()}#{match.group(1)}'))
    refs = []
    last_end = -1
    for start, end, ref in sorted(found, key=lambda item: (item[0], -item[1])):
        if start < last_end:
            continue
        last_end = end
        if ref == self_ref or ref in refs:
            continue
        refs.append(ref)
    return refs


def named_wait(pull_request, comments, repository, items):
    """The first item reference in a named wait whose state is open or unknown, or None."""
    for text in wait_texts(pull_request.get('body') or '', comments):
        for ref in refs_in(text, repository, pull_request['number']):
            if items.get(ref, 'unknown') in ('open', 'unknown'):
                return ref
    return None


def last_activity(pull_request, events, comments, blocked_label, message):
    """The newest time anybody but the sweep touched the pull request, or None."""
    times = []
    for node in pull_request.get('commits', {}).get('nodes') or []:
        commit = (node or {}).get('commit') or {}
        when = commit.get('committedDate')
        if when:
            times.append(moment(when))
    if pull_request.get('lastEditedAt'):
        times.append(moment(pull_request['lastEditedAt']))
    for review in (pull_request.get('reviews') or {}).get('nodes') or []:
        when = (review or {}).get('submittedAt')
        if when:
            times.append(moment(when))
    sweep_names = {name.lower() for name in (LABEL, blocked_label) if name}
    newest_sweep = None
    for event in events:
        actor = (event.get('actor') or {}).get('login')
        kind = event.get('event')
        label_name = (event.get('label') or {}).get('name')
        if (actor == SWEEP_LOGIN and kind in ('labeled', 'unlabeled')
                and (label_name or '').lower() in sweep_names):
            when = moment(event['created_at'])
            if newest_sweep is None or when > newest_sweep:
                newest_sweep = when
            continue
        when = moment(event['created_at'])
        times.append(when)
    for comment in comments:
        login = (comment.get('user') or {}).get('login')
        body = (comment.get('body') or '').strip()
        if login == SWEEP_LOGIN and body == message.strip():
            continue
        when = comment.get('updated_at') or comment.get('created_at')
        if not when:
            raise KeyError('created_at')
        times.append(moment(when))
    updated = moment(pull_request['updatedAt'])
    if newest_sweep is None or (updated - newest_sweep).total_seconds() > MARGIN_SECONDS:
        times.append(updated)
    return max(times) if times else None


def stalled_decision(pull_request, exempt, window_seconds, now, events, comments, blocked_label,
                     message, wait):
    """The line for one pull request, or None when the run would leave it alone."""
    number = pull_request['number']
    names = {name.lower() for name in exempt}
    carried = labels_of(pull_request)
    carried_lower = {name.lower() for name in carried}
    if LABEL in carried_lower:
        for name in carried:
            if name.lower() in names:
                return f'remove #{number}: carries the exempt label {name}'
        if wait is not None:
            return f'remove #{number}: waits on {wait}'
        labeled_at = newest_labeled(events)
        if labeled_at is None:
            return f'keep #{number}: no labeled event for {LABEL}'
        activity = last_activity(pull_request, events, comments, blocked_label, message)
        if activity is not None:
            seconds = (activity - moment(labeled_at)).total_seconds()
            if seconds > MARGIN_SECONDS:
                return f'remove #{number}: updated {int(seconds)} seconds after {LABEL} went on'
            if seconds >= 1:
                return f'keep #{number}: updated {int(seconds)} seconds after {LABEL} went on'
        return f'keep #{number}: no activity since {LABEL} went on'
    if carried_lower & names:
        return None
    if wait is not None:
        return None
    activity = last_activity(pull_request, events, comments, blocked_label, message)
    if activity is not None and (now - activity).total_seconds() < window_seconds:
        return None
    minutes = (int((now - activity).total_seconds() // 60) if activity is not None
               else int(window_seconds // 60))
    return f'add #{number}: idle {minutes} minutes'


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


def blocked_shapes(pull_request):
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
        shapes.append(f'armed and {BEHIND} since {armed_at}')
    if state == BLOCKED_STATE and armed_at:
        failed = newest_failure(pull_request)
        if failed is not None:
            shapes.append(f'armed with a failing required check since {failed}')
    return shapes


def blocked_decision(pull_request, label, window_seconds, now, events, comments, message, wait):
    """The line for one pull request, or None when the run would leave it alone."""
    number = pull_request['number']
    carried = label.lower() in {name.lower() for name in labels_of(pull_request)}
    if wait is not None:
        if carried:
            return f'blocked off #{number}: waits on {wait}'
        return None
    shapes = blocked_shapes(pull_request)
    if not shapes:
        if not carried:
            return None
        position = queue_position(pull_request)
        reason = 'none of the blocked shapes holds'
        if position is not None:
            reason = f'queued at position {position}, and the queue is working it'
        return f'blocked off #{number}: {reason}'
    activity = last_activity(pull_request, events, comments, label, message)
    if activity is not None and (now - activity).total_seconds() < window_seconds:
        if carried:
            minutes = int((now - activity).total_seconds() // 60)
            return f'blocked off #{number}: active {minutes} minutes ago'
        return None
    minutes = (int((now - activity).total_seconds() // 60) if activity is not None
               else int(window_seconds // 60))
    return f'blocked on #{number}: ' + '; '.join(shapes) + f'; silent {minutes} minutes'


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


def comments_of(number, comments_dir):
    """The comments in DIR/<number>.json, every page flattened into one list."""
    path = os.path.join(comments_dir, f'{number}.json')
    with open(path, encoding='utf-8') as source:
        pages = json.load(source)
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise ValueError(f'{path} is not an array of pages')
    comments = [comment for page in pages for comment in page]
    if any(not isinstance(comment, dict) for comment in comments):
        raise ValueError(f'{path} holds a comment that is not an object')
    return comments


def items_of(path):
    """The item states from PATH, or {} when PATH is absent."""
    if not path:
        return {}
    with open(path, encoding='utf-8') as source:
        items = json.load(source)
    if not isinstance(items, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in items.items()):
        raise ValueError(f'{path} is not an object of references and states')
    return items


def stalled(exempt_labels_text, pull_requests_path, events_dir, comments_dir, repository,
            items_path, message, blocked_label, idle_hours, idle_days, now, out):
    """Write a stalled decision line per pull request to out; return the exit code."""
    exempt = [part.strip().lower() for part in exempt_labels_text.split(',') if part.strip()]
    try:
        window = resolved_hours(idle_hours, idle_days) * HOUR_SECONDS
        items = items_of(items_path)
        for pull_request in open_pull_requests(pull_requests_path):
            checked(pull_request, STALLED_FIELDS)
            number = pull_request['number']
            events = events_of(number, events_dir)
            comments = comments_of(number, comments_dir)
            wait = named_wait(pull_request, comments, repository, items)
            line = stalled_decision(pull_request, exempt, window, now, events, comments,
                                    blocked_label, message, wait)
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


def blocked(label, pull_requests_path, events_dir, comments_dir, repository, items_path, message,
            idle_hours, idle_days, now, out):
    """Write a blocked decision line per pull request to out; return the exit code."""
    try:
        window = resolved_hours(idle_hours, idle_days) * HOUR_SECONDS
        items = items_of(items_path)
        for pull_request in open_pull_requests(pull_requests_path):
            checked(pull_request, BLOCKED_FIELDS)
            number = pull_request['number']
            events = events_of(number, events_dir)
            comments = comments_of(number, comments_dir)
            wait = named_wait(pull_request, comments, repository, items)
            line = blocked_decision(pull_request, label, window, now, events, comments, message,
                                    wait)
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


def waits(pull_requests_path, comments_dir, repository, out):
    """Print the canonical references from every open pull request's wait lines; return exit code."""
    try:
        refs = set()
        for pull_request in open_pull_requests(pull_requests_path):
            checked(pull_request, ('number', 'body'))
            number = pull_request['number']
            comments = comments_of(number, comments_dir)
            for text in wait_texts(pull_request.get('body') or '', comments):
                refs.update(refs_in(text, repository, number))
        for ref in sorted(refs):
            print(ref, file=out)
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

    # the idle window: three hours by default, the days alias converted, zero and less refused.
    check('an explicit hour resolves to one hour', resolved_hours(1, 0), 1.0)
    check('a fraction of an hour passes through', resolved_hours(0.5, 0), 0.5)
    check('seven days is 168 hours', resolved_hours(1, 7), 168.0)
    for bad in ((0, 0), (-1, 0), (1, -1), (0, 0.0)):
        try:
            resolved_hours(*bad)
        except ValueError:
            pass
        else:
            check(f'the window {bad} is refused', 'accepted', 'refused')

    # Long dash runs do not backtrack in the wait-line patterns.
    dashes = '-' * 60000
    check('a 60000-dash wait line is not a wait', wait_texts(dashes, []), [])
    check('a 60000-dash wait body has no references', refs_in(dashes, 'example/repo', 1), [])
    for label, url in (
            ('a Markdown link yields only its URL reference',
             'https://github.com/partsfoundry/crate-workflows/issues/684'),
            ('a Markdown link with an anchor yields only its URL reference',
             'https://github.com/partsfoundry/crate-workflows/issues/684#issuecomment-1'),
            ('a Markdown link with a trailing slash yields only its URL reference',
             'https://github.com/partsfoundry/crate-workflows/issues/684/'),
            ('a Markdown link with a title yields only its URL reference',
             'https://github.com/partsfoundry/crate-workflows/issues/684 "issue"')):
        link_body = f'Blocked-by: [#684]({url})'
        check(label,
              [ref for text in wait_texts(link_body, [])
               for ref in refs_in(text, 'nifeos/agent_workflow', 1)],
              ['partsfoundry/crate-workflows#684'])

    # the fixtures: a fixed --now, so an hour is a number here rather than the clock.
    fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures',
                            'stale-pull-requests')
    now = now_of('2026-12-01T02:00:00Z')
    for name, run, expected_file in (
            ('stalled', lambda out: stalled(
                ' needs-architect, needs-bench ,',
                os.path.join(fixtures, 'pull-requests.json'),
                os.path.join(fixtures, 'events'),
                os.path.join(fixtures, 'comments'),
                'example/repo', os.path.join(fixtures, 'items.json'), 'sweep message', 'blocked',
                1, 0, now, out), 'expected.txt'),
            ('blocked', lambda out: blocked(
                BLOCKED,
                os.path.join(fixtures, 'pull-requests.json'),
                os.path.join(fixtures, 'events'),
                os.path.join(fixtures, 'comments'),
                'example/repo', os.path.join(fixtures, 'items.json'), 'sweep message',
                1, 0, now, out), 'expected-blocked.txt')):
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
        'labels': {'nodes': [{'name': 'stalled'}]}, 'body': '',
        'reviews': {'nodes': []},
        'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN', 'autoMergeRequest': None,
        'mergeQueueEntry': None, 'commits': {'nodes': []}}, **extra)

    def run_stalled(path, events_dir, comments_dir, out):
        return stalled('needs-architect', path, events_dir, comments_dir, 'example/repo', None,
                       'sweep message', 'stuck', 1, 0, now, out)

    def run_blocked(path, events_dir, comments_dir, out):
        return blocked(BLOCKED, path, events_dir, comments_dir, 'example/repo', None,
                       'sweep message', 1, 0, now, out)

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
            comments_dir = os.path.join(scratch, 'comments')
            os.mkdir(events_dir)
            os.mkdir(comments_dir)
            with open(os.path.join(scratch, 'pull-requests.json'), 'w', encoding='utf-8') as out:
                json.dump(pull_requests, out)
            if events is not None:
                with open(os.path.join(events_dir, '1.json'), 'w', encoding='utf-8') as out:
                    json.dump(events, out)
            with open(os.path.join(comments_dir, '1.json'), 'w', encoding='utf-8') as out:
                json.dump([[]], out)
            noise = io.StringIO()
            with contextlib.redirect_stderr(noise):
                status = rule(os.path.join(scratch, 'pull-requests.json'), events_dir,
                              comments_dir, io.StringIO())
        if status != 1:
            print(f'stale_pull_requests selftest FAILED at {case}: expected 1, got {status}')
            return 1
        lines = noise.getvalue().splitlines()
        if len(lines) != 1 or 'Traceback' in noise.getvalue():
            print(f'stale_pull_requests selftest FAILED at {case}: expected one line on stderr and '
                  f'no traceback, got {noise.getvalue()!r}')
            return 1

    # Acceptance cases: three hours by default, activity by anyone but the sweep, and named waits.
    accept_now = now_of('2026-12-01T12:00:00Z')

    def accept_node(number, **extra):
        base = {
            'number': number,
            'body': '',
            'labels': {'nodes': []},
            'updatedAt': '2026-12-01T07:00:00Z',
            'lastEditedAt': None,
            'reviews': {'nodes': []},
            'mergeable': 'MERGEABLE',
            'mergeStateStatus': 'CLEAN',
            'autoMergeRequest': None,
            'mergeQueueEntry': None,
            'commits': {'nodes': [{'commit': {
                'committedDate': '2026-12-01T07:00:00Z',
                'statusCheckRollup': {'contexts': {'nodes': []}}}}]},
        }
        base.update(extra)
        return base

    def accept_commit(committed, contexts=None):
        return {'nodes': [{'commit': {
            'committedDate': committed,
            'statusCheckRollup': {'contexts': {'nodes': contexts or []}}}}]}

    def accept_files(scratch, nodes, events=None, comments=None, items=None):
        events = events or {}
        comments = comments or {}
        path = os.path.join(scratch, 'pull-requests.json')
        with open(path, 'w', encoding='utf-8') as out:
            json.dump(pages(nodes), out)
        events_dir = os.path.join(scratch, 'events')
        comments_dir = os.path.join(scratch, 'comments')
        os.mkdir(events_dir)
        os.mkdir(comments_dir)
        for pull_request in nodes:
            number = pull_request['number']
            with open(os.path.join(events_dir, f'{number}.json'), 'w', encoding='utf-8') as out:
                json.dump([events.get(number, [])], out)
            with open(os.path.join(comments_dir, f'{number}.json'), 'w', encoding='utf-8') as out:
                json.dump([comments.get(number, [])], out)
        items_path = os.path.join(scratch, 'items.json')
        with open(items_path, 'w', encoding='utf-8') as out:
            json.dump(items or {}, out)
        return path, events_dir, comments_dir, items_path

    def accept_case(name, nodes, want_stalled, want_blocked, events=None, comments=None,
                    items=None, exempt='', blocked_label='stuck'):
        with tempfile.TemporaryDirectory() as scratch:
            path, events_dir, comments_dir, items_path = accept_files(
                scratch, nodes, events, comments, items)
            stalled_out = io.StringIO()
            blocked_out = io.StringIO()
            stalled_status = stalled(exempt, path, events_dir, comments_dir, 'example/repo',
                                     items_path, 'sweep message', blocked_label, 3, 0,
                                     accept_now, stalled_out)
            blocked_status = blocked('stuck', path, events_dir, comments_dir, 'example/repo',
                                     items_path, 'sweep message', 3, 0, accept_now, blocked_out)
            check(f'{name}: stalled exit 0', stalled_status, 0)
            check(f'{name}: blocked exit 0', blocked_status, 0)
            check(f'{name}: stalled lines', stalled_out.getvalue().splitlines(), want_stalled)
            check(f'{name}: blocked lines', blocked_out.getvalue().splitlines(), want_blocked)

    def accept_waits(name, nodes, want, comments=None, items=None):
        with tempfile.TemporaryDirectory() as scratch:
            path, _, comments_dir, _ = accept_files(scratch, nodes, comments=comments, items=items)
            printed = io.StringIO()
            status = waits(path, comments_dir, 'example/repo', printed)
            check(f'{name}: waits exit 0', status, 0)
            check(f'{name}: waits lines', printed.getvalue().splitlines(), want)

    # 1. A draft with a comment ten minutes old gets no label.
    accept_case(
        'case 1: a draft with a comment ten minutes old gets no label',
        [accept_node(201, updatedAt='2026-12-01T11:50:00Z',
                     commits=accept_commit('2026-12-01T10:00:00Z'))],
        [], [],
        comments={201: [{'user': {'login': 'calef'},
                         'created_at': '2026-12-01T11:50:00Z', 'body': 'still working'}]})

    # 2. A draft silent for three hours with no named wait gets one.
    accept_case(
        'case 2: a draft silent for three hours gets stalled',
        [accept_node(202, updatedAt='2026-12-01T09:00:00Z',
                     commits=accept_commit('2026-12-01T09:00:00Z'))],
        ['add #202: idle 180 minutes'], [])

    # 3. A named wait on an open item suppresses, and a merged item does not.
    case3 = lambda body='', **extra: accept_node(  # noqa: E731
        203, updatedAt='2026-12-01T07:00:00Z', body=body,
        commits=accept_commit('2026-12-01T07:00:00Z'), **extra)
    accept_case('case 3: Blocked-by open suppresses',
                [case3('Blocked-by: #900')], [], [],
                items={'example/repo#900': 'open'})
    accept_waits('case 3: waits prints the open reference',
                 [case3('Blocked-by: #900')], ['example/repo#900'],
                 items={'example/repo#900': 'open'})
    accept_case('case 3: Blocked-by unknown suppresses',
                [case3('Blocked-by: #900')], [], [],
                items={'example/repo#900': 'unknown'})
    accept_case('case 3: Blocked-by absent from items suppresses',
                [case3('Blocked-by: #900')], [], [])
    accept_case('case 3: Blocked-by merged does not suppress',
                [case3('Blocked-by: #900')],
                ['add #203: idle 300 minutes'], [],
                items={'example/repo#900': 'merged'})
    accept_case('case 3: Blocked on open suppresses',
                [case3('Blocked on: #900')], [], [],
                items={'example/repo#900': 'open'})
    accept_case('case 3: Blocked on merged does not suppress',
                [case3('Blocked on: #900')],
                ['add #203: idle 300 minutes'], [],
                items={'example/repo#900': 'merged'})
    accept_case('case 3: comment WAITING open suppresses',
                [case3()], [], [],
                comments={203: [{'user': {'login': 'calef'},
                                 'created_at': '2026-12-01T07:00:00Z',
                                 'body': 'WAITING on example/repo#900'}]},
                items={'example/repo#900': 'open'})
    accept_case('case 3: comment WAITING merged does not suppress',
                [case3()],
                ['add #203: idle 300 minutes'], [],
                comments={203: [{'user': {'login': 'calef'},
                                 'created_at': '2026-12-01T07:00:00Z',
                                 'body': 'WAITING on example/repo#900'}]},
                items={'example/repo#900': 'merged'})
    accept_case('case 3: a self reference does not suppress',
                [case3()],
                ['add #203: idle 300 minutes'], [],
                comments={203: [{'user': {'login': 'calef'},
                                 'created_at': '2026-12-01T07:00:00Z',
                                 'body': 'WAITING plan-review on example/repo#203'}]})
    accept_case('case 3: a wait in an HTML comment does not suppress',
                [case3('<!-- Blocked-by: #900 -->')],
                ['add #203: idle 300 minutes'], [],
                items={'example/repo#900': 'open'})
    accept_case('case 3: a wait in a fence does not suppress',
                [case3('```\nBlocked-by: #900\n```')],
                ['add #203: idle 300 minutes'], [],
                items={'example/repo#900': 'open'})

    # 4. A conflict pushed to within the window gets none.
    accept_case(
        'case 4: a conflict pushed to within the window gets none',
        [accept_node(204, mergeable='CONFLICTING', mergeStateStatus='DIRTY',
                     updatedAt='2026-12-01T11:50:00Z',
                     commits=accept_commit('2026-12-01T11:50:00Z'))],
        [], [])

    # 5. Activity by the sweep itself does not count.
    sweep_events = [
        {'event': 'labeled', 'actor': {'login': 'github-actions[bot]'},
         'created_at': '2026-12-01T11:50:00Z', 'label': {'name': 'stalled'}},
        {'event': 'labeled', 'actor': {'login': 'github-actions[bot]'},
         'created_at': '2026-12-01T11:50:01Z', 'label': {'name': 'stuck'}},
    ]
    sweep_comment = [{'user': {'login': 'github-actions[bot]'},
                      'created_at': '2026-12-01T11:50:00Z', 'body': 'sweep message'}]
    accept_case(
        'case 5: sweep activity does not count for a new label',
        [accept_node(205, mergeable='CONFLICTING', mergeStateStatus='DIRTY',
                     updatedAt='2026-12-01T11:50:00Z',
                     commits=accept_commit('2026-12-01T07:00:00Z'))],
        ['add #205: idle 300 minutes'],
        ['blocked on #205: mergeable CONFLICTING; silent 300 minutes'],
        events={205: sweep_events}, comments={205: sweep_comment})
    accept_case(
        'case 5: sweep activity keeps an existing label without activity',
        [accept_node(206, mergeable='CONFLICTING', mergeStateStatus='DIRTY',
                     labels={'nodes': [{'name': 'stalled'}, {'name': 'stuck'}]},
                     updatedAt='2026-12-01T11:50:00Z',
                     commits=accept_commit('2026-12-01T07:00:00Z'))],
        ['keep #206: no activity since stalled went on'],
        ['blocked on #206: mergeable CONFLICTING; silent 300 minutes'],
        events={206: sweep_events}, comments={206: sweep_comment})

    # 6. Activity by a person resets the window.
    neutral = [{'event': 'labeled', 'actor': {'login': 'github-actions[bot]'},
                'created_at': '2026-12-01T11:50:00Z', 'label': {'name': 'stuck'}}]

    def case6_node(number, **extra):
        fields = {'updatedAt': '2026-12-01T11:50:00Z',
                  'commits': accept_commit('2026-12-01T07:00:00Z')}
        fields.update(extra)
        return accept_node(number, **fields)

    case6_nodes = [
        case6_node(601),
        case6_node(602, lastEditedAt='2026-12-01T11:50:00Z'),
        case6_node(603, commits=accept_commit('2026-12-01T11:50:00Z')),
        case6_node(604),
        case6_node(605, reviews={'nodes': [{'submittedAt': '2026-12-01T11:50:00Z'}]}),
    ]
    case6_events = {number: list(neutral) for number in (601, 602, 603, 604, 605)}
    case6_events[604].append({'event': 'labeled', 'actor': {'login': 'calef'},
                              'created_at': '2026-12-01T11:50:00Z',
                              'label': {'name': 'security'}})
    accept_case(
        'case 6: activity by a person resets the window',
        case6_nodes, [], [], events=case6_events,
        comments={601: [{'user': {'login': 'calef'},
                         'created_at': '2026-12-01T11:50:00Z', 'body': 'working on it'}]})

    # 7. A review ten minutes old followed by a sweep unlabeled event gets no label.
    accept_case(
        'case 7: a review ten minutes old survives a sweep unlabeled event',
        [accept_node(207, updatedAt='2026-12-01T11:55:00Z',
                     reviews={'nodes': [{'submittedAt': '2026-12-01T11:50:00Z'}]},
                     commits=accept_commit('2026-12-01T07:00:00Z'))],
        [], [],
        events={207: [{'event': 'unlabeled', 'actor': {'login': 'github-actions[bot]'},
                       'created_at': '2026-12-01T11:55:00Z',
                       'label': {'name': 'stalled'}}]})

    # 9. waits reads every form once. Case 8 is in the main checks below.
    case9_body = (
        'Blocked on: #5, owner/other#6 and https://github.com/owner/third/pull/7\n'
        'Blocked-by: example/repo#8\n'
        'Blocked on: #1\n'
        '<!-- Blocked-by: #78 -->\n'
        '```\nBlocked on: #77\n```\n')
    accept_waits(
        'case 9: waits reads every form once',
        [accept_node(1, body=case9_body)],
        ['example/repo#5', 'example/repo#8', 'example/repo#9',
         'owner/other#6', 'owner/third#7'],
        comments={1: [
            {'user': {'login': 'calef'}, 'created_at': '2026-12-01T09:00:00Z',
             'body': 'WAITING on #99'},
            {'user': {'login': 'calef'}, 'created_at': '2026-12-01T10:00:00Z',
             'body': 'WAITING on #9'},
        ]})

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

        # 8. The default window is three hours.
        default_output = os.path.join(scratch, 'default-output')
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = main(['stale_pull_requests.py', 'idle-window',
                           '--github-output', default_output])
        check('main idle-window defaults to three hours', status, 0)
        check('main idle-window prints three hours', printed.getvalue(),
              'idle window: 0.125 days (3.0 hours)\n')
        with open(default_output) as written:
            check('main idle-window writes three hours', written.read(),
                  'hours=3.0\ndays=0.125\n')
        check('three hours is the default window', resolved_hours(3, 0), 3.0)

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
    window.add_argument('--idle-hours', type=float, default=DEFAULT_IDLE_HOURS)
    window.add_argument('--idle-days', type=float, default=0.0)
    window.add_argument('--github-output')
    stalling = commands.add_parser('stalled')
    stalling.add_argument('--exempt-labels', required=True)
    stalling.add_argument('--pull-requests', required=True)
    stalling.add_argument('--events-dir', required=True)
    stalling.add_argument('--comments-dir', required=True)
    stalling.add_argument('--repository', required=True)
    stalling.add_argument('--message', required=True)
    stalling.add_argument('--items')
    stalling.add_argument('--blocked-label', default='stuck')
    stalling.add_argument('--idle-hours', type=float, default=DEFAULT_IDLE_HOURS)
    stalling.add_argument('--idle-days', type=float, default=0.0)
    stalling.add_argument('--now')
    blocking = commands.add_parser('blocked')
    blocking.add_argument('--label', default=BLOCKED)
    blocking.add_argument('--pull-requests', required=True)
    blocking.add_argument('--events-dir', required=True)
    blocking.add_argument('--comments-dir', required=True)
    blocking.add_argument('--repository', required=True)
    blocking.add_argument('--message', required=True)
    blocking.add_argument('--items')
    blocking.add_argument('--idle-hours', type=float, default=DEFAULT_IDLE_HOURS)
    blocking.add_argument('--idle-days', type=float, default=0.0)
    blocking.add_argument('--now')
    waiting = commands.add_parser('waits')
    waiting.add_argument('--pull-requests', required=True)
    waiting.add_argument('--comments-dir', required=True)
    waiting.add_argument('--repository', required=True)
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
                       arguments.comments_dir, arguments.repository, arguments.items,
                       arguments.message, arguments.blocked_label, arguments.idle_hours,
                       arguments.idle_days, now_of(arguments.now), sys.stdout)
    if arguments.command == 'blocked':
        return blocked(arguments.label, arguments.pull_requests, arguments.events_dir,
                       arguments.comments_dir, arguments.repository, arguments.items,
                       arguments.message, arguments.idle_hours, arguments.idle_days,
                       now_of(arguments.now), sys.stdout)
    if arguments.command == 'waits':
        return waits(arguments.pull_requests, arguments.comments_dir, arguments.repository,
                     sys.stdout)
    if arguments.command == 'pool':
        return pool(arguments.runs, arguments.run_id, arguments.minutes, arguments.issue,
                    arguments.body_output, now_of(arguments.now), sys.stdout)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
