## Stale pull requests

`stale-pull-requests.yml` (provisional name) labels an open pull request `stalled` when nothing has
happened on it for `idle-days`, and posts `message` as a comment each time it does. Any activity
(a push, a comment, a body edit, a label) removes the label at the next run. It acts on pull
requests only, drafts included, never on issues, and never closes anything. A pull request labeled
`needs-architect` or one of `exempt-labels` is skipped, and loses `stalled` at the next run. The
workflow creates the `stalled` label when the repository lacks it.

`actions/stale` alone leaves the label on a pull request whose only update made no issue event, such
as a push (actions/stale#1378, open). The workflow's last step removes the label from a pull request
updated more than a minute after the label went on. `helpers/stale_pull_requests.py` (provisional
name) decides which pull requests lose the label; the step fetches the open pull requests and their
events and the helper reads them, and `script/lint` runs its selftest against
`fixtures/stale-pull-requests/`; the workflow checks it out at its own commit.

Its inputs, all optional: `idle-days` (7; fractions such as `0.5` work), `message` (the comment it
posts), `exempt-labels` (labels that exempt a pull request besides `needs-architect`, separated by
commas or newlines; default none), `operations-per-run` (300) and `dry-run` (false: read and report,
change nothing). Its output `exempt-labels` is the list the run used, joined by commas.

A repository calls it on a schedule, granting `contents: read` (to check the helper out),
`issues: write` and `pull-requests: write`; it passes no secret. The scaffold's caller,
`scaffold/caller-workflows/stale-pull-requests.yml`, runs it every hour and on dispatch. A repository
made from an older scaffold copies that file into `.github/workflows/` with the pin filled in:
Dependabot moves the pins of the callers a repository has and adds no new file.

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

- A pull request waiting in a merge queue is not exempt: `actions/stale` exempts by label,
  milestone, assignee and draft state, not by queue entry. One that waits longer than `idle-days`
  is labeled; the label does not take it out of the queue.
- `actions/stale` keeps its place between runs in an Actions cache entry, and replacing that entry
  needs `actions: write`, which the workflow does not ask for. A run that stops at
  `operations-per-run` (its log says `No more operations left`) leaves a saved place that later
  runs cannot replace, and the pull requests it covered are skipped until the entry is deleted.
  Keep `operations-per-run` above what one run spends; if that line appears, raise it and delete
  the `_state` cache entry (`gh cache delete _state`).
