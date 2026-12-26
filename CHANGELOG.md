# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

Nothing yet.

## v37 (2026-12-26)

- `check / supply-chain` checks the permissions of a caller's `release.yml`. A caller that grants
  less than the pinned release workflow asks for fails its pull request. The failure names the
  file, the job and the missing permission, such as `actions: write`. Before, the release run
  ended in `startup_failure` with no job and no message (#535, partsfoundry/file_allocation_table#98, partsfoundry/generational_table#62, partsfoundry/jh7110_entropy#74, partsfoundry/jh7110_pci_express#32, partsfoundry/memory_address_kinds#25, partsfoundry/pci_configuration_space#86).

- `helpers/repository_settings.py` reads a repository's own `.github/repository-settings.toml` through
  the GitHub API and falls back to its row in `settings/repository-settings.json` when the file is
  absent, refusing a file that disagrees with the row; no script uses the reader yet (#534).

- `docs/weekly-fuzz-run.md` says what fuzz targets and opt-in a crate moved by nife's
  `script/crate-move` arrives with, and that its seeds are committed in `fuzz/seeds/<target>/`
  by hand (#531).

- The label palette names `reproduce` (`cc66ff`) as a second-kind label:
  `script/check-settings` does not report it as unnamed, and a labels-only repair recolors it
  where a repository already has it (#528).

- `helpers/counted_claims.py` reads counted-claim marker names that contain underscores, such as
  `system_calls`, so the gate checks their numbers instead of skipping them (#524).

- `partsfoundry/static_elf` moves to `published-crate` in
  `settings/repository-settings.json`, keeping its `crates-io` environment now that the
  crate publishes through it, and settling the live description and homepage
  `script/check-settings` reported (#516).

- `stale-pull-requests.yml` labels the shapes it called `blocked` with `stuck` by default. Those
  shapes are a conflict, a branch behind or failing while armed, or a draft with no `Blocked on:`
  line. It leaves `blocked`, the shared hold label, alone unless a caller passes it as
  `blocked-label`. A repository that adopts the release removes a leftover `blocked` label by hand
  when no reason remains. `docs/stale-pull-requests.md` states so (#513).

- `check / standalone` gains two error-name rules: a public error type's name ends in `Error`, and
  a public error variant does not open with `Multiple`. A name is kept only by one
  `<path> <name> <reason>` line in `.github/error-name-exemptions`, and an entry that no longer
  breaks the rule fails as stale.

- `helpers/hold-rerun.sh` reruns only the newest hold run on the head when it failed or was
  cancelled, so its reruns of older runs no longer cancel each other where the hold workflow has a
  per-ref concurrency group (#511).

- The label palette names `site-stale` (`e99695`) and `stuck` (`6699cc`) as second-kind
  labels: `script/check-settings` reports neither as unnamed, and a labels-only repair
  recolors each where a repository already has it (#505).

- This repository's selftest runs on a pull request the jobs that its diff touches and runs every
  job in the merge queue. Its required `release` job fails when any selected job did not succeed
  (#500).

- `label_palette` in `settings/repository-settings.json` decides every label's color.
  `script/check-settings` compares colors of both kinds and reports a live label the palette does
  not name. `script/lint` refuses a duplicate or malformed color or a color copy that differs.
  `script/apply-settings <owner>/<name> --labels-only` repairs a repository's labels alone (#495).

- `helpers/kani-setup-retry.sh` refuses a `KANI_SETUP_RETRY_ATTEMPTS` value of more than three
  digits before any setup (#490).

- `helpers/caller_permissions.py` refuses a `label.yml` caller that does not grant
  `pull-requests: write`, which the `label` job needs to add and remove `needs-architect` (#489).

- `check.yml` gains the job `tests (32-bit)`, which runs the crate's tests on
  `i686-unknown-linux-musl`. A crate that supports only 64-bit targets sets `test-32-bit: false`
  with its reason. The job is not a required check, and a red one stops a release (#488).
  The census of the callers ran it over 51 manifests in 47 repositories and refused 14:
  https://github.com/nifeos/caretaker_start_conventions/issues/14,
  https://github.com/nifeos/ext4/issues/36,
  https://github.com/nifeos/file_system_fixture/issues/23,
  https://github.com/nifeos/measured_boot/issues/14,
  https://github.com/nifeos/memory_region_heap/issues/15,
  https://github.com/nifeos/moho_abi/issues/107,
  https://github.com/nifeos/subtree_scope/issues/41,
  https://github.com/nifeos/user_mode_runtime/issues/37,
  https://github.com/partsfoundry/capability_table/issues/54,
  https://github.com/partsfoundry/domain_name_stub_resolver/issues/47,
  https://github.com/partsfoundry/generational_table/issues/60,
  https://github.com/partsfoundry/page_frames/issues/12,
  https://github.com/partsfoundry/rsext4/issues/252,
  https://github.com/partsfoundry/static_elf/issues/66.

- `helpers/cargo-mutants.sh`: when the unmutated baseline fails under the test address-space limit,
  it says that `MUTANTS_TEST_MEMORY_BYTES` raises the limit and 0 turns it off (#487).

- `check / standalone`'s service-model prose check and Markdown link check skip a stranger run report
  (`docs/stranger-test-runs/YYYY-MM-DD.md` at the repository's root or beside a `Cargo.toml`), so a
  report kept unchanged no longer fails the job (#486).
  A repository that vendors `helpers/service_model.py` or `helpers/check_links.py` vendors
  `helpers/stranger_reports.py` beside it.

- `script/settings-census` lists only the repositories that are not archived, and
  `settings/repository-settings.json` drops the rows of `nifeos/capability_manifest_note` and
  `nifeos/domain_name_resolution_contract`, which folded into `nifeos/moho_abi` (#485).

- The release gate reads its mutation judgment again, up to ten readings at the poll interval. It
  reads again when the green mutation run it dispatched has completed while the judge's filtered
  listing lags behind. A lagging listing then no longer refuses a green run the gate dispatched
  (#484).

- This repository's selftest retries the Kani release bundle download in its `falsify-targets` job as
  `proofs.yml` does, so one HTTP 502 from GitHub no longer fails it (#483).

- `release.yml`: the rehearsal of a crate with `publish = false` stands in for an unpublished git
  dependency of either nifeos or partsfoundry, whichever of them calls, where it took only the
  calling repository's own organization. `helpers/unpublished_siblings.py` holds the two owners and
  takes none from its caller, so a crate in a third organization no longer has its own crates stood
  in for. The helper refuses a crate that may be published, which still rehearses with
  `cargo publish --dry-run`. A caller sees this once it moves its pin (#477).

- `scaffold/README-crate.md` names Ubuntu's `time` package beside the `/usr/bin/time -v cargo kani`
  timing command and gives `sudo apt-get update && sudo apt-get install time` to install it (#472).

- `scaffold/CONTRIBUTING.md` states how to enable the optional git hooks, and
  `scaffold/.githooks/commit-msg` asks the `Co-Authored-By:` trailer only of a commit made from
  an agent's shell and exempts a merge commit, so the hook and the contributor guide agree
  (#471).

- A refold dispatch of `release-weekly.yml` may name a commit on `main` with `fragments-commit`,
  and the fold takes corrected `changelog.d/` text from that commit for the shipped fragments.
  Names the commit lacks keep the tag's text, and fragments main added after the tag stay for a
  later release (#469).

- `helpers/kani_shards.py` reads the harness list from the path `cargo kani list` prints, so
  sharded proofs work on Kani 0.68.0, which writes `kani-list.json` beside the manifest, and
  Kani 0.69.0, which writes `<target-dir>/kani/kani-list.json` (#467).

- `scaffold/SECURITY.md`, `scaffold/CONTRIBUTING.md` and `scaffold/docs/stranger-test.md` say what holds
  for a crate with no release and no proofs (#454).

- `arm.yml` judges a bot's pull request again when it is marked ready. The scaffold's `arm` caller
  adds `ready_for_review` to its events. A pull request of our own app is armed then only when the
  app itself marked it ready. On an earlier release `arm.yml` does not check who did, so a caller
  adds the event only together with the pin of this release or a later one (#448).

- `helpers/own-crates.txt` names the partsfoundry library crates it had omitted, so the architect label
  no longer holds a pull request for depending on one of them (#445).

- `scaffold-workspace/weekly.yml` grants `issues: write` on each crate's job, so a red weekly run of a
  repository of several crates can file its issue. A repository made from it adds the job's
  `permissions` block by hand; `helpers/caller_permissions.py` now checks the
  weekly, mutation, hold and label callers (#442).

- The draft check accepts only a visible `Blocked on:` line: a line inside an HTML comment is no
  longer read by `helpers/draft_blocked_on.py`, and the pull request templates, `scaffold/README.md`
  and `docs/draft-pull-requests.md` say so. The stale sweep reads the line through the same helper,
  so a draft whose line is empty or hidden gets the sweep's second label. A crate that copied the pull request
  template earlier takes the new text by hand (#441).

- `proofs.yml` retries the Kani release bundle download of `cargo kani setup` up to three times. It
  retries when the download fails with HTTP 429 or 5xx or a connection error. A single HTTP 502 from
  GitHub then no longer fails a `kani` or `falsify` shard. Any other setup failure still fails at
  once (#433).

- `canary-adopt` adopts a `v<N>` release whose commit is on `main`, and refuses any other tag or a
  run from another branch.

- `settings/repository-settings.json` classifies `nifeos/display-terminal` as a program, with its
  description and its own topics (#476).

- `settings/repository-settings.json` classifies `partsfoundry/glyph_atlas` as an unpublished crate,
  with its description and its own topics, and `helpers/own-crates.txt` lists `glyph_atlas` (#481).

- The template settings and the workflows and helpers that create a label give each label its own
  color, the same in every repository.

- `label.yml` takes its label off only while the pull request has the head and the base branch that the run judged, and that base is the default branch. In the caller's `label.yml`, add `edited` to `types` and `if: github.event.action != 'edited' || github.event.changes.base` to the job, as the scaffold has them, so a pull request whose base branch changes is judged again.

### The labeler judges a pull request in read-only jobs

- `label.yml` judges a pull request in two jobs, `dependency` and `semver`, that hold read permissions only, and holds it when a rule was not judged; the job `label`, which writes the label, checks out no pull request code. A caller changes nothing: its grant and the check `label / label` stay.
- `label.yml` holds a pull request that adds one of our own crates by `path` or `git` with a `version` while `helpers/own-crates.txt` does not list it, and one that tracks a submodule.
- `label.yml` holds a pull request that changes a manifest with a table, a key or a dependency entry that the rule does not read, or one that does not parse. The accepted shapes are `SHAPES` in `helpers/architect-label-rules.py`; `[patch]`, `workspace = true` and a git dependency without `rev` are not among them.
- `label.yml` approves a plain crates.io requirement on one of our own crates only when `helpers/own-crates.txt` marks it `published`. `rsext4` leaves the list.
- `label.yml` holds a pull request that moves a package to another source: from one repository to another, between a `path`, a `git` and crates.io, or to a `git` or `path` entry with a `version` where it had none. Our own crates stay approved as above.

- `release.yml` stops a real publish before its tag when a dependency of ours has no package on crates.io, or one with an owner that `helpers/crates-io-owners.txt` does not name (`helpers/own_dependency_owners.py`). A dependency is ours when it comes by path with a version, or when `helpers/own-crates.txt` names it. A rehearsal warns of the same.

- `stale-pull-requests.yml` takes its caller's grant (`contents: read`, `issues: write`, `pull-requests: write`), and `helpers/caller_permissions.py` checks the scaffold's caller of it. A caller that grants the three changes nothing; one that grants less no longer fails at startup, and its writes are refused. The selftest's dry run grants read only.

- The tags ruleset in `settings/repository-settings.json` covers every tag, so only the release app makes, moves or deletes one. Run `script/apply-settings` on a repository when its pin moves to this release; `script/check-settings` reports the old pattern as drift until then. A repository whose pin is older reports the new pattern as drift instead.

## v36 (2026-12-23)

- The weekly run, the full mutation run and the fuzz watch find their issue by its marker line
  anywhere in the body. They keep any triage text, above the marker, when they rewrite the issue.
  Triage no longer makes them open a second issue or drop its fields (#463).

- `scaffold/README-crate.md` reverses a falsification patch with `patch -R`, which leaves other
  uncommitted changes under `src` in place, where `git checkout -- src` discarded them (#452).

- `check / standalone`'s vocabulary check and spelling step skip `docs/stranger-test-runs/`, so a
  stranger run's report committed unchanged passes both. Every other text file is still read, and
  `helpers/typos_gate.sh` with a file list checks exactly the files it is given (#451).

- The compared-crates weekly run finds a `compared-crates` issue by its marker line anywhere in
  the body. It keeps any triage text, above the marker, when it rewrites the issue. Triage no
  longer makes it open a second issue or stop closing the first (#447).

- `scaffold/docs/stranger-test.md` step 4 files a finding as its own issue only when it gives a
  wrong result, is a security matter or blocks other work, and puts any other finding on the
  repository's cleanup issue. It sends a vulnerability to private reporting, never to a public
  issue, and when the report describes one, records the date now and commits and links the report
  only after the release that fixes it (#446).

- The Work form's Dependencies field, here and in the scaffold, asks for a native dependency on an
  issue, and for a `Blocked-by:` line only when the issue waits on a pull request that closes no
  other issue (#440).

- The labeler's semver rule checks the merge base with the same release type it checked the
  head with, so a version-only bump from `0.2.0` to `0.2.0-pre.1` does not hold a pull request
  for breaks the stable base already carries (#434).

- `scaffold/SECURITY.md` and `scaffold/README-crate.md` claim a proof harness only where the
  crate has one, so a crate adopted with no Kani harness no longer claims proofs it lacks (#432).

- `helpers/coverage-floor.sh` strips a doubled slash from the `SF` paths in lcov's output before it
  matches the root. The per-file floor and its relative exemptions then work on a host whose
  `TMPDIR` ends with a slash, the macOS default (#431).

- This repository's arm caller names every path the weekly fold writes: `CHANGELOG.md`,
  `CHANGELOG-archive.md` and the shipped `changelog.d/` fragments it deletes. A fold is armed
  again without a person (#424).

- `script/check-settings` and `script/apply-settings` escape `%`, `\r` and `\n` as `%25`, `%0D`
  and `%0A` in every `::notice::` line so a multi-line error cannot split the annotation (#420).

- `helpers/falsify.py --record` now appends the reason to its refusal when a candidate does not turn
  its harness or loom model red (#414).

- `script/check-settings` strips a trailing newline from the error in each workflow lookup notice so
  a failed workflow, run or job read keeps its notice on one line (#413).

- A release that adds or tightens a check that can refuse a caller's code censuses every caller
  before it publishes. `helpers/check_census.py` (provisional name) lists every repository whose
  workflows call the check's template workflow, runs the check over each caller's main, and files
  or updates one `triaged` issue per refused caller listing the refused names. Its `--notes-file`
  writes the release-notes links, and `docs/release-path.md` states the step. The ordinals check's
  census covered 45 caller repositories (48 crate manifests) and refused four:
  https://github.com/nifeos/capability_manifest_note/issues/2,
  https://github.com/nifeos/domain_name_resolution_contract/issues/2,
  https://github.com/partsfoundry/designware_ethernet_quality_of_service/issues/62,
  https://github.com/partsfoundry/ethernet_link_state/issues/16. The five callers #405 names and
  nifeos/moho_abi, with the five issues filed when v34 shipped, now pass with their rename issues
  closed: https://github.com/partsfoundry/e1000e_ethernet/issues/92,
  https://github.com/partsfoundry/extensible_host_controller_interface/issues/73,
  https://github.com/partsfoundry/pci_configuration_space/issues/66,
  https://github.com/partsfoundry/static_elf/issues/39,
  https://github.com/partsfoundry/generational_table/issues/58,
  https://github.com/nifeos/moho_abi/issues/91,
  https://github.com/partsfoundry/jh7110_clock_and_reset_devices/issues/22,
  https://github.com/partsfoundry/intrusive_queue/issues/35,
  https://github.com/partsfoundry/designware_mobile_storage/issues/97,
  https://github.com/partsfoundry/jh7110_audio_output/issues/21,
  https://github.com/partsfoundry/jh7110_watchdog/issues/23. (#405)

- `helpers/falsify.py --check` refuses a `falsifications/*.patch` file that no `Falsification:`
  record names, naming the file. A replayable record may name a comma-separated list of patches on
  its one line, each replayed alone and each required to turn its harness red. A record naming the
  same patch twice is refused. A crate whose second patch is named only in prose moves it onto the
  record line before its pin bump (#379).

- `script/check-settings` compares each required status check name with the job names in the
  repository's newest completed run of the workflow that supplies it, and reports a required check
  that no job in that run reports. On a public repository the three Actions reads answered 200 to a
  GitHub App installation token without Actions read (measured 2026-12-20). On a private repository
  an installation token of the same App with the same grant, minted for that repository, answered
  403 `Resource not accessible by integration` to the workflows read, the runs read and the jobs
  endpoint. Measured 2026-12-21; no completed run exists. With that token the comparison does not
  run: the workflows read is refused for every workflow, with one notice each. Neither a public
  repository with a `SETTINGS_TOKEN` (a fine-grained personal access token) without Actions read
  nor a public repository with the weekly job's `github.token` fallback (contents: read) was
  measured. The measuring session held no fine-grained personal access token. An Actions secret's
  value cannot be read. A `github.token` exists only inside a running job. A run read the token
  cannot make prints a notice and skips that workflow for the run.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
