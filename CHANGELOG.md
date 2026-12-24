# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

Changes for the next release are in changelog.d/.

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

## v35 (2026-12-21)

- `helpers/falsify.py --record --weakening` now accepts a unified diff with no `diff --git`
  line, and one whose `+++` line carries a timestamp (#372).

- `helpers/falsify.py --loom --record` replays the loom model under `--cfg loom` and writes the
  patch only when the model turns red; it looked the model up among the Kani harnesses and
  refused every loom model unless `--no-replay` was passed (#371).

- The crate pull request template shows a `## Blocked on` heading and says what the draft check
  wants; a crate that copied the template earlier takes the new text by hand.
- A repository's homepage follows one rule. An entry in the settings file's `own_sites` table is
  used as it stands; otherwise a package on crates.io whose `repository` field names the repository
  takes `https://docs.rs/<package>`; every other repository has the empty homepage.
  `helpers/settings_homepage.py` (provisional name) holds the rule with its selftest,
  `settings/repository-settings.json` declares `basalt` at `https://basalt.nifeos.org`, and
  `script/check-settings` and `script/apply-settings` judge and set the value for every profile
  that judges metadata, including the empty string that clears a wrong docs.rs link.
  `script/settings-census` asks whether a crate-profile row's package name belongs to the
  repository. A first publish does not set the homepage yet;
  [docs/known-limitations.md](docs/known-limitations.md) records why.
- `script/apply-settings` and `script/check-settings` refuse a Cargo workspace of several members
  when no `--member` is passed, naming every member the root `Cargo.toml` declares. A one-member
  workspace and a single-crate repository are not refused, and a glob member is still refused on
  its own.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
