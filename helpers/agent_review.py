#!/usr/bin/env python3
"""Report the `agent review` commit status from the reviewer App's approval (name provisional).

    python3 helpers/agent_review.py report --repository OWNER/NAME --event EVENT \\
        [--pull-request N] [--event-pull-request N] [--event-head SHA] \\
        [--head-from-fork true|false] [--merge-group-head-sha SHA] \\
        [--merge-group-base-ref REF] [--merge-group-head-ref REF] \\
        [--target-url URL] [--dry-run true|false]
    python3 helpers/agent_review.py --selftest

Name: provisional, like every name here: this helper, its `report` subcommand and options, its
functions and constants, `.github/workflows/agent-review.yml`, its `report` job and its
`pull-request` and `dry-run` inputs, `scaffold/caller-workflows/agent-review.yml`, its
`agent-review` job, `docs/agent-review.md`, the selftest job `agent-review-dry-run`, and the
constants `REVIEWER_TYPE`, `REVIEWER_LOGIN`, `CONTEXT`, `PR_QUERY`, `REVIEWS_QUERY`, `QUEUE_QUERY`
and `QUEUE_AFTER_QUERY`.

The job checks out only `helpers/` from the template repository at the workflow commit, and runs
none of the pull request's code. It reads only review state, commit and submission time, and the
pull request's two base change timeline events; it never reads a review's body or comment text.

It sends one commit status with context `agent review`, through GitHub's commit status Application
Programming Interface (API), because an old failed check run stays beside a new success and keeps
the pull request blocked. The state is `success` or `pending`, never `failure`. `success` requires
all of these:

- the pull request is open and its base branch is the repository's default branch;
- the newest submitted review by the reviewer App is `APPROVED`, its commit is the pull request's
  head commit, and its submission time is strictly newer than the last base change of the pull
  request;
- the pull request's state, head, base, newest reviewer review and last base change are the same in
  two readings made one after the other, so a change during the reading reports `pending`.

The reviewer App is the Bot whose GraphQL login is `nifeos-reviewer` and whose REST login is
`nifeos-reviewer[bot]`; a `User` of the same login is not it. A review is selected only from
`author { __typename login }`, `state`, `submittedAt` and `commit { oid }`; no query selects a
review body or comment text.

The last base change is the newest `BASE_REF_CHANGED_EVENT` or
`AUTOMATIC_BASE_CHANGE_SUCCEEDED_EVENT` of the pull request's timeline, read with
`timelineItems(last:1, itemTypes:[BASE_REF_CHANGED_EVENT,AUTOMATIC_BASE_CHANGE_SUCCEEDED_EVENT])`.
`totalCount` is never read, because it counts events of every type. A change by a person and a
change by GitHub both count.

On a merge group event the status goes on the queue's commit, `merge_group.head_sha`. The job reads
the merge queue of the event's base branch through
`repository.mergeQueue(branch:).entries(first:100, after:...)`, finds the entry whose
`headCommit.oid` is `merge_group.head_sha`, checks that the entry belongs to the pull request named
in `merge_group.head_ref` and that the queue's base branch is the default branch, takes every entry
at or ahead of that entry in the position order (the pull requests of the group), and reads every
one of them again. `success` requires every pull request of the group to qualify; otherwise the
state is `pending`. A queue moves while a group is read: when the two readings differ, or a reason
read from the queue does not match the event, or a pull request of the group is no longer open, or a
reading in a pair raises `ReadError` (or a timeout), the job waits 10 seconds and takes a new pair
of readings, up to five pairs in all, decides on the last pair, and still posts one status. A
failed read posts `pending` only when the last pair fails. A malformed ref, a malformed base ref
and a base that is not the default branch are not retried.

An event of a pull request from a fork cannot post a status with its read-only token: the job
prints that and posts nothing. A maintainer starts the caller workflow by hand
(`workflow_dispatch`) with the pull request's number, and the job posts on the pull request's head
commit. A `success` on a fork's head stays until the next manual run; a maintainer starts one after
any later review or base change.

Exit codes: 0 when the decision is printed and (unless dry run) one status posted, 1 when a read or
post failed, 2 for a usage error.

# BUGS

- A `success` posted by a manual run on a fork's head stays until the next manual run, so a
  maintainer starts one after any later review or base change.
- A push to the base branch does not by itself make the result pending, because only a base ref
  change or an automatic base change counts.
- When the job fails before the helper posts (checkout, job timeout), an earlier `success` stays.
- The status is on the commit: two open pull requests with one head share it, and the last run
  wins, so a `success` can show on a pull request into another branch. Require the check on the
  default branch only.
- The status is only as strong as the workflow files on every branch, so a role that can write
  code must not be able to change workflow files. Do not rely on the check for such a role until
  the guard in nifeos/agent_workflow#901 is in place.
- The reviewer App's login is fixed to `nifeos-reviewer` in the helper and is not read from a
  variable, because a repository variable could override an organization variable. An adopter in
  another organization with another App gets `pending`.
"""

import datetime
import json
import os
import re
import subprocess
import sys
import time

REVIEWER_TYPE = 'Bot'
REVIEWER_LOGIN = 'nifeos-reviewer'
CONTEXT = 'agent review'

PR_QUERY = '''query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    pullRequest(number: $number) {
      state
      headRefOid
      baseRefName
      reviews(last: 100) {
        pageInfo { hasPreviousPage startCursor }
        nodes {
          state
          submittedAt
          commit { oid }
          author { __typename login }
        }
      }
      timelineItems(last: 1, itemTypes: [BASE_REF_CHANGED_EVENT, AUTOMATIC_BASE_CHANGE_SUCCEEDED_EVENT]) {
        nodes {
          __typename
          ... on BaseRefChangedEvent { id createdAt }
          ... on AutomaticBaseChangeSucceededEvent { id createdAt }
        }
      }
    }
  }
}'''

REVIEWS_QUERY = '''query($owner: String!, $name: String!, $number: Int!, $before: String!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(last: 100, before: $before) {
        pageInfo { hasPreviousPage startCursor }
        nodes {
          state
          submittedAt
          commit { oid }
          author { __typename login }
        }
      }
    }
  }
}'''

QUEUE_QUERY = '''query($owner: String!, $name: String!, $branch: String!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    mergeQueue(branch: $branch) {
      entries(first: 100) {
        pageInfo { hasNextPage endCursor }
        nodes {
          position
          pullRequest { number }
          headCommit { oid }
        }
      }
    }
  }
}'''

QUEUE_AFTER_QUERY = '''query($owner: String!, $name: String!, $branch: String!, $after: String!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    mergeQueue(branch: $branch) {
      entries(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          position
          pullRequest { number }
          headCommit { oid }
        }
      }
    }
  }
}'''


class ReadError(Exception):
    """A failed read or post."""


class UsageError(Exception):
    """A bad command line."""


