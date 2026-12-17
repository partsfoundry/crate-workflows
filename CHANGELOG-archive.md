# Changelog: released history

Dates are UTC. [CHANGELOG.md](CHANGELOG.md) holds `## Unreleased` and the releases that fit the word cap; a release that would put the file over it moves here.

## v34 (2026-12-17)

- Nineteen generic files move here from nife: fifteen engines and the four shell selftests that
  held them there. `helpers/apt-install.sh` keeps the second Ubuntu mirror and now writes
  `ci-ubuntu-fallback`; `helpers/rustup-retry.sh` retries a toolchain download; and
  `helpers/memory-bounded-runner.sh`, `helpers/memory_fence.py`, `helpers/open-kvm.sh`,
  `helpers/end-descendants.sh` and `helpers/under-each-sh.sh` carry the process and memory bounds.
  `helpers/patch-section-check.sh`, `helpers/base_token_head_check.py`,
  `helpers/workflow_parses.py`, `helpers/workflow_checkout_retry.py` and `helpers/issue_forms.py`
  judge a caller's tree. `helpers/commit-msg-selftest.sh` holds `scaffold/.githooks/commit-msg` to
  its trailer rule. `helpers/clippy_record.py` takes the lint ratchet as `--ratchet`, and
  `helpers/organization_rename.py` takes the organization names as `--old` and `--new`. `script/lint`
  runs every selftest (#619).

- A caller may no longer silence a required check at the call site: `helpers/workflow_shape.py`
  refuses `continue-on-error: true` on a job that calls a reusable workflow and a pipeline into
  `tee` without `shell: bash` or `set -o pipefail`, and `check / supply-chain` runs it over the
  caller's workflows. `script/lint` runs the same rule over the template's workflows and the
  `scaffold/` callers (#619).

- The README and `docs/` state the adopter contract: the pin and tag policy, the caller scaffold,
  the settings `template` block and `owners` entry, the App and secrets, the required checks, the
  label set, the seven-day lag and what the adopter owns. They add a worked example for an
  organization outside partsfoundry and a cross-organization canary runbook (#362).

- `release-weekly.yml` derives the next tag from the highest `v<N>` tag in the repository instead of `releases/latest`, so a tag made without a GitHub release still advances the weekly release. `helpers/newest_tag.py` (provisional name) holds the selection rule and its selftest (#357).

- `helpers/name_block.py` (provisional name) resolves a renamed re-export at its `use` line and a
  macro invocation at the line that emits the name, gives both the exact missing-block findings and
  fixes, and expands its `--selftest` to cover every ratified-mode case the #300 specification
  promised (#352).

- `check / standalone`'s naming step refuses a register accessor whose name gives its width as a
  numeral or a width word: a trait method's `read_dword`, `read_double_word`, `read_word` and
  `read_byte`, and any function's `read32`, `write16` or `read8`, take the type they move
  (`read_u32`, `write_u16`, `read_u8`). A field keeps the specification's word, so `dword` is
  spelled `double_word` and the new `helpers/access_widths.py` judges the accessor instead; its
  name is provisional. The template's own `sample/` passes both checks unchanged
  (partsfoundry/crate-workflows#341).

- A caller grants every permission the workflow it calls names. `helpers/caller_permissions.py`
  reads each job's `permissions:` from the reusable workflow and fails a caller that grants less,
  naming the file and the permission. The release gate dispatches `mutation.yml` and waits for it,
  so a release caller without `actions: write` fails at the first release it cuts, in every caller
  at once; `script/lint` now refuses that caller here instead (#340).

- `check / standalone`'s naming step refuses a name that tells a position or an instance apart by
  ordinal: `first` or `last` immediately before a position noun (`word`, `register`, `argument`,
  `parameter`, `result`, `field`, `operand`, and the width compounds `dword`, `double_word` and
  `double word`), and any ordinal past `first` except `second` immediately after `per`. A name
  whose sense adjacency cannot read takes an exemption line with its reason in the crate's
  `.github/name-exemptions`, and an entry matching no name is reported without failing; the new
  `helpers/ordinals.py` (provisional name) holds ceiling 0 and no baseline
  (partsfoundry/crate-workflows#337).

- `helpers/falsify.py --record --weakening` accepts a move-only weakening whose removed and added
  lines are equal but whose post-image differs from its pre-image, writing its `Region:` line from
  the hunk's pre-image. A hunk whose post-image equals its pre-image still weakens nothing and is
  refused (#336).

- `helpers/falsify.py --record` keeps the stored patch's prose head when the text it is given has
  none of its own, as a bare `git diff -U3` has. The recorder read its patch text as the whole
  patch, so a bare diff recorded a patch that began at `Region:` and dropped the lines that say
  why the weakness is there. The patch still applied and still turned its harness red, so no gate
  caught it. A text that carries a head, or a stored patch with none, records as before, and the
  recorder never invents a head (#335).

- `AGENTS.md` states that a crate whose comparison lives on another page names that page in `comparison-section-file` in `docs/compared-crates.toml`, and that the README is read when the key is absent (#327).

- The changelog fold's prose cap judges the file it is about to write, not the file as it stood. A
  released section that would take `CHANGELOG.md` over the cap, or within 10 per cent of it, moves
  to `CHANGELOG-archive.md`. Sections move oldest first, and the fold stops as soon as the live
  file fits. The fold creates that page at the first crossing and appends to it after that. The top
  of `CHANGELOG.md` links the page, so a reader looking for an old release is told where it is. The
  page is a history, so it carries no word cap. Its sentences are judged as the live file's are,
  and a finding names the file it is in. `apply` prints each file's words before and after, and the
  changelog pull request stages the page it writes. A section is never cut to fit and the cap is
  not raised (#325, ruled 2026-12-15 UTC).

- `check / standalone`'s prose caps step reads a caller's `README*` and `CHANGELOG.md` again, and
  its step name is `prose caps (README, CHANGELOG)` again. `docs/*.md` is read by `script/lint`
  over this repository's own documents, never by the reusable step: a crate's older documentation
  is a per-crate rollout with its own `.github/prose-caps-baseline` rows on
  crate-workflows#332, not a gate sixteen crates take on one pin bump. `--baseline` stays in
  `helpers/prose_caps.py`, a row for a file the run does not read is still left to the run that
  reads it, and every required status check names a job (`check / standalone`), never a step
  (#323).

- The template's own `docs/` is read by the prose gates now. `helpers/prose_caps.py` takes
  `--baseline`, a file of `<path> <cap> <measured> <reason>` rows that holds a finding the tree
  cannot pay yet. A row holds exactly the number it records, so a document that grows fails, and a
  row whose finding is gone fails until it is dropped. `script/lint` reads this repository's
  `README.md`, `CHANGELOG.md` and `docs/` against `.github/prose-caps-baseline`, and its acronym
  and figure gates read `docs/` too. The seven caps this tree cannot pay today are recorded there
  with their reasons. `docs/reusable-workflows.md`'s 58-word sentence is split into three, and
  `docs/ratified-names.md` writes the rustdoc placeholder as `<dir>` rather than `DIR`, which the
  acronym gate read as an unexpanded acronym (#321).

- The template's own identity lives once in `settings/repository-settings.json`: `template.organization`, `template.repository` and `template.repositories_elsewhere` name which organization this template serves and which repositories count as ours, and `app.slug` (with each `owners` entry's slug) names the trusted release Apps. `helpers/organization.py` (provisional name) validates that block and answers `owns` and `app_logins`; `helpers/architect-label-rules.py` takes `--owner`, else `GITHUB_REPOSITORY`, else the setting with a notice, and `helpers/bot_pull_request.py`, `helpers/recut_pull_requests.py` and `helpers/changelog-pull-request.sh` read the trusted logins from it. `arm.yml` reads the logins in the job that disarms after a failure instead of hardcoding them, and `label.yml` passes the running repository's owner. A repository in another organization adopts the template by changing settings only, and a judging owner that differs from `template.organization` prints one notice and is still judged as itself (#312).

- The tooling is written for a Linux host, and says so. `helpers/requires_linux.sh` exits non-zero
  when `uname -s` is not `Linux`, names the container to run instead, and is called first by
  `script/lint`, `script/apply-settings` and `script/check-settings`. The `falsify-macos` selftest
  job is gone: nothing here is proved on a Darwin host, and `AGENTS.md` no longer says a change to
  `helpers/falsify.py` must pass there. `helpers/falsify.py`'s header and its process and `patch`
  comments say Linux rather than POSIX tested against manual pages. A `Dockerfile` at the repository
  root carries the same gates for a host that is not one; it is not part of the standard, no
  workflow builds it, and it is maintained only as far as it is used (#309).

- `helpers/name_census_json.py` (provisional name) lists every name a client can write, from a
  crate's rustdoc JSON: top-level items, public fields, enum variants, a trait's items, and an
  inherent impl's public methods, associated constants and associated types. A method of
  `impl Trait for Type` is skipped, because the trait owns the name. The crate's own name is the
  first row of NAMES, kind `crate`, or `program` for a bin-only crate; every other row is `item`
  with the file, the line and the path a client writes. A missing or malformed artifact, an unknown
  rustdoc format, an artifact from another crate, or one holding no name exits 2. No workflow calls
  it yet; the publish gate of part four does (#300, part three).

- `helpers/name_block.py` (provisional name) reads the `Name:` provenance block that the naming
  grammar puts at a name, and reports every block in a crate that is malformed, doubled, ad hoc, or
  claims more than the one name it sits on. `check` is a report that exits 0 on every finding;
  `list` prints each name in a census file with its state, and `-` when the name has no block. It
  reads the date as form: the state, the date on `ratified`, and a day the calendar has rather than
  one after the run. No workflow calls it yet; the merge-time step and the publish refusal are
  later parts of the same work, and no caller changes (#300, part one).

- `helpers/bot_pull_request.py` reads the merge queue entry beside `auto_merge`, so a pull request
  the queue already holds is no longer judged unarmed. GitHub clears auto-merge when it enqueues a
  pull request. A sweep that read `auto_merge` alone spent one night re-arming eight queued pull
  requests, taking each out of the queue to do it. Its log blamed a permission the workflow did not
  lack. `armed` (auto-merge set) and `queued at position N` (an entry in the queue) are named apart
  in every reason and in the review comment. `decide` never arms a queued pull request, and a
  disarm leaves the queue by `dequeuePullRequest`. The new `state` subcommand reads both states for
  the jobs that act, and the `blocked` rule of `helpers/stale_pull_requests.py` reads
  `mergeQueueEntry` too, so an armed pull request that is also queued is not labeled blocked (#297).

- Every heavy job now takes its minutes from `BUDGET_DEFAULTS` in `helpers/job_budget.py`: falsify,
  drift, msrv, semver, fuzz, publish and mutation-diff at 30, miri and mutation at 60, and gate at
  90. A job the table does not name falls back to 20 minutes. The caller's
  `.github/ci-job-budgets` holds only a raise above its job's default, and the template's file and
  the scaffold's are gone. A crate adopts the release and deletes the raises that now equal their
  defaults in one commit (#274).

- The stale sweep names a starved runner pool: at least one run queued, none in progress, and the
  oldest queued more than twenty minutes. It opens one `starved-pool` issue for the episode, with
  the state and the recovery (keep the change that unblocks, cancel the rest by id, re-run those
  ids once it lands). It leaves the issue alone while the pool stays starved, and comments on and
  closes it once the pool runs again. No pull request label can see this freeze. Each armed pull
  request may be green on an earlier head while the runs they share queue behind the account's
  concurrent-job ceiling. The runs fetch needs no new permission, since `contents: read` already
  reads them (#271).

- `helpers/orphan_modules.py` judges every `.rs` file the checkout tracks against the nearest
  `Cargo.toml` above it that declares a `[package]`, at any depth. A fuzz target under `fuzz/` and a
  tool crate under `tools/widget/` therefore get the verdict a `src/` file already had. A nested
  package keeps being judged on its own manifest. A file under no such manifest is out of scope. The
  run prints one notice for it and states the count in its success line. `--root` names the directory
  judged and read from git. `--src` is refused with exit 2 and the replacement on the line, so no
  caller keeps a rule that judges whatever is on disk. A caller takes the change up with its next pin
  bump. A file the wider judgment reports needs a `mod` declaration or an entry in
  `.github/orphan-modules-exemptions` (#249).

- The release secrets are `SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY` in every workflow that reads
  them (`arm.yml`, `arm-this-repository.yml`, `canary-adopt.yml`, `kani-bump.yml`,
  `release-weekly.yml`, `release.yml`), in the callers the scaffold ships, and in the two documents
  that name them. The names carry no organization, so one workflow text reads whichever
  organization's store it runs in, and each organization defines its own pair. A run that finds
  either name missing fails naming the secret and partsfoundry/crate-workflows#174, and nothing
  falls back to `NIFE_SMELTER_*`: that pair is dead here, and a fallback would let the rename rot
  (partsfoundry/crate-workflows#174).

- `docs/when-a-shared-engine-grows.md` records the test for growing a shared engine and the verdict
  on the seven counterpart rows nifeos/record#619 left open: `helpers/workflow_shape.py` takes the
  swallow rule and runs it over a caller's workflows, `helpers/crate_release.py` becomes a caller of
  the pinned `helpers/standalone.py`, and five helpers stay in nife with their reasons.

- `GPU` is a shared kept acronym: `gpu` joins `[accepted]` in `helpers/naming_words.toml` beside
  `cpu` ("nobody says graphics processing unit in code"), and `"GPU"` joins the allowlist in
  `helpers/prose_acronyms.toml`, so the abbreviations report and the prose acronym gate both accept
  it without a per-crate entry (ruled 2026-12-16 UTC).

- `JPEG` is a shared kept acronym: `jpeg` joins `[accepted]` in `helpers/naming_words.toml` beside
  `gpu` ("nobody says Joint Photographic Experts Group in code; the expansion names the standards
  body, not the format"), and `"JPEG"` joins the allowlist in `helpers/prose_acronyms.toml`, so the
  abbreviations report and the prose acronym gate both accept it without a per-crate entry (ruled
  2026-12-16 UTC).

- The naming rules learn two words and a per-name exemption: `base` joins `[address_qualifiers]`
  in `helpers/naming_words.toml` so the specification's term `base address register` passes the
  address rule, and `exponent` joins `[size_units]` as the field's own word for a size dimension;
  `helpers/register_names.py` reads the caller's `.github/register-name-exemptions`, one
  `<path> <name> <reason>` per line, to accept one exact item, failing on an entry with no reason or
  one that matches no refused name while every other naming check still reads the file
  (partsfoundry/jh7110_pci_express#22).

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
