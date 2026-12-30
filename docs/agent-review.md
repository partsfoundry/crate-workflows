## Agent review

`agent-review.yml` (provisional name) posts one commit status with context `agent review`. The
status is `success` or `pending`, never `failure`. The workflow and every name on this page are
provisional until the naming pass. The workflow table is in
[reusable-workflows.md](reusable-workflows.md). The proposal is
[nifeos/agent_workflow#647](https://github.com/nifeos/agent_workflow/issues/647), its step 1 is
[nifeos/agent_workflow#899](https://github.com/nifeos/agent_workflow/issues/899), and the adoption
is [nifeos/agent_workflow#686](https://github.com/nifeos/agent_workflow/issues/686).

A `success` requires all of these conditions. The pull request must be open and its base must be
the repository's default branch. The newest submitted review by the reviewer App must be
`APPROVED` on the head commit. Its submission time must be strictly newer than the last base
change. The same fields must match in two readings made one after the other.

The reviewer App is the Bot whose GraphQL login is `nifeos-reviewer` and whose login in GitHub's
review answers is `nifeos-reviewer[bot]`. A `User` with that login does not count. The reviewer
App's login is fixed to `nifeos-reviewer` in the helper and is not read from a variable, because a
repository variable could override an organization variable. An adopter in another organization
with another App gets `pending`. The helper reads only review state, commit and submission time. It
never reads a review body or comment text.

The last base change is the newest `BASE_REF_CHANGED_EVENT` or
`AUTOMATIC_BASE_CHANGE_SUCCEEDED_EVENT` in the pull request's timeline. A change by a person and a
change by GitHub both count. The query asks for the last item of those two types. It never reads
`totalCount`, because that count includes events of every type.

The job reads the pull request twice. When the state, head, base, newest review or last base
change differs between the readings, the status is `pending`. The reason is `the pull request
changed during the reading`. A push to the base branch alone does not make the status pending.

The job sends a commit status through the GitHub Application Programming Interface (API), not a
check run. An old failed check run would stay beside a new success and keep the pull request
blocked. The context is the commit status `agent review`. It is not the caller's job name.

The caller template `scaffold/caller-workflows/agent-review.yml` runs on pull request events,
review events, merge group checks and a manual dispatch. Its job id is `agent-review`. The
`edited` pull request type runs on every edit, so an automatic base change cannot be skipped.

The workflow takes two inputs. `pull-request` is a number with default 0, and 0 means the pull
request the event names. `dry-run` is a boolean with default false. A dry run prints the decision
and posts nothing.

Concurrency groups runs for one pull request and sets `cancel-in-progress` to false. A fork event
and a dry run each get their own group with the run id. Neither waits behind a reporting run.

On a merge group event the status goes on `merge_group.head_sha`. The job reads the queue of the
event's base branch and finds the entry with that head commit. The entry must name the pull request
in `merge_group.head_ref`, and the branch must be the default branch. The job reads every entry at
or ahead of that entry, then reads each pull request again. Every pull request in the group must
qualify for `success`. When the queue moves during the read, the job waits 10 seconds and reads a
new pair, up to five pairs in all. A failed read in a pair also waits 10 seconds and reads a new
pair, up to five pairs in all. It still posts one status, decided on the last pair. A malformed
ref, a malformed base ref and a non-default base are not retried.

A pull request from a fork cannot post a status from its events with a read-only token. The job
prints that fact and posts nothing. A maintainer starts the caller by hand with `workflow_dispatch`
and the pull request's number. The job then posts on the pull request's head commit. A `success` on
a fork's head stays until the next manual run, so a maintainer starts one after any later review or
base change.

The workflow names no permission of its own and takes the caller's grant. The caller grants
`contents: read`, `pull-requests: read` and `statuses: write`. The job checks out only this
repository's helpers at the workflow commit and runs no code from the pull request. The dry-run
selftest job grants only the two reads, because a dry run posts nothing. A failed read posts a
`pending` status on the commit it knows. For a merge group it posts `pending` only when the last
pair fails.

The status is on the commit. Two open pull requests with one head share it, and the last run wins.
A `success` can therefore show on a pull request into another branch. Require the check on the
default branch only.

This workflow does not judge the quality of a review. It does not make the check required. Step 5
of [nifeos/agent_workflow#686](https://github.com/nifeos/agent_workflow/issues/686) adds it to
rulesets after a report-only week. The status is only as strong as the workflow files on every
branch, so a role that can write code must not be able to change workflow files. Do not rely on the
check for such a role until the guard in
[nifeos/agent_workflow#901](https://github.com/nifeos/agent_workflow/issues/901) is in place. A fork
event posts nothing.
