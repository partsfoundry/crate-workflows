# Changelog

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

- A release refuses an unratified public name before anything is uploaded (#300).
- `proofs.yml`'s `exact-falsification-patches` defaults to true, so a crate takes the exact check
  from the template revision it pins rather than opting in. A crate whose records have already
  drifted turns red at the revision that reaches it, which is the point: the gate catches the
  drift, not a reviewer weeks later. Such a crate adds the one-line exemption
  `exact-falsification-patches: false` to its caller's `with:` block, and deletes that line once
  its records are regenerated with `git diff` (#314).
- `script/lint` pins `ShellCheck` beside `actionlint`. `helpers/install_shellcheck.sh` holds the
  version and checksum, the selftest installs it, and actionlint runs it through `-shellcheck`.
  A host or runner image with a newer ShellCheck then no longer turns the gate red with a finding
  no author caused. Six `grep -q` pipelines in the workflows read their input through a here-string
  instead of a pipe, removing the race ShellCheck 0.12.0 reports (#283).

- `check / mutation-diff` runs on a merge group, and `hold / architect hold` reads the entry's pull
  request there. A group is not a pull request, so `mutation-diff-plan`, the shards and the verdict
  were gated to `pull_request` and reported Skipped on the entry, which a required check counts as
  passed. The base and head now come from `github.event.merge_group` through
  `helpers/mutation-diff-base.sh`, which refuses a checkout that is not the group's merge, so the
  plan and every shard read the tree the queue would land. The hold reads the pull request number
  out of the queue's ref (`gh-readonly-queue/<base>/pr-<N>-<sha>`,
  `helpers/queue-pull-request.sh`) and judges that pull request's labels and body on the group, so
  a `needs-architect` label added while an entry waits holds it (#262).

- `compared_crates check` refuses a `docs/compared-crates.toml` that names no `[[crate]]` and no
  `[[project]]`. An empty list passed, so a section whose honest answer is that no crate peer
  exists left its claim undated, and `weekly / compared crates` had nothing to follow. That section
  records the kernel or project it read as a `[[project]]`, at its revision and read date, which
  dates the claim; `helpers/compared_crates.py` states the rule (#264).

- `register_names` loses its `opcode-names` exemption: an integer constant that is an operation
  code and reads as a size now takes the spelled-out name, with the source's spelling in
  `#[doc(alias)]`, like every other integer constant (#276, ruled 2026-12-15 UTC). The `--exempts`
  option, its parser and `fixtures/register-names-opcode/good` go with it; the bad fixture keeps
  proving that a bare `SIZE` fails, and nife's vendor pin follows in its own pull request.

- `arm.yml` arms a pull request on a branch that requires a merge queue. There GitHub ignores the
  merge method the command carries, and adds the pull request to the queue once its required checks
  pass. The one-method check is therefore not the obstacle the BUGS entry named. #284 was armed at
  04:08 UTC, queued at 04:37 and merged at 04:55. The check still stops a repository that allows
  several methods, and every repository here allows `merge` alone.
  `docs/arming-bot-pull-requests.md` states both (#205).

- `script/apply-settings` sends `security.dependabot_alerts` through
  `PUT repos/{repo}/vulnerability-alerts` and `DELETE repos/{repo}/vulnerability-alerts` instead of
  in the `security_and_analysis` PATCH, which accepts that key with a 200 and then ignores it.
  Without the call a new crate repository kept alerts off, `automated-security-fixes` answered 422,
  and `weekly / settings-drift` stayed red until a person ran the endpoint by hand. `--selftest`
  covers the endpoint in both directions, so folding the toggle back into the PATCH fails
  `script/lint`. The `automated-security-fixes` step follows `dependabot_security_updates` in both
  directions too (#272).

- `merge_group` is now a trigger on every workflow that reports a required check: `selftest.yml`
  here, and `scaffold/caller-workflows/ci.yml`, `proofs.yml` and `hold.yml` (#260). A caller whose
  ruleset carries the merge queue reports its eleven required checks on the entry's merge group,
  so a queued pull request merges instead of waiting for checks that never start. The two check
  workflows name `types: [checks_requested]`; the hold names no type, because it holds the entry
  and reads the entry's pull request from the group's ref. Nothing else changes: the scheduled and
  release workflows gain no trigger, `label.yml` keeps its pull request triggers because no
  ruleset requires it, and a workflow that reports nothing required gains none.

- The release gate produces the mutation run it requires. `mutation.yml` runs on a schedule and a
  dispatch, and no event a merge produces starts it, so a release cut from a merge commit found no
  run there and failed `release.yml`'s gate. Recovering meant dispatching `mutation.yml` by hand and
  dispatching the release a second time (measured 2026-12-15 UTC on a crate's 0.1.0). When the
  tagged commit has no run of `mutation.yml`, the gate now dispatches one on main, polls it for up
  to 80 minutes, and judges that run as it judges one that was already there
  (`helpers/mutation_dispatch.py`). Only a run at this commit counts: every read names the commit
  and every returned run is checked against it. A dispatch is refused when main does not stand at
  the commit, which closes the looseness the failure exposed. The gate names the state of the run
  it dispatched, a red one included, in place of "no run found". The gate job takes
  `actions: write` for the dispatch, which the caller's release job grants
  (`scaffold/caller-workflows/release.yml`, `scaffold-workspace/release.yml`), so a caller adopts
  both together. Its timeout is 95 minutes, and the gate takes its 90-minute budget from the
  default table in `helpers/job_budget.py`, so the 80-minute wait it bounds fits with no budget
  line in any caller's file. A caller raises a job above its default in its own
  `.github/ci-job-budgets`, one line with its reason. A caller with more mutants than an
  80-minute wait covers raises `max-parallel` or `mutants-per-shard`, or re-dispatches the release
  when the run finishes.

- `check / supply-chain` now fails a draft pull request whose body carries no `Blocked on:` line
  naming something. A draft says what has not happened yet; a ready pull request needs no line,
  and a quoted example in a code block does not count. `helpers/draft_blocked_on.py` (provisional
  name) reads the body and the draft state the event carries, never the API, and its selftest
  needs no token ([docs/draft-pull-requests.md](docs/draft-pull-requests.md)).

- `stale-pull-requests.yml` labels a pull request `blocked` beside `stalled`. The blocked shapes are
  the ones that stall a merge candidate while it looks healthy: `mergeable` `CONFLICTING`, `BEHIND`
  while armed, an armed branch with a failing required check, and a draft whose body names no
  blocker. The label comes off at the next run when none holds. `mergeStateStatus`,
  `autoMergeRequest` and the check conclusions come from one GraphQL query over the open pull
  requests. The same `GITHUB_TOKEN` reads it with `contents: read`, `issues: write` and
  `pull-requests: write`, and the one answer serves both labels, so a run makes no second API pass.
  The idle window is now `idle-hours`, one hour by default, because an hour is the working
  definition of a stall. `idle-days` stays an alias at 24 hours a day, so `7` is still 168 hours and
  no caller changes. `blocked-minutes` defaults to 60, the same hour, and `blocked-label` and
  `blocked-dry-run` turn the second sweep off or hold it read-only. The correction step also labels
  and comments on a pull request that `actions/stale` misses. The rules are
  `helpers/stale_pull_requests.py`'s, and `script/lint` runs its selftest over
  `fixtures/stale-pull-requests/`, which gains a case per shape, a case for the label coming off,
  and an idle of 59 minutes beside one of 61.

- A falsification patch is anchored on its content, not its line numbers. Each hunk of a recorded
  patch carries `Region: <hunk> <path> <item> sha256:<digest>`, a digest of the text it replaces,
  written by the new `helpers/falsify.py --record` mode from the source. The check finds the region
  inside the item the line names, and accepts it when that text is intact wherever it sits. It
  refuses it when that text changed, which is the edit a line number cannot see. A patch with no
  `Region:` line is checked exactly as before and warns, so no caller changes anything to take this
  up. `require-falsification-regions` makes the line required when a crate has recorded all of its
  patches (#258).

- `canary-adopt.yml` also runs every 30 minutes, because the adoption pull request it opens falls
  behind when the canary's main moves. A run with no tag derives the tag from the canary's open
  `adopt-v<N>` pull request whose merge state is `BEHIND` (#242). The rule is
  `helpers/canary_recut.py`'s (provisional name), and its selftest runs in `script/lint`. A merge
  state of `UNKNOWN`, which GitHub answers until it has computed mergeability, waits for the next
  run rather than counting as clean. The promise is a re-cut within the cron interval, not
  immediately: GitHub may delay a scheduled run, and the existing concurrency group lets a release
  run go first.

- The `main` ruleset in `settings/repository-settings.json` carries a merge queue, so every crate
  repository takes one at its next `script/apply-settings`. The queue merges with `MERGE`, builds
  up to five entries, merges up to five at once, waits five minutes for a minimum of one entry,
  groups by `HEADGREEN`, and allows 60 minutes for a check to report. A pull request that `main`
  passes while its checks run is built on the current `main` and needs no branch update first, so
  it no longer waits armed and behind. The ruleset call answers `422 Invalid property /rules/4`
  when `min_entries_to_merge_wait_minutes` is missing and names no field; the ruleset's `_readme`
  says so. `apply-settings` already sends a parameterized rule as its `parameters` and
  `check-settings` already compares one, so neither script changes. Text that said a branch must
  be up to date with `main`, or that a crate has no merge queue, is corrected in `README.md`,
  `docs/arming-bot-pull-requests.md`, `docs/testing-a-release.md`, `release-weekly.yml`, `hold.yml`,
  `scaffold/caller-workflows/hold.yml`, `helpers/held-on-rerun.sh` and `helpers/job_budget.py`. No
  helper's behavior changes.

- `refold: v<N>` (provisional name) on a dispatch opens the newest release's changelog fold when it
  has none and `main` does not yet carry it, as the app. A release whose fold did not appear
  dispatches that refold itself on its own token once `releases/latest` names it. The helper that
  decides is `helpers/changelog-pull-request.sh refold-check`, and it skips, naming the marker,
  while the marker still names an older release (#244).

- `recut.yml` (provisional name) is a workflow in this repository only. It runs on every push to
  `main` and on a dispatch, and it lists the open pull requests from a branch a job here can cut
  again. Today that branch is `changelog-v<N>`, cut by `release-weekly.yml` with `refold`. For each
  pull request our app armed and that is behind its base, it dispatches that job. A pull request a
  person armed, or disarmed, is left alone, so a person's commit on it is never overwritten. The
  judgment is `helpers/recut_pull_requests.py` (provisional name), whose selftest `script/lint`
  runs. The dispatch uses `github.token` with `actions: write`, so the app's permissions do not
  change. A selftest job runs the helper in plan mode read-only against this repository (#241).

- `helpers/semver_major.py` drops the location a finding carries before it compares the pull
  request's findings with its merge base's, and now drops `, previously at /path:line` too, the
  form `inherent_associated_pub_const_missing` prints (#229). A major break the base already
  carries no longer reads as new and no longer holds the pull request, and a break the base does
  not carry still holds it. No caller changes anything to take it up.

- `scaffold/caller-workflows/stale-pull-requests.yml` (provisional name) calls
  `stale-pull-requests.yml` every hour and on dispatch (#231). A repository takes it by copying
  the file into `.github/workflows/` with the pin filled in; Dependabot moves the pins of the
  callers a repository has and adds no new file. The canary takes it at the next release. No other
  caller changes.

- The last step of `stale-pull-requests.yml`, which removes `stalled` where actions/stale#1378
  leaves it, asks `helpers/stale_pull_requests.py` (provisional name) which pull requests lose
  the label, and `script/lint` tests that helper against fixtures (#233). The job checks this
  repository out at the workflow's own commit, as `ruled.yml` does, and the caller grants nothing
  new. No caller changes.

- `stale-pull-requests.yml` (provisional name), a new reusable workflow, labels an open pull request
  `stalled` after `idle-days` without activity (default 7) and posts `message`, whose default any
  contributor can read (#230). It skips `needs-architect` and the caller's `exempt-labels`, never
  closes anything and never acts on issues. Its last step removes the label after an update
  `actions/stale` misses, a workaround for actions/stale#1378, which is still open. That rule and
  the exempt list are `helpers/stale_pull_requests.py`'s (provisional name), whose selftest
  `script/lint` runs (#233). The workflow checks that helper out, so a caller grants `contents:
  read` beside `issues: write` and `pull-requests: write`. `dry-run` reads and changes nothing. No
  caller changes. `docs/stale-pull-requests.md` says how to call it.

- `check / standalone` prints one `::notice::` for each dependency `cargo publish` cannot package
  while the crate carries `publish = false`. Each notice names the dependency and says it is held
  until the crate is publishable, so a sibling's first release shows on every pull request instead
  of only at a rehearsal (`helpers/publishable_dependencies.py held`). The step never fails the
  job: the mode answers 0 whatever it finds, and a manifest it cannot read is a notice. A crate
  that may be published prints nothing there, because `release`'s gate lists the same findings
  before its tag (#181).

- `check / supply-chain` requires the release in a trailing comment on every pinned `uses:`
  (`@<SHA> # v<N>`), as this repository's own lint does since v23, and a bare SHA fails with the
  form to write (#222). Each caller takes the comment in its pull request for #223; from then on
  Dependabot moves each SHA and its comment together.

- The scaffold's pull request template opens with an empty `<!-- Blocked on: -->` line and one
  sentence saying when to fill it in. The draft check requires that line, and the template asked
  for nothing of the kind, so a draft author meets the rule where they write the body instead of
  in a document they may never open. Both comments are hidden, so a ready pull request renders
  neither of them.

## v25 (2026-12-14)

- `helpers/falsify.py --check --exact-patches` run on macOS now reports a shifted hunk, because
  Apple's patch prints the offset line only under `--verbose`, which the helper now passes. Hosted
  callers (ubuntu-latest) see no change (#217).
- `release-weekly.yml` takes `refold: v<N>` (provisional name) on a dispatch: it tags nothing and
  cuts that release's changelog pull request again from `main` as the app, so
  `arm-this-repository.yml` arms it again. This repository's own workflow; no caller changes
  (#239).

## v24 (2026-12-14)

- `helpers/ratchet.py` (provisional name) holds each row as a ceiling: a count below its row
  passes, and `bank` lowers the row in the same change or a later one. An exact match failed a
  merge group in which two changes each lowered one row. A row whose count is 0 still fails until
  `bank` drops it, so two changes that together pay a row to 0 fail their group. Bank a fall in
  the change that makes it: one left unbanked can be undone. The change only removes failures, so
  no caller that passes today fails afterwards.
- `helpers/ratchet.py check --base-counts FILE` (provisional name) adds rule 5: with the file, a
  measured count above its count at the base fails, and an absent count at the base is 0, so an
  unbanked fall cannot be undone. The file holds the counts the caller measures on the base tree,
  since the counter stays the caller's. Without the option nothing changes. No workflow changes, so
  no caller changes; a caller takes it up by measuring its base tree and passing the file (#225).
- `helpers/comment_blocks.py` measures block comments (`/* */`, `/** */`, `/*! */`, nested ones
  included) as it measures `//` runs. A block comment joins an adjacent run of its kind, and `////`
  is a plain comment, as in the Rust reference. The helper carries a selftest. No caller holds a
  block over 40 lines under the new measure at its main branch. Callers take the change with their
  next pin bump (#219).

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