def gh(arguments):
    """Run gh with a 60-second limit and return standard output, raising ReadError on failure."""
    try:
        result = subprocess.run(['gh', *arguments], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as error:
        raise ReadError(f'gh timed out after 60 seconds: {error}') from error
    if result.returncode != 0:
        message = result.stderr.strip() or f'gh exited {result.returncode}'
        raise ReadError(message)
    return result.stdout


def _valid_repository(repository):
    if not isinstance(repository, str):
        return False
    owner, sep, name = repository.partition('/')
    return bool(sep) and bool(owner) and bool(name) and '/' not in name


def _split_repository(repository):
    if not _valid_repository(repository):
        raise ReadError(f'the repository {repository!r} is not OWNER/NAME')
    owner, _, name = repository.partition('/')
    return owner, name


def _parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def _graphql(query, variables, run):
    arguments = [
        'api', 'graphql',
        '-f', f'query={query}',
        '-f', f'owner={variables["owner"]}',
        '-f', f'name={variables["name"]}',
    ]
    if 'number' in variables:
        arguments += ['-F', f'number={variables["number"]}']
    for key in ('before', 'branch', 'after'):
        if key in variables:
            arguments += ['-f', f'{key}={variables[key]}']
    output = run(arguments)
    try:
        answer = json.loads(output)
    except (TypeError, ValueError) as error:
        raise ReadError(f'the GraphQL answer is not JSON: {error}') from error
    if not isinstance(answer, dict):
        raise ReadError('the GraphQL answer is not an object')
    return answer


def _review_candidate(node):
    if not isinstance(node, dict):
        return None
    author = node.get('author')
    if not isinstance(author, dict):
        return None
    if author.get('__typename') != REVIEWER_TYPE or author.get('login') != REVIEWER_LOGIN:
        return None
    submitted = node.get('submittedAt')
    if submitted is None:
        return None
    commit = node.get('commit')
    oid = commit.get('oid') if isinstance(commit, dict) else None
    return {'state': node.get('state'), 'commit': oid, 'submittedAt': submitted}


def _newest_review(nodes):
    best = None
    best_time = None
    for node in nodes:
        candidate = _review_candidate(node)
        if candidate is None:
            continue
        when = candidate['submittedAt']
        parsed = _parse_time(when)
        if best is None:
            best, best_time = candidate, parsed
            continue
        if parsed is not None and best_time is not None:
            newer = parsed >= best_time
        else:
            newer = str(when) >= str(best['submittedAt'])
        if newer:
            best, best_time = candidate, parsed
    return best


def read_pr(repository, number, run):
    """Read one pull request's snapshot for the agent review decision."""
    owner, name = _split_repository(repository)
    answer = _graphql(PR_QUERY, {'owner': owner, 'name': name, 'number': number}, run)
    data = answer.get('data')
    if not isinstance(data, dict):
        raise ReadError(f'pull request #{number}: no data in the answer')
    repo = data.get('repository')
    if not isinstance(repo, dict):
        raise ReadError(f'pull request #{number}: no repository in the answer')
    default_ref = repo.get('defaultBranchRef')
    if not isinstance(default_ref, dict):
        raise ReadError(f'pull request #{number}: no defaultBranchRef in the answer')
    default = default_ref.get('name')
    if not isinstance(default, str) or not default:
        raise ReadError(f'pull request #{number}: no default branch name')
    pull = repo.get('pullRequest')
    if not isinstance(pull, dict):
        raise ReadError(f'pull request #{number}: no pullRequest in the answer')
    state = pull.get('state')
    head = pull.get('headRefOid')
    base = pull.get('baseRefName')
    for field_name, value in (('state', state), ('headRefOid', head), ('baseRefName', base)):
        if not isinstance(value, str) or not value:
            raise ReadError(f'pull request #{number}: missing {field_name}')
    reviews = pull.get('reviews')
    if not isinstance(reviews, dict):
        raise ReadError(f'pull request #{number}: missing reviews')
    nodes = reviews.get('nodes')
    if not isinstance(nodes, list):
        raise ReadError(f'pull request #{number}: missing review nodes')
    review = _newest_review(nodes)
    page_info = reviews.get('pageInfo') or {}
    while review is None and page_info.get('hasPreviousPage'):
        cursor = page_info.get('startCursor')
        if not isinstance(cursor, str) or not cursor:
            raise ReadError(f'pull request #{number}: a reviews page has no startCursor')
        answer = _graphql(REVIEWS_QUERY,
                          {'owner': owner, 'name': name, 'number': number, 'before': cursor}, run)
        data = answer.get('data')
        repo = data.get('repository') if isinstance(data, dict) else None
        page_pull = repo.get('pullRequest') if isinstance(repo, dict) else None
        reviews = page_pull.get('reviews') if isinstance(page_pull, dict) else None
        if not isinstance(reviews, dict):
            raise ReadError(f'pull request #{number}: no reviews page in the answer')
        nodes = reviews.get('nodes')
        if not isinstance(nodes, list):
            raise ReadError(f'pull request #{number}: missing review nodes on an older page')
        review = _newest_review(nodes)
        page_info = reviews.get('pageInfo') or {}
    if review is not None and not isinstance(review.get('state'), str):
        raise ReadError(f'pull request #{number}: the newest review has no state')
    timeline = pull.get('timelineItems')
    if not isinstance(timeline, dict):
        raise ReadError(f'pull request #{number}: missing timelineItems')
    timeline_nodes = timeline.get('nodes')
    if not isinstance(timeline_nodes, list):
        raise ReadError(f'pull request #{number}: missing timeline nodes')
    base_change = None
    for node in timeline_nodes:
        if not isinstance(node, dict):
            continue
        if node.get('__typename') not in ('BaseRefChangedEvent',
                                          'AutomaticBaseChangeSucceededEvent'):
            continue
        event_id = node.get('id')
        created = node.get('createdAt')
        if not isinstance(event_id, str) or not isinstance(created, str):
            raise ReadError(f'pull request #{number}: a base change event is missing id or createdAt')
        base_change = {'id': event_id, 'createdAt': created}
    return {'number': number, 'default': default, 'state': state, 'head': head, 'base': base,
            'review': review, 'base_change': base_change}


def read_queue(repository, branch, run):
    """Read every page of the merge queue for a branch; return (default_branch, entries)."""
    owner, name = _split_repository(repository)
    answer = _graphql(QUEUE_QUERY, {'owner': owner, 'name': name, 'branch': branch}, run)
    default = None
    entries = []
    query = QUEUE_QUERY
    variables = {'owner': owner, 'name': name, 'branch': branch}
    first = True
    while True:
        data = answer.get('data')
        if not isinstance(data, dict):
            raise ReadError(f'merge queue of {repository} branch {branch}: no data in the answer')
        repo = data.get('repository')
        if not isinstance(repo, dict):
            raise ReadError(f'merge queue of {repository} branch {branch}: no repository')
        if first:
            default_ref = repo.get('defaultBranchRef')
            if not isinstance(default_ref, dict):
                raise ReadError(f'merge queue of {repository} branch {branch}: no defaultBranchRef')
            default = default_ref.get('name')
            if not isinstance(default, str) or not default:
                raise ReadError(f'merge queue of {repository} branch {branch}: no default branch')
            first = False
        queue = repo.get('mergeQueue')
        if not isinstance(queue, dict):
            raise ReadError(f'merge queue of {repository} branch {branch}: mergeQueue is null')
        connection = queue.get('entries')
        if not isinstance(connection, dict):
            raise ReadError(f'merge queue of {repository} branch {branch}: missing entries')
        nodes = connection.get('nodes')
        if not isinstance(nodes, list):
            raise ReadError(f'merge queue of {repository} branch {branch}: missing entry nodes')
        for node in nodes:
            if not isinstance(node, dict):
                raise ReadError(f'merge queue of {repository} branch {branch}: an entry is malformed')
            position = node.get('position')
            pull = node.get('pullRequest')
            head_commit = node.get('headCommit')
            number = pull.get('number') if isinstance(pull, dict) else None
            if (not isinstance(position, int) or isinstance(position, bool)
                    or not isinstance(number, int) or isinstance(number, bool)):
                raise ReadError(
                    f'merge queue of {repository} branch {branch}: an entry is missing a field')
            if head_commit is None:
                head = None
            elif isinstance(head_commit, dict):
                head = head_commit.get('oid')
                if not isinstance(head, str) or not head:
                    raise ReadError(
                        f'merge queue of {repository} branch {branch}: '
                        'an entry has no headCommit oid')
            else:
                raise ReadError(
                    f'merge queue of {repository} branch {branch}: an entry has a malformed headCommit')
            entries.append({'position': position, 'number': number, 'head': head})
        page_info = connection.get('pageInfo') or {}
        if not page_info.get('hasNextPage'):
            break
        cursor = page_info.get('endCursor')
        if not isinstance(cursor, str) or not cursor:
            raise ReadError(
                f'merge queue of {repository} branch {branch}: a page has no endCursor')
        query = QUEUE_AFTER_QUERY
        variables = {'owner': owner, 'name': name, 'branch': branch, 'after': cursor}
        answer = _graphql(query, variables, run)
    return default, entries


def merge_group_pull_request(ref):
    """The pull request number in a merge group head_ref, or None when it names none."""
    if not isinstance(ref, str):
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'queue-pull-request.sh')
    try:
        result = subprocess.run(['sh', path, 'merge_group', '', ref],
                                capture_output=True, text=True)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.strip()
    if not text.isdigit():
        return None
    return int(text)


