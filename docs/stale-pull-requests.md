## Stale pull requests

`stale-pull-requests.yml` (provisional name) labels an open pull request `stalled` when nothing has
happened on it for `idle-hours`, one hour by default, and posts `message` as a comment each time it
does. An hour is the working definition of a stall: a pull request that has sat an hour with no
push, comment, body edit or label is the case this workflow exists for. A caller that wants a
fraction or several hours asks for it. Any activity removes the label at the next run. It acts on
pull requests only, drafts included, never on issues, and closes nothing but the one tracking issue
the starved pool opens. A pull request labeled `needs-architect` or one of `exempt-labels` is
skipped, and loses `stalled` at the next run. The workflow creates the `stalled` label when the
repository lacks it.

`actions/stale` alone leaves the label on a pull request whose only update made no issue event, such
as a push (actions/stale#1378, open), and its saved state can skip an idle pull request for good.
The step after it corrects both directions. A pull request updated more than a minute after the
label went on loses it, and one idle past the window with no label gains it and the comment.
`helpers/stale_pull_requests.py` (provisional name) decides which pull requests change; the step
fetches the open pull requests and their events and the helper reads them, and `script/lint` runs
its selftest against `fixtures/stale-pull-requests/`; the workflow checks it out at its own commit.

## The stuck label

`stalled` sees silence, and a pull request that is pushed to hourly is never silent. The second
label, `stuck` by default, names the shapes that stall a merge candidate while it looks healthy. A
pull request gets it when any of these holds:

- `mergeable` is `CONFLICTING`: the branch conflicts with its base, and nothing else says so.
- `mergeStateStatus` is `BEHIND` and auto-merge is set, for `blocked-minutes`: it waits on a rule
  or a queue that will never fire.
- auto-merge is set and a required check fails, for `blocked-minutes`: GitHub reports the merge
  state `BLOCKED` when a required check fails or a required review is missing, and the sweep counts
  only the case where a failed check dates the wait. A failed check under any other merge state is
  not required and does not count.
- it is a draft whose body carries no visible `Blocked on:` line with words after the colon: it is
  invisible to auto-merge until someone names the blocker.

The label comes off at the next run when none of the four holds, and a pull request may carry both
labels. The second label ignores `needs-architect` and `exempt-labels`: a conflict is a fact
whatever ruling waits. No comment is posted for it; the run's log carries the shape and its window.

In crate repositories `blocked` is the shared hold label (`README.md`, "The label set"), so the
sweep leaves it alone unless a caller passes it as `blocked-label`. A repository whose pin moved
from v36 or earlier may still carry `blocked` where the sweep put it. After the pin moves, read each
open pull request carrying `blocked` and take the label off by hand when no reason remains:
`gh pr edit <number> --remove-label blocked`. Keep it, with a comment saying why, when a comment
or the body still gives a reason, such as an open ask or a `Blocked on:` line.

A pull request in the base branch's merge queue is not blocked by either auto-merge shape. GitHub
clears auto-merge when it enqueues one, so the two are separate states: armed is auto-merge set,
queued is an entry in the queue at a position, and a pull request can read as unarmed while the
queue is already working it. The rules read `mergeQueueEntry { position state }` beside
`autoMergeRequest` for that reason, and a queued pull request that carried `stuck` loses it with
the position named. An armed pull request that also has a queue entry is not waiting on a rule that
will never fire, because the queue merges it.

`mergeStateStatus`, `autoMergeRequest`, `mergeQueueEntry` and the check conclusions are not in the
REST pull request list, so the workflow asks one GraphQL query instead:
`repository.pullRequests(states: OPEN, first: 100, after: $endCursor)` over `mergeable`,
`mergeStateStatus`, `autoMergeRequest { enabledAt }`, `mergeQueueEntry { position state }`,
`isDraft`, `body`, `labels`, `updatedAt` and the head commit's
`statusCheckRollup.contexts` (`... on CheckRun { name conclusion completedAt }` and `... on
StatusContext { context state createdAt }`). It needs no new token and no new permission:
`contents: read`, `issues: write` and `pull-requests: write` still cover every call. The one answer
serves both labels, and events are read only for pull requests carrying `stalled`.

Its inputs, all optional: `idle-hours` (1; fractions such as `0.5` work), `idle-days` (0, the
compatibility alias: a value above zero wins and converts at 24 hours a day, so `7` is 168 hours),
`message` (the comment it posts), `exempt-labels` (labels that exempt a pull request besides
`needs-architect`, separated by commas or newlines; default none), `operations-per-run` (300),
`dry-run` (false: read and report, change nothing about `stalled` or the starved pool),
`blocked-label` (`stuck`; an empty value turns the second sweep off), `blocked-minutes` (60, the
hour the idle window also uses) and `blocked-dry-run` (false: read and report, change nothing about
`stuck`). Its output `exempt-labels` is the list the run used, joined by commas.

## The starved pool

A runner pool can starve a whole repository at once: every queued job sits `queued` with none in
progress, so no pull request moves whatever its head says. Measured 2026-12-15 UTC, eleven armed
pull requests in this repository were each green on an earlier head while `main` stood still for
half an hour and every repository's queue held zero jobs in progress; GitHub reported operational
and there are no self-hosted runners, so the constraint was the account's concurrent-job ceiling.
None of the four shapes fires on that, because the freeze is a property of the fleet and not of one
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
hour and on dispatch, and passes neither window, so it takes the hour. It names no `blocked-label`,
so it takes `stuck`. A repository that moves its pin from v36 or earlier gets `stuck` with no caller
edit. A repository made from an older scaffold copies that file into `.github/workflows/` with the
pin filled in: Dependabot moves the pins of the callers a repository has and adds no new file.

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
- A pull request waiting in a merge queue is not exempt: `actions/stale` exempts by label,
  milestone, assignee and draft state, not by queue entry. One that waits longer than the idle
  window is labeled; the label does not take it out of the queue.
- `actions/stale` keeps its place between runs in an Actions cache entry, and replacing that entry
  needs `actions: write`, which the workflow does not ask for. A run that stops at
  `operations-per-run` (its log says `No more operations left`) leaves a saved place that later
  runs cannot replace, and the pull requests it covered are skipped until the entry is deleted.
  The correction step labels an idle pull request that the saved place skipped, so the label still
  appears, but the comment and the action's own bookkeeping do not. Keep `operations-per-run` above
  what one run spends; if that line appears, raise it and delete the `_state` cache entry
  (`gh cache delete _state`).
