- `helpers/bot_pull_request.py` reads the merge queue entry beside `auto_merge`, so a pull request
  the queue already holds is no longer judged unarmed. GitHub clears auto-merge when it enqueues a
  pull request, and a sweep that read `auto_merge` alone spent one night re-arming eight queued
  pull requests, taking each out of the queue to do it, while its log blamed a permission the
  workflow did not lack. `armed` (auto-merge set) and `queued at position N` (an entry in the
  queue) are named apart in every reason and in the review comment, `decide` never arms a queued
  pull request, and a disarm leaves the queue by `dequeuePullRequest`. The new `state` subcommand
  reads both states for the jobs that act, and the `blocked` rule of
  `helpers/stale_pull_requests.py` reads `mergeQueueEntry` too, so an armed pull request that is
  also queued is not labeled blocked (#297).