def read_merge_group(arguments, run):
    """Read the merge group's snapshot and the pull requests at or ahead of its entry."""
    repository = arguments.get('repository') or ''
    head_sha = arguments.get('merge_group_head_sha') or ''
    base_ref = arguments.get('merge_group_base_ref') or ''
    head_ref = arguments.get('merge_group_head_ref') or ''
    ref_pr = merge_group_pull_request(head_ref)
    snapshot = {'head_sha': head_sha, 'base_ref': base_ref, 'ref_pr': ref_pr,
                'default': None, 'base_branch': None, 'group': [], 'group_error': None}
    if ref_pr is None:
        snapshot['group_error'] = 'the merge group ref names no pull request'
        return snapshot
    prefix = 'refs/heads/'
    if not base_ref.startswith(prefix) or not base_ref[len(prefix):]:
        snapshot['group_error'] = 'the merge group base ref is malformed'
        return snapshot
    branch = base_ref[len(prefix):]
    snapshot['base_branch'] = branch
    default, entries = read_queue(repository, branch, run)
    snapshot['default'] = default
    if branch != default:
        snapshot['group_error'] = 'the merge group is not on the default branch'
        return snapshot
    entry = next((item for item in entries
                  if item['head'] is not None and item['head'] == head_sha), None)
    if entry is None:
        snapshot['group_error'] = 'the merge group commit is not in the queue'
        return snapshot
    if entry['number'] != ref_pr:
        snapshot['group_error'] = (f'the merge group ref names pull request #{ref_pr}, '
                                   f'not #{entry["number"]}')
        return snapshot
    ahead = sorted((item for item in entries if item['position'] <= entry['position']),
                   key=lambda item: item['position'])
    if not ahead:
        snapshot['group_error'] = 'the merge group has no entries'
        return snapshot
    snapshot['group'] = [read_pr(repository, item['number'], run) for item in ahead]
    return snapshot


def decide_pr(snapshot):
    """(state, reason, description) for one pull request snapshot."""
    if snapshot.get('state') != 'OPEN':
        return 'pending', 'the pull request is not open', 'not open'
    if snapshot.get('base') != snapshot.get('default'):
        return 'pending', 'the base is not the default branch', 'the base is not the default branch'
    review = snapshot.get('review')
    if review is None:
        return 'pending', 'no review by the reviewer App', 'no review by the reviewer App'
    if review.get('state') != 'APPROVED':
        return ('pending', f'the newest review by the reviewer App is {review.get("state")}',
                'the reviewer App has not approved')
    if review.get('commit') != snapshot.get('head'):
        return 'pending', 'the approval is not of the head', 'the approval is not of the head'
    submitted = review.get('submittedAt')
    if submitted is None or submitted == '':
        return 'pending', 'the approval has no submission time', 'the approval has no submission time'
    submitted_time = _parse_time(submitted)
    base_change = snapshot.get('base_change')
    if base_change is not None:
        created = base_change.get('createdAt') if isinstance(base_change, dict) else None
        base_time = _parse_time(created)
        if submitted_time is None or base_time is None or not (submitted_time > base_time):
            return ('pending', 'the approval is not newer than the last base change',
                    'the approval is not newer than the last base change')
    elif submitted_time is None:
        return 'pending', 'the approval has no submission time', 'the approval has no submission time'
    return 'success', 'the reviewer App approved the head', 'approved by the reviewer App'


def decide_merge(snapshot):
    """(state, reason, description) for a merge group snapshot."""
    error = snapshot.get('group_error')
    if error:
        return 'pending', error, error
    group = snapshot.get('group') or []
    if not group:
        return 'pending', 'the merge group has no entries', 'the merge group has no entries'
    for item in group:
        state, reason, description = decide_pr(item)
        if state != 'success':
            number = item.get('number')
            return ('pending', f'pull request #{number}: {reason}',
                    f'pull request #{number}: {description}')
    return ('success', 'the reviewer App approved every pull request of the group',
            'approved by the reviewer App for the group')


def post_status(run, repository, sha, state, description, target_url):
    """Send exactly one commit status."""
    text = ' '.join(str(description).split())[:140]
    arguments = [
        'api', '-X', 'POST', f'repos/{repository}/statuses/{sha}',
        '-f', f'state={state}',
        '-f', f'context={CONTEXT}',
        '-f', f'description={text}',
    ]
    if target_url:
        arguments += ['-f', f'target_url={target_url}']
    try:
        run(arguments)
    except subprocess.TimeoutExpired as error:
        raise ReadError(f'the status post timed out: {error}') from error


QUEUE_RETRY_REASONS = (
    'the merge group commit is not in the queue',
    'the merge group has no entries',
)


def _needs_retry(first, last, decision):
    if first != last:
        return True
    error = last.get('group_error') or ''
    if error in QUEUE_RETRY_REASONS:
        return True
    if error.startswith('the merge group ref names pull request #'):
        return True
    state, reason, _description = decision
    if state == 'pending' and reason.endswith('the pull request is not open'):
        return True
    return False


def _error_target(mode, arguments, first):
    if mode == 'merge':
        return arguments.get('merge_group_head_sha') or (first or {}).get('head_sha') or ''
    event = arguments.get('event') or ''
    explicit = arguments.get('pull_request', 0)
    try:
        explicit = int(explicit)
    except (TypeError, ValueError):
        explicit = 0
    if event in ('pull_request', 'pull_request_review') and explicit <= 0:
        head = arguments.get('event_head') or ''
        if head:
            return head
    if first is not None:
        return first.get('head') or ''
    if event in ('pull_request', 'pull_request_review'):
        return arguments.get('event_head') or ''
    return ''


def _report_read_failure(run, repository, error, dry_run, target, target_url):
    print(f'agent_review: {error}', file=sys.stderr)
    if not dry_run and target:
        try:
            post_status(run, repository, target, 'pending', 'the reading failed', target_url)
        except (ReadError, subprocess.TimeoutExpired) as post_error:
            print(f'agent_review: {post_error}', file=sys.stderr)
    return 1


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == 'true':
            return True
        if lowered == 'false':
            return False
    raise ValueError(f'expected true or false, got {value!r}')


def _as_int(value):
    if isinstance(value, bool):
        raise ValueError(f'expected a number, got {value!r}')
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip(), 10)
        except ValueError:
            pass
    raise ValueError(f'expected a number, got {value!r}')


