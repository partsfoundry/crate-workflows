## Stale pull requests

`stale-pull-requests.yml` (provisional name) labels an open pull request `stalled` when nothing has
happened on it for `idle-hours`, three hours by default, and posts `message` as a comment each time
it does. Any activity by anybody but the sweep removes the label at the next run. Activity is a push
(the head commit's `committedDate`), a comment, a body or title edit, a review, any issue event, or
another update not made by the sweep. The sweep's own labels and comment do not count. A named wait
on an open item also suppresses the label: a visible `Blocked on:` or `Blocked-by:` line, a visible
`WAITING` line in the body, or the last visible `WAITING` line of the newest comment that carries
one. A reference to an item that is closed or merged is not open, and a reference to the pull request
itself is ignored. It acts on pull requests only, drafts included, never on issues, and closes
nothing but the one tracking issue the starved pool opens. A pull request labeled `needs-architect`
or one of `exempt-labels` is skipped, and loses `stalled` at the next run. The workflow creates the
`stalled` label when the repository lacks it.

`helpers/stale_pull_requests.py` (provisional name) is the only writer of `stalled` and its comment.
It decides which pull requests change. The workflow fetches the open pull requests, their events and
their comments, and the item states their wait lines name, and the helper reads them. `script/lint`
runs its selftest against `fixtures/stale-pull-requests/`; the workflow checks it out at its own
commit.

## The stuck label

Both labels stay and both are about silence. `stalled` marks any open pull request that has stood
still for the window. `stuck` marks one that has also stood still for the window and has a shape
that stalls a merge. A pull request gets `stuck` when it is silent, has no open named wait, and one
of these holds:

- `mergeable` is `CONFLICTING`;
- `mergeStateStatus` is `BEHIND` and auto-merge is set, with no merge queue entry;
- `mergeStateStatus` is `BLOCKED`, auto-merge is set, it has no merge queue entry, and a required
  check failed.

The window is shared: `blocked-minutes` is removed and both labels use `idle-hours`. No draft shape
remains. The label comes off when it carries the label and an open named wait appears, when it has
no shape, or when it has a shape but is not silent. `stuck` ignores `needs-architect` and
`exempt-labels`: a conflict is a fact whatever ruling waits. No comment is posted for it; the run's
log carries the shape and its window.

In crate repositories `blocked` is the shared hold label (`README.md`, "The label set"), so the
sweep leaves it alone unless a caller passes it as `blocked-label`. A repository whose pin moved
from v36 or earlier may still carry `blocked` where the sweep put it. After the pin moves, read each
open pull request carrying `blocked` and take the label off by hand when no reason remains:
`gh pr edit <number> --remove-label blocked`. Keep it, with a comment saying why, when a comment
or the body still gives a reason, such as an open ask or a `Blocked on:` line.

A pull request in the base branch's merge queue loses the label with the queue position named. A
conflict still counts beside a queue entry. GitHub clears auto-merge when it enqueues a pull
request, so the rules read `mergeQueueEntry { position state }` beside `autoMergeRequest`.

`mergeStateStatus`, `autoMergeRequest`, `mergeQueueEntry`, the reviews and the check conclusions are
not in the REST pull request list, so the workflow asks one GraphQL query instead:
`repository.pullRequests(states: OPEN, first: 100, after: $endCursor)` over `mergeable`,
`mergeStateStatus`, `autoMergeRequest { enabledAt }`, `mergeQueueEntry { position state }`, `body`,
`labels`, `updatedAt`, `lastEditedAt`, `reviews(last: 20) { nodes { submittedAt } }` and the head
commit's `committedDate` and `statusCheckRollup.contexts` (`... on CheckRun { name conclusion
completedAt }` and `... on StatusContext { context state createdAt }`). It needs no new token and no
new permission: `contents: read`, `issues: write` and `pull-requests: write` still cover every call.
The workflow fetches events and comments for every open pull request, not only those carrying
`stalled`. It then runs the helper's `waits` subcommand and reads each named item with the owner and
repository of the reference. A state of `open` records `open`, `closed` records `closed`, an
`HTTP 404` records `closed`, and any other failure records `unknown`.

Its inputs, all optional: `idle-hours` (3; fractions such as `0.5` work), `idle-days` (0, the
compatibility alias: a value above zero wins and converts at 24 hours a day, so `7` is 168 hours),
`message` (the comment it posts), `exempt-labels` (labels that exempt a pull request besides
`needs-architect`, separated by commas or newlines; default none), `operations-per-run` (300,
accepted and unused), `dry-run` (false: read and report, change nothing about `stalled` or the
starved pool), `blocked-label` (`stuck`; an empty value turns the second sweep off) and
`blocked-dry-run` (false: read and report, change nothing about `stuck`). Its output `exempt-labels`
is the list the run used, joined by commas.

## The starved pool

A runner pool can starve a whole repository at once: every queued job sits `queued` with none in
progress, so no pull request moves whatever its head says. Measured 2026-12-15 UTC, eleven armed
pull requests in this repository were each green on an earlier head while `main` stood still for
half an hour and every repository's queue held zero jobs in progress; GitHub reported operational
and there are no self-hosted runners, so the constraint was the account's concurrent-job ceiling.
None of the three shapes fires on that, because the freeze is a property of the fleet and not of one
pull request.

The workflow reads the repository's newest hundred runs with
`gh api repos/<owner>/<repo>/actions/runs?per_page=100`, on the same `GITHUB_TOKEN` as the rest of
the job: `contents: read` already reads runs, as `release-weekly.yml`'s gate does, and
`issues: write` opens and closes the issue. Runs answer newest first, so one page holds every queued
or in-progress run. The sweep's own run is in progress while it reads, so the step passes
`github.run_id` and the rule leaves that run out; without it every run would see a pool that is
running and no starvation would ever be named.

The pool is starved when at least one run is `queued`, no run is `in_progress`, and the oldest
queued run has waited more than twenty minutes. A queued run holds no runner, so nothing moves
until one is free. One tracking issue records one episode: labeled `starved-pool` (provisional),
with the marker `<!-- starved-pool -->` on its body's first line, opened with the state (how many
runs are queued, how long the oldest has waited) and the recovery (keep the change that unblocks,
cancel the rest by id, re-run those ids once it lands), and a row per queued run. While it is open
the sweep leaves it alone, so an hourly schedule does not post an hourly comment; once the pool
runs again it posts one comment naming what runs and closes the issue. The finding takes no input
of its own: twenty minutes is the rule, and `dry-run` turns its writes off, as it does for
`stalled`.

A repository calls it on a schedule, granting `contents: read` (to check the helper out),
`issues: write` and `pull-requests: write`; it passes no secret. The job takes that
grant as it is, so a caller that grants less gets a sweep whose writes are refused; a dry run needs
read only. The scaffold's caller, `scaffold/caller-workflows/stale-pull-requests.yml`, runs it every
hour and on dispatch, and passes neither window, so it takes three hours. It names no
`blocked-label`, so it takes `stuck`. A repository that moves its pin from v36 or earlier gets
`stuck` with no caller edit. A repository made from an older scaffold copies that file into
`.github/workflows/` with the pin filled in: Dependabot moves the pins of the callers a repository
has and adds no new file.

```yaml
name: stale pull requests

on:
  schedule:
    - cron: '17 * * * *'
  workflow_dispatch:

permissions: {}

jobs:
  stale:
    uses: partsfoundry/crate-workflows/.github/workflows/stale-pull-requests.yml@<release SHA> # <release tag>
    permissions:
      contents: read
      issues: write
      pull-requests: write
```

## BUGS

- The pool finding reads the newest hundred runs of this repository only, and only a run whose
  status is `queued` counts while a run that started is `in_progress`. A run GitHub holds behind a
  concurrency group is not counted as queued, which is right: it waits on another run of its own
  workflow, not on a runner. The concurrent-job ceiling is the account's, so a pool starved by
  another repository's runs shows here only while a run of this repository is queued, and every
  repository opens its own issue for the same freeze.
- A pull request waiting in a merge queue is not exempt from stalled: one with no activity for the
  window is labeled, and the label does not take it out of the queue.
- A body edit or push is read from `lastEditedAt` and the head commit's `committedDate`, so an
  older commit pushed again dates from its commit date. A reference that GitHub answers with
  `HTTP 404` counts as closed, while another read failure holds the label.
