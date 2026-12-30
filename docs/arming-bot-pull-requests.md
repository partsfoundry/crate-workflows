## Arming bot pull requests

`arm.yml` (provisional name) arms a pull request that one of our bots opened when every change in
it is ours, so that nobody merges it by hand. The caller runs it on `pull_request_target` each time
a pull request opens, reopens, takes a push or is marked ready. A Dependabot run on `pull_request`
gets a read-only token and no secret; `pull_request_target` gets both. The workflow never checks out
the pull request. It reads it through the API with `helpers/bot_pull_request.py`, whose module
documentation states the rules, and only the jobs that act hold the app's key. A repository whose
owner is one of the judging organization's own organizations (`CRATE_WORKFLOWS_OWN_ORGANIZATIONS`,
documented in [docs/organization-variables.md](organization-variables.md)) is ours, as are the
template repository and `repositories_elsewhere`.

| the verdict | what the workflow does |
|---|---|
| `arm` | arms the pull request at the commit it judged, with the repository's one allowed merge method |
| `review` | disarms it, adds `dependency-review`, and keeps one comment that lists the findings |
| `leave` | disarms a pull request from Dependabot or our app, and leaves anyone else's alone |

The required checks still gate the merge. A push sent by anyone but the pull request's own bot is
never armed: Dependabot's becomes a review, and our app's is left. A reopen, or a mark as ready, may
follow a push that an earlier run declined. Our app's pull request is therefore armed on either only
when the app itself did it, and Dependabot's is judged again by its signed commits. A pull request
with `dependency-review` (provisional name) on is never armed here, and is disarmed at each push;
the dependency review arms it again, or a person does. A run that fails or is cancelled disarms a
pull request from Dependabot or our app.

The `main` ruleset carries a merge queue, so a pull request that falls behind `main` while its
checks run waits armed and joins the queue without an update: the queue builds each entry on the
current `main`. The queue merges an entry without a fresh mutation verdict: `check / mutation-diff`
reports Skipped on the group, because the plan, the shards and the verdict are gated to
`pull_request`. The architect hold passes on an entry too, because a group carries no pull request
to read, and #262 tracks both. The refold dispatch (`release-weekly.yml` with `refold: v<N>`) cuts a
release's changelog pull request again from `main` as our app, and is no longer needed to bring a
branch up to date. A dispatch also opens the fold when the newest release has none; a release whose
fold did not appear dispatches that refold itself once the marker catches up, and a dispatch that
says the marker has not caught up is dispatched again later. Never update a branch from the GitHub
page: that adds a person's commit, and the pull request is disarmed.

Two states are read, and they are named apart. Armed is auto-merge set. Queued is an entry in the
base branch's merge queue, at a position. GitHub clears auto-merge when it enqueues a pull request,
so a read of `auto_merge` alone calls every queued pull request unarmed, and a sweep that trusts it
arms what the queue already holds: arming a queued pull request takes it out of the queue first.
`arm.yml` asks for `mergeQueueEntry { position state }` beside the pull request, `decide` judges
both, and `helpers/bot_pull_request.py state` answers `armed`, `queued` or `unarmed` for the jobs
that act, with the position. A queued pull request is never armed again, whatever the verdict. A
disarm names the state it found, and a queued entry leaves the queue through `dequeuePullRequest`;
`--disable-auto` has nothing to turn off there. The review comment says what the pull request was
when it was judged for the same reason.

Inputs: `bot-paths`, the paths our app may change, one pattern a line (the scaffold's caller names
`CHANGELOG.md` and `.github/workflows/*.yml`); `dry-run` and `pull-request`, which judge the named
pull request and change nothing, as the selftest does; `withhold` (provisional name, default false),
which, when a caller passes `withhold: true` and the verdict is `arm`, makes `decide` withhold
arming: it returns `disarm` when the pull request is armed or queued and `none` otherwise, adds no
label and no comment, and leaves the verdict `arm`; and `environment` (provisional name, default
empty), which, when given, makes the `act` and `disarm-after-failure` jobs use that environment and
read `AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY` from it, where the caller also passes these two
`workflow_call` secrets by name from that environment, never `secrets: inherit` and never
`SMELTER_PRIVATE_KEY`. The caller sets the concurrency group, so
that two pushes are judged one at a time (`scaffold/caller-workflows/arm.yml` does). Run
`script/apply-settings` on a repository before it takes the caller: it creates the label, and
without it a review fails naming the label.

This repository's own caller, `.github/workflows/arm-this-repository.yml`, names the paths the
weekly fold writes: `CHANGELOG.md`, `CHANGELOG-archive.md`, and the fragments it deletes,
`changelog.d/[1-9]*.md` and `changelog.d/+*.md`. A pattern is matched one path segment at a
time, so `*` and a `[...]` class never cross a `/`, and `changelog.d/README.md` is outside the
list. A fold that reaches any other path is left for a person.

## BUGS

- `arm.yml` arms only when the repository allows exactly one merge method. On a branch that requires
  a merge queue the method is the queue's: GitHub ignores the one the command carries and adds the
  pull request to the queue once its required checks pass, so the arm works there (measured on #284:
  auto-merge enabled at 04:08 UTC, added to the queue at 04:37, merged at 04:55). A repository that
  allowed several methods and required a queue would stop at the method check although the queue
  would take the pull request; every repository here allows `merge` alone.
- An arm outlives a push by anyone with write access. Between that push and the arm run that judges
  it, the pull request stays armed, and the required checks, which run again on every push, hold
  the merge.
- A person who marks a bot's draft ready and arms it at once can find it disarmed: the run that the
  mark starts judges it, and disarms what it does not arm. Arm it after that run ends.
- When a run fails or is cancelled, it disarms a pull request from Dependabot or our app. If that
  disarm also fails (the app's secrets are missing), the pull request stays armed until the next
  push or a rerun judges it.
- Our app's commits are unsigned, so `arm.yml` trusts our app's pull request only through the
  sender of the event it judges. If the app reopened its pull request or marked it ready after a
  person pushed to it, that act would count as the app's; no workflow here does either. The trust
  holds because every app job force-pushes its branch from main. An app job that pushes on top of a
  branch must sign its commits first.
- Whether a pull request that our app armed merges on its own is not yet shown: the queue, not a
  branch update, now decides when it goes in, and the extra approval for unattributed changes still
  holds the merge. #238, this repository's v24 changelog pull request, was armed and fell behind
  before its checks finished, and merged only after a person armed it again; the queue removes that
  particular wait, since it builds the entry on the current `main`. A push to `main` also re-cuts an
  armed app pull request that is behind (`recut.yml`, `helpers/recut_pull_requests.py`), so a person
  no longer dispatches the refold. The canary's adoption pull request has its own re-cut
  (`canary-adopt.yml`, `helpers/canary_recut.py`); Dependabot's (#243) still has no such step. The
  re-cut names no `fragments-commit`. For a fold that used one, the dispatched refold refuses and
  changes nothing, and a person dispatches it again with the commit.
- The selftest's dry runs judge and decide but change nothing, so the jobs that arm, label and
  comment run only on a real pull request.
- The `environment` form is not shown live until nifeos/nife#5539's first run.