def report(arguments, run=gh, sleep=time.sleep):
    """Decide and print one status, and post it unless this is a dry run."""
    repository = arguments.get('repository') or ''
    if not _valid_repository(repository):
        print('agent_review: --repository must be OWNER/NAME', file=sys.stderr)
        return 2
    try:
        explicit_pr = _as_int(arguments.get('pull_request', 0))
        event_pr = _as_int(arguments.get('event_pull_request', 0))
        head_from_fork = _as_bool(arguments.get('head_from_fork', False))
        dry_run = _as_bool(arguments.get('dry_run', False))
    except ValueError as error:
        print(f'agent_review: {error}', file=sys.stderr)
        return 2
    event = arguments.get('event') or ''
    target_url = arguments.get('target_url') or ''
    event_head = arguments.get('event_head') or ''
    mode = None
    number = 0
    if explicit_pr > 0:
        mode = 'pr'
        number = explicit_pr
    elif event in ('pull_request', 'pull_request_review'):
        if head_from_fork:
            if event_pr <= 0:
                print('agent_review: a fork event needs a pull request number', file=sys.stderr)
                return 2
            print('agent review: not reported: a pull request from a fork cannot post a status '
                  'from its events; run the workflow by hand with pull-request: '
                  f'{event_pr}')
            return 0
        if event_pr <= 0:
            print('agent_review: the event names no pull request number', file=sys.stderr)
            return 2
        mode = 'pr'
        number = event_pr
    elif event == 'merge_group':
        mode = 'merge'
    else:
        print('agent_review: unsupported event without --pull-request', file=sys.stderr)
        return 2

    if mode == 'pr':
        first = last = None
        try:
            first = read_pr(repository, number, run)
            last = read_pr(repository, number, run)
        except (ReadError, subprocess.TimeoutExpired) as error:
            target = _error_target(mode, arguments, first)
            return _report_read_failure(run, repository, error, dry_run, target, target_url)
        if first != last:
            state = 'pending'
            reason = 'the pull request changed during the reading'
            description = 'changed during the reading'
        else:
            state, reason, description = decide_pr(last)
        target = (last or {}).get('head') or (first or {}).get('head') or event_head
    else:
        first = last = None
        pairs = 0
        while pairs < 5:
            pairs += 1
            first = None
            try:
                first = read_merge_group(arguments, run)
                last = read_merge_group(arguments, run)
            except (ReadError, subprocess.TimeoutExpired) as error:
                if pairs < 5:
                    sleep(10)
                    continue
                target = _error_target(mode, arguments, first)
                return _report_read_failure(run, repository, error, dry_run, target, target_url)
            decision = decide_merge(last)
            if not _needs_retry(first, last, decision) or pairs >= 5:
                break
            sleep(10)
        if first != last:
            state = 'pending'
            reason = 'the merge group changed during the reading'
            description = 'changed during the reading'
        else:
            state, reason, description = decide_merge(last)
        target = (arguments.get('merge_group_head_sha') or (last or {}).get('head_sha')
                  or (first or {}).get('head_sha') or '')

    print(f'agent review: {state} on {target}: {reason}')
    if dry_run:
        return 0
    if not target:
        print('agent_review: no target commit to report on', file=sys.stderr)
        return 1
    try:
        post_status(run, repository, target, state, description, target_url)
    except (ReadError, subprocess.TimeoutExpired) as error:
        print(f'agent_review: {error}', file=sys.stderr)
        return 1
    return 0


OPTIONS = {
    '--repository': ('repository', 'str'),
    '--event': ('event', 'str'),
    '--pull-request': ('pull_request', 'int'),
    '--event-pull-request': ('event_pull_request', 'int'),
    '--event-head': ('event_head', 'str'),
    '--head-from-fork': ('head_from_fork', 'bool'),
    '--merge-group-head-sha': ('merge_group_head_sha', 'str'),
    '--merge-group-base-ref': ('merge_group_base_ref', 'str'),
    '--merge-group-head-ref': ('merge_group_head_ref', 'str'),
    '--target-url': ('target_url', 'str'),
    '--dry-run': ('dry_run', 'bool'),
}


def parse_arguments(arguments):
    values = {
        'repository': '', 'event': '', 'pull_request': 0, 'event_pull_request': 0,
        'event_head': '', 'head_from_fork': False, 'merge_group_head_sha': '',
        'merge_group_base_ref': '', 'merge_group_head_ref': '', 'target_url': '',
        'dry_run': False,
    }
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if '=' in token and token.startswith('--'):
            option, _, raw = token.partition('=')
            index += 1
        else:
            option = token
            if option not in OPTIONS:
                raise UsageError(f'unknown argument {option!r}')
            if index + 1 >= len(arguments):
                raise UsageError(f'{option} needs a value')
            raw = arguments[index + 1]
            index += 2
        if option not in OPTIONS:
            raise UsageError(f'unknown argument {option!r}')
        key, kind = OPTIONS[option]
        if kind == 'str':
            values[key] = raw
        elif kind == 'int':
            try:
                values[key] = int(raw, 10)
            except ValueError as error:
                raise UsageError(f'{option} needs a number, got {raw!r}') from error
        else:
            try:
                values[key] = _as_bool(raw)
            except ValueError as error:
                raise UsageError(f'{option} needs true or false, got {raw!r}') from error
    return values


def main(argv):
    arguments = argv[1:]
    if arguments == ['--selftest']:
        return selftest()
    if not arguments or arguments[0] != 'report':
        print('usage: agent_review.py report --repository OWNER/NAME --event EVENT ...',
              file=sys.stderr)
        return 2
    try:
        values = parse_arguments(arguments[1:])
    except UsageError as error:
        print(f'agent_review: {error}', file=sys.stderr)
        return 2
    return report(values)


def selftest():
    import contextlib
    import io
    import tempfile

    failures = []

    def fail(case, message):
        failures.append(f'FAIL {case}: {message}')

    def expect(case, got, want):
        if got != want:
            fail(case, f'got {got!r}, want {want!r}')

    def check(case, condition, message=''):
        if not condition:
            fail(case, message or 'condition failed')

    REPO = 'partsfoundry/example'
    PR = 42
    HEAD = 'a' * 40
    OLD = 'b' * 40
    OTHER = 'c' * 40
    MG_HEAD = 'd' * 40
    H41 = '1' * 40
    H43 = '3' * 40
    APPROVED_AT = '2026-12-30T12:00:00Z'
    EARLIER = '2026-12-30T11:00:00Z'
    LATER = '2026-12-30T13:00:00Z'

    def review_node(state='APPROVED', commit=HEAD, submitted=APPROVED_AT,
                    login='nifeos-reviewer', kind='Bot'):
        return {'state': state, 'submittedAt': submitted,
                'commit': {'oid': commit} if commit is not None else None,
                'author': {'__typename': kind, 'login': login}}

    def change_node(kind='BaseRefChangedEvent', created=EARLIER, event_id='e1'):
        return {'__typename': kind, 'id': event_id, 'createdAt': created}

    def pr_answer(number=PR, state='OPEN', head=HEAD, base='main', default='main',
                  reviews=None, changes=None, has_previous=False, start_cursor='cursor-1',
                  total_count=3):
        return json.dumps({'data': {'repository': {
            'defaultBranchRef': {'name': default},
            'pullRequest': {
                'state': state,
                'headRefOid': head,
                'baseRefName': base,
                'reviews': {
                    'pageInfo': {'hasPreviousPage': has_previous, 'startCursor': start_cursor},
                    'nodes': reviews if reviews is not None else [],
                },
                'timelineItems': {
                    'totalCount': total_count,
                    'nodes': changes if changes is not None else [],
                },
            },
        }}})

    def reviews_answer(nodes, has_previous=False, start_cursor='cursor-old'):
        return json.dumps({'data': {'repository': {'pullRequest': {'reviews': {
            'pageInfo': {'hasPreviousPage': has_previous, 'startCursor': start_cursor},
            'nodes': nodes,
        }}}}})

    def queue_answer(entries, default='main', has_next=False, end_cursor=None):
        return json.dumps({'data': {'repository': {
            'defaultBranchRef': {'name': default},
            'mergeQueue': {'entries': {
                'pageInfo': {'hasNextPage': has_next, 'endCursor': end_cursor},
                'nodes': [{'position': entry['position'],
                           'pullRequest': {'number': entry['number']},
                           'headCommit': {'oid': entry['head']}} for entry in entries],
            }},
        }}})

    class Runner:
        def __init__(self, handler):
            self.handler = handler
            self.calls = []

        def __call__(self, arguments):
            self.calls.append(list(arguments))
            return self.handler(list(arguments))

    def query_of(arguments):
        for index, value in enumerate(arguments[:-1]):
            if value == '-f' and arguments[index + 1].startswith('query='):
                return arguments[index + 1][len('query='):]
        return None

    def variable_of(arguments, name):
        for index, value in enumerate(arguments[:-1]):
            if value in ('-f', '-F') and arguments[index + 1].startswith(name + '='):
                return arguments[index + 1].split('=', 1)[1]
        return None

    def is_post(arguments):
        return (len(arguments) >= 3 and arguments[0] == 'api' and arguments[1] == '-X'
                and arguments[2] == 'POST')

    def posts_of(runner):
        return [arguments for arguments in runner.calls if is_post(arguments)]

    def status_posted(arguments):
        fields = {}
        for index, value in enumerate(arguments[:-1]):
            if value == '-f' and '=' in arguments[index + 1]:
                key, _, val = arguments[index + 1].partition('=')
                fields[key] = val
        return fields

    def run_report(arguments, handler, sleeps=None):
        runner = Runner(handler)
        if sleeps is None:
            sleeps = []
        out, err = io.StringIO(), io.StringIO()

        def fake_sleep(seconds):
            sleeps.append(seconds)

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = report(arguments, run=runner, sleep=fake_sleep)
        return code, out.getvalue(), err.getvalue(), runner, sleeps

    def pr_arguments(**overrides):
        arguments = {
            'repository': REPO, 'event': 'pull_request', 'pull_request': 0,
            'event_pull_request': PR, 'event_head': HEAD, 'head_from_fork': False,
            'merge_group_head_sha': '', 'merge_group_base_ref': '',
            'merge_group_head_ref': '', 'target_url': '', 'dry_run': False,
        }
        arguments.update(overrides)
        return arguments

    def merge_arguments(**overrides):
        arguments = {
            'repository': REPO, 'event': 'merge_group', 'pull_request': 0,
            'event_pull_request': 0, 'event_head': '', 'head_from_fork': False,
            'merge_group_head_sha': MG_HEAD, 'merge_group_base_ref': 'refs/heads/main',
            'merge_group_head_ref': f'refs/heads/gh-readonly-queue/main/pr-{PR}-{MG_HEAD}',
            'target_url': '', 'dry_run': False,
        }
        arguments.update(overrides)
        return arguments

    def decide_answer(answer, number=PR):
        snapshot = read_pr(REPO, number, Runner(lambda arguments: answer))
        return decide_pr(snapshot)

    def expect_one_post(case, runner, state, sha):
        posts = posts_of(runner)
        expect(f'{case}: one status posted', len(posts), 1)
        if not posts:
            return
        fields = status_posted(posts[0])
        expect(f'{case}: status context', fields.get('context'), CONTEXT)
        expect(f'{case}: status state', fields.get('state'), state)
        check(f'{case}: status commit', posts[0][3] == f'repos/{REPO}/statuses/{sha}',
              posts[0][3])
        check(f'{case}: description length', len(fields.get('description', '')) <= 140,
              f'{len(fields.get("description", ""))} characters')

    # The decision for one pull request.
    expect('approval newer than no base change',
           decide_answer(pr_answer(reviews=[review_node()])),
           ('success', 'the reviewer App approved the head',
            'approved by the reviewer App'))
    for kind in ('BaseRefChangedEvent', 'AutomaticBaseChangeSucceededEvent'):
        expect(f'approval newer than {kind}',
               decide_answer(pr_answer(reviews=[review_node()],
                                       changes=[change_node(kind=kind, created=EARLIER)])),
               ('success', 'the reviewer App approved the head',
                'approved by the reviewer App'))
    expect('no review is pending', decide_answer(pr_answer(reviews=[])),
           ('pending', 'no review by the reviewer App', 'no review by the reviewer App'))
    expect('a review by a User is ignored',
           decide_answer(pr_answer(reviews=[review_node(kind='User')])),
           ('pending', 'no review by the reviewer App', 'no review by the reviewer App'))
    expect('a review by another Bot is ignored',
           decide_answer(pr_answer(reviews=[review_node(login='other-bot')])),
           ('pending', 'no review by the reviewer App', 'no review by the reviewer App'))
    expect('a non-APPROVED newest review is pending',
           decide_answer(pr_answer(reviews=[review_node(state='CHANGES_REQUESTED')])),
           ('pending', 'the newest review by the reviewer App is CHANGES_REQUESTED',
            'the reviewer App has not approved'))
    expect('an approval of an older commit is pending',
           decide_answer(pr_answer(reviews=[review_node(commit=OLD)])),
           ('pending', 'the approval is not of the head', 'the approval is not of the head'))
    for kind in ('BaseRefChangedEvent', 'AutomaticBaseChangeSucceededEvent'):
        expect(f'an approval older than {kind} is pending',
               decide_answer(pr_answer(reviews=[review_node(submitted=EARLIER)],
                                       changes=[change_node(kind=kind, created=APPROVED_AT)])),
               ('pending', 'the approval is not newer than the last base change',
                'the approval is not newer than the last base change'))
    expect('an approval at the same time as a base change is pending',
           decide_answer(pr_answer(reviews=[review_node(submitted=APPROVED_AT)],
                                   changes=[change_node(created=APPROVED_AT)])),
           ('pending', 'the approval is not newer than the last base change',
            'the approval is not newer than the last base change'))
    expect('a base other than the default branch is pending',
           decide_answer(pr_answer(base='dev', reviews=[review_node()])),
           ('pending', 'the base is not the default branch',
            'the base is not the default branch'))
    for state in ('CLOSED', 'MERGED'):
        expect(f'a {state} pull request is pending',
               decide_answer(pr_answer(state=state, reviews=[review_node()])),
               ('pending', 'the pull request is not open', 'not open'))
    expect('a review with no submission time is ignored',
           decide_answer(pr_answer(reviews=[review_node(submitted=None)])),
           ('pending', 'no review by the reviewer App', 'no review by the reviewer App'))
    missing_snapshot = {
        'number': PR, 'default': 'main', 'state': 'OPEN', 'head': HEAD, 'base': 'main',
        'review': {'state': 'APPROVED', 'commit': HEAD, 'submittedAt': None},
        'base_change': None,
    }
    expect('an approval with no submission time is pending', decide_pr(missing_snapshot),
           ('pending', 'the approval has no submission time',
            'the approval has no submission time'))
    expect('an unreadable approval time is pending',
           decide_answer(pr_answer(reviews=[review_node(submitted='not-a-time')],
                                   changes=[change_node(created=APPROVED_AT)])),
           ('pending', 'the approval is not newer than the last base change',
            'the approval is not newer than the last base change'))
    expect('an unreadable base change time is pending',
           decide_answer(pr_answer(reviews=[review_node()],
                                   changes=[change_node(created='not-a-time')])),
           ('pending', 'the approval is not newer than the last base change',
            'the approval is not newer than the last base change'))
    expect('an unreadable approval time with no base change is pending',
           decide_answer(pr_answer(reviews=[review_node(submitted='not-a-time')])),
           ('pending', 'the approval has no submission time',
            'the approval has no submission time'))
    for state in ('CHANGES_REQUESTED', 'COMMENTED', 'DISMISSED'):
        expect(f'an earlier APPROVED followed by {state} is pending',
               decide_answer(pr_answer(reviews=[
                   review_node(submitted=EARLIER),
                   review_node(state=state, submitted=APPROVED_AT)])),
               ('pending', f'the newest review by the reviewer App is {state}',
                'the reviewer App has not approved'))
    expect('an APPROVED after CHANGES_REQUESTED is success',
           decide_answer(pr_answer(reviews=[
               review_node(state='CHANGES_REQUESTED', submitted=EARLIER),
               review_node(state='APPROVED', submitted=APPROVED_AT)])),
           ('success', 'the reviewer App approved the head',
            'approved by the reviewer App'))
    expect('a newer review by another Bot does not hide the reviewer App',
           decide_answer(pr_answer(reviews=[
               review_node(submitted=EARLIER),
               review_node(login='other-bot', submitted=LATER)])),
           ('success', 'the reviewer App approved the head',
            'approved by the reviewer App'))

    # Reviews paging back, and the timeline's totalCount ignored.
    def paging_handler(arguments):
        query = query_of(arguments)
        if query == PR_QUERY:
            return pr_answer(reviews=[], has_previous=True, start_cursor='page-2')
        if query == REVIEWS_QUERY:
            before = variable_of(arguments, 'before')
            if before == 'page-2':
                return reviews_answer([], has_previous=True, start_cursor='page-1')
            if before == 'page-1':
                return reviews_answer([review_node()], has_previous=False)
        raise AssertionError(('unexpected paging call', arguments))

    paging_runner = Runner(paging_handler)
    paging_snapshot = read_pr(REPO, PR, paging_runner)
    expect('reviews paging back to an older page', decide_pr(paging_snapshot)[0], 'success')
    expect('reviews paging used REVIEWS_QUERY twice',
           sum(1 for call in paging_runner.calls if query_of(call) == REVIEWS_QUERY), 2)
    expect('timeline totalCount is ignored',
           decide_answer(pr_answer(reviews=[review_node()], changes=[], total_count=99)),
           ('success', 'the reviewer App approved the head',
            'approved by the reviewer App'))

    # The queries read no review text and no totalCount.
    for name, query in (('PR_QUERY', PR_QUERY), ('REVIEWS_QUERY', REVIEWS_QUERY),
                        ('QUEUE_QUERY', QUEUE_QUERY), ('QUEUE_AFTER_QUERY', QUEUE_AFTER_QUERY)):
        for forbidden in ('body', 'bodyText', 'bodyHTML', 'comments', 'totalCount'):
            check(f'{name} has no {forbidden} field',
                  re.search(r'\b' + forbidden + r'\b', query) is None,
                  f'{name} names {forbidden}')

    def two_pr_handler(first, second):
        state = {'reads': 0}

        def handler(arguments):
            if is_post(arguments):
                return '{}'
            if query_of(arguments) == PR_QUERY:
                state['reads'] += 1
                answer = first if state['reads'] == 1 else second
                if isinstance(answer, Exception):
                    raise answer
                return answer
            raise AssertionError(('unexpected two-reading call', arguments))

        return handler

    # Two readings for one pull request.
    answer = pr_answer(reviews=[review_node()])
    code, out, err, runner, sleeps = run_report(pr_arguments(), two_pr_handler(answer, answer))
    expect('same readings exit', code, 0)
    expect('same readings print line', out.strip(),
           f'agent review: success on {HEAD}: the reviewer App approved the head')
    expect_one_post('same readings', runner, 'success', HEAD)
    expect('same readings sleep never', sleeps, [])

    changes = (
        ('a base ref change between readings',
         pr_answer(reviews=[review_node()]),
         pr_answer(base='dev', reviews=[review_node()]), HEAD),
        ('a new base change event between readings',
         pr_answer(reviews=[review_node()]),
         pr_answer(reviews=[review_node()],
                   changes=[change_node(created=LATER)]), HEAD),
        ('a new head between readings',
         pr_answer(reviews=[review_node()]),
         pr_answer(head=OTHER, reviews=[review_node(commit=OTHER)]), OTHER),
        ('a new review between readings',
         pr_answer(reviews=[review_node(submitted=EARLIER)]),
         pr_answer(reviews=[review_node(submitted=APPROVED_AT)]), HEAD),
        ('a dismissed review between readings',
         pr_answer(reviews=[review_node()]),
         pr_answer(reviews=[review_node(state='DISMISSED')]), HEAD),
    )
    for case, first_answer, second_answer, want_sha in changes:
        code, out, err, runner, sleeps = run_report(
            pr_arguments(), two_pr_handler(first_answer, second_answer))
        expect(f'{case} exit', code, 0)
        check(f'{case} prints changed during the reading',
              'the pull request changed during the reading' in out, out)
        expect_one_post(case, runner, 'pending', want_sha)
        fields = status_posted(posts_of(runner)[0])
        expect(f'{case} description', fields.get('description'), 'changed during the reading')

    code, out, err, runner, sleeps = run_report(
        pr_arguments(), two_pr_handler(answer, ReadError('the read failed')))
    expect('second reading failing exit', code, 1)
    check('second reading failing prints the error', 'the read failed' in err, err)
    expect_one_post('second reading failing', runner, 'pending', HEAD)

    timeout = subprocess.TimeoutExpired(['gh'], 60)
    code, out, err, runner, sleeps = run_report(
        pr_arguments(), two_pr_handler(timeout, timeout))
    expect('timeout exit', code, 1)
    check('timeout prints an error', bool(err), err)
    expect_one_post('timeout', runner, 'pending', HEAD)

    code, out, err, runner, sleeps = run_report(
        pr_arguments(dry_run=True), two_pr_handler(answer, answer))
    expect('dry run exit', code, 0)
    expect('dry run posts none', posts_of(runner), [])
    check('dry run prints the decision', out.startswith('agent review: success on '), out)

    def no_calls(arguments):
        raise AssertionError(('a fork event read or posted', arguments))

    code, out, err, runner, sleeps = run_report(
        pr_arguments(head_from_fork=True, event_pull_request=77), no_calls)
    expect('fork event exit', code, 0)
    expect('fork event posts none', posts_of(runner), [])
    check('fork event message names the number',
          'not reported' in out and 'pull-request: 77' in out, out)

    code, out, err, runner, sleeps = run_report(
        pr_arguments(event='workflow_dispatch', pull_request=PR, event_pull_request=0,
                     event_head=''),
        two_pr_handler(ReadError('the read failed'), ReadError('the read failed')))
    expect('manual read failure exit', code, 1)
    expect('manual read failure posts none', posts_of(runner), [])

    # Merge groups.
    def entry(position, number, head):
        return {'position': position, 'number': number, 'head': head}

    def approved(number, head):
        return pr_answer(number=number, head=head,
                         reviews=[review_node(commit=head, submitted=APPROVED_AT)])

    def merge_runner(queue_for, pr_for):
        queue_count = {'n': 0}
        pr_counts = {}

        def handler(arguments):
            if is_post(arguments):
                return '{}'
            query = query_of(arguments)
            if query in (QUEUE_QUERY, QUEUE_AFTER_QUERY):
                queue_count['n'] += 1
                after = variable_of(arguments, 'after')
                return queue_for(queue_count['n'], after, query == QUEUE_AFTER_QUERY)
            if query == PR_QUERY:
                number = int(variable_of(arguments, 'number'))
                pr_counts[number] = pr_counts.get(number, 0) + 1
                return pr_for(number, pr_counts[number])
            raise AssertionError(('unexpected merge query', query))

        return handler

    entry41 = entry(1, 41, H41)
    entry42 = entry(2, PR, MG_HEAD)
    entry43 = entry(3, 43, H43)

    def queue_for_6a(count, after, is_after):
        if is_after:
            return queue_answer([entry42, entry43], has_next=False)
        return queue_answer([entry41], has_next=True, end_cursor='q2')

    heads = {41: H41, PR: MG_HEAD, 43: H43}

    def pr_for_6a(number, count):
        return approved(number, heads[number])

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_6a, pr_for_6a))
    expect('both approved merge group exit', code, 0)
    check('both approved merge group line',
          f'agent review: success on {MG_HEAD}: the reviewer App approved every pull request of the group' in out,
          out)
    expect_one_post('both approved merge group', runner, 'success', MG_HEAD)
    expect('both approved merge group sleeps never', sleeps, [])
    numbers = sorted({int(variable_of(call, 'number'))
                      for call in runner.calls if query_of(call) == PR_QUERY})
    expect('merge group includes entries at or ahead', numbers, [41, PR])

    def queue_for_6b(count, after, is_after):
        return queue_answer([entry41, entry42])

    def pr_for_6b(number, count):
        if number == 41:
            return pr_answer(number=41, head=H41, reviews=[])
        return approved(number, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_6b, pr_for_6b))
    expect('group with first unapproved exit', code, 0)
    check('group with first unapproved names the first pull request',
          'pull request #41: no review by the reviewer App' in out, out)
    expect_one_post('group with first unapproved', runner, 'pending', MG_HEAD)
    expect('group with first unapproved sleeps never', sleeps, [])

    null_behind_queue = json.dumps({'data': {'repository': {
        'defaultBranchRef': {'name': 'main'},
        'mergeQueue': {'entries': {
            'pageInfo': {'hasNextPage': False, 'endCursor': None},
            'nodes': [
                {'position': 2, 'pullRequest': {'number': PR},
                 'headCommit': {'oid': MG_HEAD}},
                {'position': 3, 'pullRequest': {'number': 43},
                 'headCommit': None},
            ],
        }},
    }}})

    def queue_for_null_behind(count, after, is_after):
        return null_behind_queue

    def pr_for_null_behind(number, count):
        return approved(number, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_null_behind, pr_for_null_behind))
    expect('null headCommit behind the group exit', code, 0)
    expect('null headCommit behind the group sleeps never', sleeps, [])
    expect_one_post('null headCommit behind the group', runner, 'success', MG_HEAD)
    numbers = sorted({int(variable_of(call, 'number'))
                      for call in runner.calls if query_of(call) == PR_QUERY})
    expect('null headCommit behind the group reads only the group', numbers, [PR])

    unknown = read_merge_group(
        merge_arguments(),
        Runner(merge_runner(lambda count, after, is_after: queue_answer([entry(1, PR, OTHER)]),
                            lambda number, count: approved(number, MG_HEAD))))
    expect('unknown merge group head is pending', decide_merge(unknown)[0], 'pending')
    expect('unknown merge group head reason', unknown['group_error'],
           'the merge group commit is not in the queue')

    another = read_merge_group(
        merge_arguments(),
        Runner(merge_runner(lambda count, after, is_after: queue_answer([entry(1, 43, MG_HEAD)]),
                            lambda number, count: approved(number, MG_HEAD))))
    expect('entry for another pull request is pending', decide_merge(another)[0], 'pending')
    expect('entry for another pull request reason', another['group_error'],
           'the merge group ref names pull request #42, not #43')

    other_branch = read_merge_group(
        merge_arguments(merge_group_base_ref='refs/heads/other'),
        Runner(merge_runner(lambda count, after, is_after: queue_answer([entry42]),
                            lambda number, count: approved(number, MG_HEAD))))
    expect('queue on another branch is pending', decide_merge(other_branch)[0], 'pending')
    expect('queue on another branch reason', other_branch['group_error'],
           'the merge group is not on the default branch')

    unparsable = read_merge_group(
        merge_arguments(merge_group_head_ref='refs/heads/main'),
        Runner(no_calls))
    expect('unparsable merge group ref is pending', decide_merge(unparsable)[0], 'pending')
    expect('unparsable merge group ref reason', unparsable['group_error'],
           'the merge group ref names no pull request')

    malformed_base = read_merge_group(
        merge_arguments(merge_group_base_ref='main'),
        Runner(no_calls))
    expect('malformed merge group base ref is pending', decide_merge(malformed_base)[0], 'pending')
    expect('malformed merge group base ref reason', malformed_base['group_error'],
           'the merge group base ref is malformed')

    null_queue = json.dumps({'data': {'repository': {
        'defaultBranchRef': {'name': 'main'}, 'mergeQueue': None}}})

    def post_only(arguments):
        if is_post(arguments):
            return '{}'
        raise AssertionError(('unexpected read', arguments))

    for case, arguments in (
        ('queue on another branch', merge_arguments(merge_group_base_ref='refs/heads/other')),
        ('unparsable ref', merge_arguments(merge_group_head_ref='refs/heads/main')),
        ('malformed base ref', merge_arguments(merge_group_base_ref='main')),
    ):
        handler = post_only
        if case == 'queue on another branch':
            handler = merge_runner(lambda count, after, is_after: queue_answer([entry42]),
                                   lambda number, count: approved(number, MG_HEAD))
        code, out, err, runner, sleeps = run_report(arguments, handler)
        expect(f'{case} exit', code, 0)
        expect(f'{case} sleeps never', sleeps, [])
        expect_one_post(f'{case}', runner, 'pending', MG_HEAD)

    def null_queue_handler(arguments):
        if is_post(arguments):
            return '{}'
        if query_of(arguments) == QUEUE_QUERY:
            return null_queue
        raise AssertionError(('unexpected null queue call', arguments))

    code, out, err, runner, sleeps = run_report(merge_arguments(), null_queue_handler)
    expect('null merge queue exit', code, 1)
    expect('null merge queue sleeps', sleeps, [10, 10, 10, 10])
    check('null merge queue prints an error', bool(err), err)
    expect_one_post('null merge queue', runner, 'pending', MG_HEAD)

    failure_state = {'queues': 0}

    def handler_failure_then_success(arguments):
        if is_post(arguments):
            return '{}'
        query = query_of(arguments)
        if query == QUEUE_QUERY:
            failure_state['queues'] += 1
            if failure_state['queues'] == 1:
                raise ReadError('the first merge group read failed')
            return queue_answer([entry42])
        if query == PR_QUERY:
            return approved(int(variable_of(arguments, 'number')), MG_HEAD)
        raise AssertionError(('unexpected retry-after-failure call', arguments))

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), handler_failure_then_success)
    expect('merge group read failure retries exit', code, 0)
    expect('merge group read failure retries sleeps', sleeps, [10])
    expect_one_post('merge group read failure retries', runner, 'success', MG_HEAD)

    # Merge group retries.
    def queue_for_retry_a(count, after, is_after):
        if count == 1:
            return queue_answer([entry41, entry42])
        return queue_answer([entry42])

    def pr_for_retry_a(number, count):
        if number == 41:
            return approved(41, H41)
        return approved(PR, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_retry_a, pr_for_retry_a))
    expect('entry ahead merges between readings exit', code, 0)
    expect('entry ahead merges between readings sleeps', sleeps, [10])
    expect_one_post('entry ahead merges between readings', runner, 'success', MG_HEAD)

    def queue_for_retry_b(count, after, is_after):
        if count <= 2:
            return queue_answer([entry41, entry42])
        return queue_answer([entry42])

    def pr_for_retry_b(number, count):
        if number == 41:
            return pr_answer(number=41, state='MERGED', head=H41, reviews=[])
        return approved(PR, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_retry_b, pr_for_retry_b))
    expect('entry ahead merges before its reading exit', code, 0)
    expect('entry ahead merges before its reading sleeps', sleeps, [10])
    expect_one_post('entry ahead merges before its reading', runner, 'success', MG_HEAD)

    def queue_for_never(count, after, is_after):
        if count % 2 == 1:
            return queue_answer([entry42])
        return queue_answer([entry41, entry42])

    def pr_for_never(number, count):
        if number == 41:
            return approved(41, H41)
        return approved(PR, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_never, pr_for_never))
    expect('never settling merge group exit', code, 0)
    expect('never settling merge group sleeps', sleeps, [10, 10, 10, 10])
    expect_one_post('never settling merge group', runner, 'pending', MG_HEAD)
    check('never settling merge group prints changed',
          'the merge group changed during the reading' in out, out)

    def queue_for_not_in_queue(count, after, is_after):
        if count <= 2:
            return queue_answer([entry(1, PR, OTHER)])
        return queue_answer([entry42])

    def pr_for_simple(number, count):
        return approved(number, MG_HEAD)

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_not_in_queue, pr_for_simple))
    expect('not in queue retry exit', code, 0)
    expect('not in queue retry sleeps', sleeps, [10])
    expect_one_post('not in queue retry', runner, 'success', MG_HEAD)

    def queue_for_other_pr(count, after, is_after):
        if count <= 2:
            return queue_answer([entry(1, 43, MG_HEAD)])
        return queue_answer([entry42])

    code, out, err, runner, sleeps = run_report(
        merge_arguments(), merge_runner(queue_for_other_pr, pr_for_simple))
    expect('other pull request retry exit', code, 0)
    expect('other pull request retry sleeps', sleeps, [10])
    expect_one_post('other pull request retry', runner, 'success', MG_HEAD)

    # Read errors name what could not be read.
    def raises_read_error(case, function, needle=None):
        try:
            function()
        except ReadError as error:
            if needle is not None:
                check(case, needle in str(error), str(error))
            return
        except Exception as error:
            fail(case, f'raised {type(error).__name__}: {error}')
            return
        fail(case, 'did not raise ReadError')

    raises_read_error(
        'read_pr without data.repository names the pull request',
        lambda: read_pr(REPO, PR, Runner(lambda arguments: json.dumps({'data': {}}))),
        f'#{PR}')
    raises_read_error(
        'read_pr without defaultBranchRef names the pull request',
        lambda: read_pr(REPO, PR, Runner(lambda arguments: json.dumps({
            'data': {'repository': {'pullRequest': {}}}}))),
        f'#{PR}')
    raises_read_error(
        'read_pr without pullRequest names the pull request',
        lambda: read_pr(REPO, PR, Runner(lambda arguments: json.dumps({
            'data': {'repository': {'defaultBranchRef': {'name': 'main'}}}}))),
        f'#{PR}')
    raises_read_error(
        'read_pr without headRefOid names the pull request',
        lambda: read_pr(REPO, PR, Runner(lambda arguments: pr_answer(head=''))),
        f'#{PR}')
    raises_read_error(
        'read_queue with a null mergeQueue raises',
        lambda: read_queue(REPO, 'main', Runner(lambda arguments: null_queue)))
    raises_read_error(
        'read_queue with a page and no endCursor raises',
        lambda: read_queue(REPO, 'main', Runner(lambda arguments: queue_answer(
            [entry42], has_next=True, end_cursor=None))))
    raises_read_error(
        'read_queue with an entry missing position raises',
        lambda: read_queue(REPO, 'main', Runner(lambda arguments: json.dumps({
            'data': {'repository': {
                'defaultBranchRef': {'name': 'main'},
                'mergeQueue': {'entries': {
                    'pageInfo': {'hasNextPage': False, 'endCursor': None},
                    'nodes': [{'pullRequest': {'number': PR},
                               'headCommit': {'oid': MG_HEAD}}]}},
            }}}))))
    raises_read_error(
        'read_queue with an entry missing its pull request number raises',
        lambda: read_queue(REPO, 'main', Runner(lambda arguments: json.dumps({
            'data': {'repository': {
                'defaultBranchRef': {'name': 'main'},
                'mergeQueue': {'entries': {
                    'pageInfo': {'hasNextPage': False, 'endCursor': None},
                    'nodes': [{'position': 1, 'pullRequest': None,
                               'headCommit': {'oid': MG_HEAD}}]}},
            }}}))))
    raises_read_error(
        'read_queue with a malformed headCommit raises',
        lambda: read_queue(REPO, 'main', Runner(lambda arguments: json.dumps({
            'data': {'repository': {
                'defaultBranchRef': {'name': 'main'},
                'mergeQueue': {'entries': {
                    'pageInfo': {'hasNextPage': False, 'endCursor': None},
                    'nodes': [{'position': 1, 'pullRequest': {'number': PR},
                               'headCommit': 'not-an-object'}]}},
            }}}))))
    null_head_answer = json.dumps({'data': {'repository': {
        'defaultBranchRef': {'name': 'main'},
        'mergeQueue': {'entries': {
            'pageInfo': {'hasNextPage': False, 'endCursor': None},
            'nodes': [{'position': 1, 'pullRequest': {'number': PR},
                       'headCommit': None}],
        }},
    }}})
    expect('read_queue accepts a null headCommit',
           read_queue(REPO, 'main', Runner(lambda arguments: null_head_answer)),
           ('main', [{'position': 1, 'number': PR, 'head': None}]))

    # The command-line exits.
    def run_main(argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    expect('unsupported event exits 2',
           run_main(['agent_review.py', 'report', '--repository', REPO,
                     '--event', 'push'])[0], 2)
    expect('workflow dispatch without a pull request exits 2',
           run_main(['agent_review.py', 'report', '--repository', REPO,
                     '--event', 'workflow_dispatch'])[0], 2)
    expect('event pull request zero exits 2',
           run_main(['agent_review.py', 'report', '--repository', REPO,
                     '--event', 'pull_request', '--event-pull-request', '0'])[0], 2)
    expect('pull request zero exits 2',
           run_main(['agent_review.py', 'report', '--repository', REPO,
                     '--event', 'workflow_dispatch', '--pull-request', '0'])[0], 2)
    expect('a bad repository exits 2',
           run_main(['agent_review.py', 'report', '--repository', 'not-a-repository',
                     '--event', 'pull_request', '--event-pull-request', '42'])[0], 2)
    expect('a repository of three parts exits 2',
           run_main(['agent_review.py', 'report', '--repository', 'a/b/c',
                     '--event', 'pull_request', '--event-pull-request', '42'])[0], 2)
    for case, arguments in (
        ('unsupported event', pr_arguments(event='push', event_pull_request=0)),
        ('event pull request zero', pr_arguments(event_pull_request=0)),
        ('workflow dispatch zero',
         pr_arguments(event='workflow_dispatch', pull_request=0, event_pull_request=0)),
        ('bad repository', pr_arguments(repository='not-a-repository')),
    ):
        code, out, err, runner, sleeps = run_report(arguments, no_calls)
        expect(f'{case} exits 2', code, 2)
        expect(f'{case} posts none', posts_of(runner), [])

    approved_answer = pr_answer(reviews=[review_node()])
    for case, arguments in (
        ('push with --pull-request',
         pr_arguments(event='push', pull_request=PR, event_pull_request=0, event_head='')),
        ('workflow dispatch with --pull-request',
         pr_arguments(event='workflow_dispatch', pull_request=PR, event_pull_request=0,
                      event_head='')),
        ('fork event with --pull-request',
         pr_arguments(event='pull_request', pull_request=PR, event_pull_request=77,
                      head_from_fork=True)),
    ):
        code, out, err, runner, sleeps = run_report(
            arguments, two_pr_handler(approved_answer, approved_answer))
        expect(f'{case} exit', code, 0)
        expect_one_post(case, runner, 'success', HEAD)
        numbers = {int(variable_of(call, 'number'))
                   for call in runner.calls if query_of(call) == PR_QUERY}
        expect(f'{case} reports on --pull-request', numbers, {PR})

    expect('merge_group_pull_request reads a valid ref',
           merge_group_pull_request(f'refs/heads/gh-readonly-queue/main/pr-42-{MG_HEAD}'), 42)
    expect('merge_group_pull_request refuses a malformed ref',
           merge_group_pull_request('refs/heads/main'), None)
    original_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as empty_directory:
        os.chdir(empty_directory)
        try:
            expect('merge_group_pull_request works from an empty cwd',
                   merge_group_pull_request(
                       f'refs/heads/gh-readonly-queue/main/pr-42-{MG_HEAD}'), 42)
        finally:
            os.chdir(original_cwd)

    # post_status collapses whitespace, cuts to 140 characters and includes a target URL.
    post_runner = Runner(lambda arguments: '')
    post_status(post_runner, REPO, HEAD, 'pending', '  ' + 'word   ' * 50 + '\n',
                'https://example.invalid/run/1')
    post_fields = status_posted(post_runner.calls[0])
    check('post_status collapses whitespace',
          post_fields.get('description', '').startswith('word word'),
          post_fields.get('description', ''))
    expect('post_status cuts the description to 140',
           len(post_fields.get('description', '')), 140)
    expect('post_status includes the target URL', post_fields.get('target_url'),
           'https://example.invalid/run/1')
    post_runner2 = Runner(lambda arguments: '')
    post_status(post_runner2, REPO, HEAD, 'success', 'short', '')
    post_fields2 = status_posted(post_runner2.calls[0])
    check('post_status omits an empty target URL', 'target_url' not in post_fields2,
          str(post_fields2))

    if failures:
        for line in failures:
            print(line, file=sys.stderr)
        return 1
    print('agent_review selftest: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))


