# Changelog: v17 and earlier

Dates are UTC. Later releases are in [CHANGELOG.md](CHANGELOG.md).

## v19 (2026-12-13)

- `check` takes `mutation-diff-most-shards` (default 8, the figure that was fixed before): the most
  jobs `mutation-diff` splits a diff's mutants over. A large diff over 8 shards of
  `mutation-diff-mutants-per-shard` mutants gets shares above that figure and can pass the
  20-minute cap; a caller with slow mutants raises the ceiling (at most 256) and the shard count
  follows the mutant count. Callers that set nothing change nothing.
- `scaffold/.gitignore` ignores `/scratchpad/`, a lane's notes and drafts beside its worktree, and
  `helpers/tracked_litter.sh` refuses a tracked file under a directory named `scratchpad`, whether or
  not the repository ignores it. A crate repository holds its own copy of `.gitignore`, so each one
  adds the `/scratchpad/` rule itself.
- `unit` joins `[address_qualifiers]`, so a unit address (`child_unit_address`, the Devicetree
  Specification's term for an address in the parent bus's address space) passes the address rule.
- The scaffold no longer requires a pull request to say that an agent wrote it. `CONTRIBUTING.md` says
  contributors may use any tools and that saying which is up to the author, and the pull request
  template drops the disclosure line. A crate repository holds its own copy of both files, so each
  one carries the same edit.

## v18 (2026-12-12)

- The weekly fuzz job accepts an opt-in from a crate whose every `unsafe` is an `unsafe fn` or
  lies inside the body of one, while no Rust file under `fuzz/` holds `unsafe`. Safe code enters
  such a body only through an `unsafe` block, so the targets run safe code alone and a crash input
  is a panic or a hang. A raw-pointer constructor beside a slice parser no longer keeps the parser
  from its weekly run. `helpers/unsafe_scan.py` gains `--unsafe-fn-only` (provisional name), which
  `fuzz-weekly.sh` passes; without it the scan is as strict as before.
- `prose_caps.py` skips a line of badges, so the badge row under a README's title no longer joins the
  first sentence below it. Adding the crates.io and docs.rs badges after a first publish could push
  a first sentence at the 40-word cap over it.
- The weekly release closes any older changelog fold pull request that is still open when it opens
  the new fold, and deletes its branch, so a fold the next one supersedes is not left conflicting.
- The falsification form check also refuses, or warns of, a patch that applies only at a shifted
  line number or with fuzz. Such a patch drifted from the source it was cut against. `git apply`
  accepts both, so it passed; one applied 147 lines away. The check runs
  `patch --dry-run --fuzz=0`. It names the patch and the hunk and tells the author to regenerate
  it with `git diff`. `proofs.yml` gains the input `exact-falsification-patches`, false by default:
  a drifted patch prints a warning annotation and the job still passes. Set it true after
  regenerating the patches, and the finding fails the form check and the loom replay. A later
  release flips the default. Most crate repositories carry drifted patches today; regenerate
  first.
- The comparison check accepts the README's link to `docs/compared-crates.toml` in its absolute
  form: `https://github.com/<org>/<repo>/blob/<ref>/docs/compared-crates.toml`, and the scaffold
  README says to use it with `main`. A relative link is dead on docs.rs and crates.io. The relative
  form still passes, and an absolute link to anywhere else is a finding.

## v17 (2026-12-08)

- The architect label no longer holds a dependency on one of our own crates. A git dependency on a
  `partsfoundry` repository or on `nifeos/moho_abi` passes, and so does a plain crates.io
  requirement for a package named in `helpers/own-crates.txt`, the one list of our crates' names.
  A third-party crate, and a name that only resembles ours (`moho_abi2`, `partsfoundry-fork`),
  still holds. A change of source on a package already in the graph was never new and still is not.
- A mutation entry of `.github/mutants-exempts` may end its mutation with `(N mutants)`, N of 2 or
  more: `src/lib.rs: replace | with ^ in Flags::bits (2 mutants) # <reason>`. It covers exactly N
  survivors with that mutation in that function, wherever they move. More survivors than N fail as
  ambiguous; fewer fail the full run as stale (the changed-lines run cannot count them all). A
  count, not an occurrence index, because an index is an order: a reason given for the first
  occurrence would pass to another without a word when an edit to the function reorders them. Under
  `mutants-exempts-listed.sh` an entry now passes when cargo-mutants lists at least as many mutants
  as it counts, since the caught ones are listed too; until now one with two listed was refused.
- Each `<file>:<line>` entry prints a warning in the job log of every run that reads the file, and
  is still judged as before. `helpers/mutants_exempts_convert.py` rewrites them by mutation:
  `python3 <template checkout>/helpers/mutants_exempts_convert.py --mutate Cargo.toml
  .github/mutants-exempts`, from the repository root, runs cargo-mutants over the exempted lines and
  rewrites the file in place; given a full run's downloaded `mutants.out` shards instead of
  `--mutate`, it reads those. An entry it cannot rewrite is kept and named, with exit 1.
- An entry pasted with cargo-mutants' `:line:column` after the file, or naming one mutation twice,
  is refused with the fix, where until now the first read as an entry for a file that does not exist.

## v15 (2026-12-07)

- An entry of `.github/mutants-exempts` may name the mutation instead of the line:
  `src/lib.rs: replace | with ^ in ControlLines::to_bits # <reason>`, the text cargo-mutants prints
  past `file:line:column: `. It is matched on the file and that text, so a line added above the mutant
  no longer fails the full run. Such an entry must match exactly one survivor (and, under
  `mutants-exempts-listed.sh`, exactly one listed mutant); one that matches two is refused as
  ambiguous, and those are exempted by line. Every `file:line` entry works as before, so no caller
  has to change; the scaffold's comment now shows the new form first. The `--findings` file gains
  `ambiguous`, which the mutation issue lists.
- The acronym gate accepts an acronym joined by a hyphen to the word before it as part of that word:
  `Alternative Routing-ID Interpretation (ARI)` is expanded. `Routing ID` without the hyphen still
  gives both letters, and every other expansion is judged as before.
- The spelled-out check refuses `identifier`, `identifiers` and `identification` in a name and asks
  for `id` or `ids`, except in the name of a test or a proof harness (`#[test]`, `#[kani::proof]`),
  a sentence only its own file reads (`[spelled_out_not_in_tests]` in `helpers/naming_words.toml`).
  A name that mirrors a specification keeps its spelling in the kept form, as before. `asid`,
  `asids` and `gpt` now name `address_space_id`, `address_space_ids` and
  `globally_unique_id_partition_table`. A crate with such a name outside a test or proof turns red
  on this release until it renames it.
- The lag grace counts 7 days from the oldest release a pin lacks, however many releases it lacks. A
  pin more than one release behind no longer fails inside that week.
- The settings file allows `partsfoundry/crate-workflows` reusable workflows for every owner, so
  `settings drift` no longer reports that pattern in a crate repository outside partsfoundry.
- `weekly.yml` gains `weekly issue`: a red scheduled or dispatched weekly run on the default branch
  files one `weekly-failure` issue in the caller's repository (a job cancelled at its time limit
  counts as red), and a later green run closes it. It needs `issues: write`, which the scaffold's
  weekly caller already grants; without it the job ends in a warning.
- `check.yml` gains `miri build`, which compiles every test binary for Miri on a pull request and
  interprets only the test listing, so no test runs (`--no-run` would not compile the tests). On a
  large crate it took about 70 seconds from a cold cache, after the toolchain install. A build
  error is red. Doc tests are not compiled there; only the weekly Miri run covers them. If nightly
  cannot be installed with the miri component (missing that day, or a network failure), the job
  gives a notice and passes. It is not one of the required checks. The Miri run stays in
  `weekly.yml`.
- The `fmt` job also checks a crate's `fuzz/` (its own workspace, which the existing check does not
  reach). A crate whose fuzz sources are not formatted turns red on this release.
- `check / mutation-diff` refuses an entry of `.github/mutants-exempts` that a pull request's diff leaves
  behind (`helpers/mutants_exempts_moved.py`), or that names a line with no mutant
  (`helpers/mutants-exempts-listed.sh`). A caller whose file already holds an entry on such a line is red on
  adoption until it moves or removes the entry.
- `settings/repository-settings.json` gains `extra_topics`, a crate's own topics keyed by its repository
  name. `script/apply-settings` sets the shared and the own topics together, so it no longer removes
  a crate's own; `script/check-settings` reports a topic difference (it compared none before). A
  crate repository on a release with this change needs its entry in the table to stay green.
- `ci.yml` and `proofs.yml` callers gain `workflow_dispatch`, which recovers a push event GitHub lost.
  The release gate accepts only a push or dispatch run on main at the exact commit. A release that
  relied on a pull request run at its head commit, or was dispatched off main, is now refused. A
  dispatch of `check` off main fails `mutation-diff` and `supply-chain`. Callers add
  `workflow_dispatch:` to both files.
- The weekly fuzz run's `unsafe` scan skips `#[cfg(kani)]` items, and a module file that only a
  `#[cfg(test)]` or `#[cfg(kani)]` declaration reaches.
- `fuzz-watch.yml` runs here daily and keeps one `fuzz-red` issue listing every crate repository whose
  newest weekly fuzz run is red or disabled. Callers change nothing.
- The `needs-architect` dependency rule reads `[target.*]` dependency tables and the
  `dev_dependencies` and `build_dependencies` spellings; a dependency added there no longer passes
  without the label.
- `check` takes `mutation-diff-test-tool` (`cargo` or `nextest`); `mutation-diff` builds without
  debug information and times a mutant out at three times the unmutated test pass (20 seconds at least).
- `mutation-diff` splits a diff's mutants over up to 8 jobs of `mutation-diff-mutants-per-shard`
  (default 32) each, every one with the 20-minute cap. `check / mutation-diff` is now the verdict over
  the plan and the shards; its name and the required check are unchanged.
- `proofs` takes `kani-shards` (default 1): the Kani harnesses split across that many jobs, balanced
  by the measured seconds in `.github/kani-harness-seconds` beside the manifest. Above 1, `kani-args`
  may hold only `--jobs`, `-j` and `--output-format`. `proofs / kani` is now the verdict over the
  shards; its name and the required check are unchanged.
- `check / standalone` refuses a tracked `mutants.out` or `mutants.out.old` (cargo-mutants' output) even
  in a repository whose `.gitignore` lacks the rule. Callers change nothing.

## v14 (2026-12-02)

- `release / rehearse` of a `publish = false` crate stands in for a dependency of the same
  organization that crates.io lacks, from its git commit; the first publish still goes dependency
  first.
- `mutation plan` tries a read again after GitHub resets the stream mid-answer.

## v13 (2026-12-01)

- `docs/compared-crates.toml` and its weekly issue; callers grant `issues: write`.
- The semver rule follows a package renamed since its baseline tag.
- `check` holds the badge pair to the publish state.
- A repository's description is its Cargo.toml `description`; a crate without one fails. A
  `descriptions` entry overrides it and serves a virtual workspace.
  `apply-settings --cargo-toml PATH` serves a repository without a default branch. Until
  `apply-settings` runs once, `settings drift` is red.
- `release` declares `CRATES_IO_FIRST_PUBLISH_TOKEN`, which callers pass for a first publish.
- `release / tag` keeps its own earlier tag at this commit and publishes a version crates.io lacks.
- The Kani lint shim gains `kani::assert`.
- `mutation plan` lists a run's jobs at a smaller page size after an HTTP 5xx.

## v12 (2026-11-30)

- `canary adopt` keeps the canary's own inputs.
- `register_names` accepts a view between `virtual` and `address` (`VirtualCpuAddress`).
- The Kani lint shim gains `Arbitrary`.

## v11 (2026-11-30)

- `mutation-diff-exempt-author` (and `-branch-prefix`).
- `mutation-issue`: an issue for each red crate.
- `mutation`: `max-parallel`, `test-tool`; baseline timeout, memory cap.
- `proofs / falsify` shards its replays (`harnesses-per-shard`).
- `check / mutation-diff` passes a reached cap only on a green full run at the head
  commit, or names the command that dispatches one.
- `check / clippy` also lints with `--all-features`; `exclude-features` skips features that
  cannot be combined, even all of them.
- Fork mode: a repository declaring its upstream in `.github/fork-upstream.toml` keeps
  upstream's license and `[lints]`, and carries no crates.io badge pair.
- Per-entry exemptions for code another project owns: `.github/file-length-exemptions`,
  `.github/function-length-exemptions` and `.github/acronym-exemptions` list one finding with
  its reason. Coverage exemptions match relative to the repository root; an entry that exempts
  nothing fails.
- Settings by owner: the `owners` table holds values differing in another organization;
  `apply-settings` and `check-settings` merge it over the shared ones.
- Descriptions never name nife; `descriptions` holds a repository's own; `check-settings`
  reads it back.
- `release` moves the template checkout out of the crate's tree before cargo packages it.
- `hold` fails while a `Held on` line names an unmerged pull request; `rerun` clears it every 15
  minutes (the caller's schedule).

## v10 (2026-11-23)

- `proofs / loom` replays each loom model's falsification patch; a survivor fails.
- Pre-release tags are semver baselines.
- `register_names` reads an optional `.github/opcode-names`: one `<module path>::<NAME> <reason>` per
  line exempts the unit rule on an integer constant that is an operation code and not a size
  (`block::SIZE`). No other rule is exempted, and a missing reason fails.

## v9 (2026-11-21)

- The Kani lint shim gains `should_panic`, `solver` and `stub`; `apply-settings` enables private
  vulnerability reporting and checks the app installation first.
- `register_names` accepts `address_space`, `address_wait` and `address_wake`.
- A weekly release, `release-weekly.yml`, Sundays 22:00 UTC, seven hours before Dependabot's weekly
  run. It tags the newest main commit since the newest tag with a green `selftest` push run as the
  next `v<N>` and creates the release as latest, which starts `canary-adopt`. It then opens a pull
  request that folds the `## Unreleased` entries under `## v<N>` (`helpers/changelog_fold.py`).
- A lag grace. A pin behind the newest release passes with a notice when it is at the previous
  release or later and the newest release is at most 7 days old (`LAG_GRACE_DAYS`); otherwise it
  fails. A diverged pin still fails.
- The acronym gates accept `Request for Comments (RFC)`, which takes a letter from a small word.

## v8 (2026-11-18)

- `check / standalone` refuses a README sentence that states a count of tests (`118 unit tests`) and
  says to state the test command instead.
- `register_names` accepts `IPV4_ADDRESS`: the `ipv4` qualifier now matches. A bare `ADDRESS` is refused.
- `helpers/scaffold_fill.py` fills a copied scaffold's `@PINS@` and `@MUTATION_CRON@` and fails on
  any other `@NAME@` left. An existing repository needs nothing.
- `proofs / loom` runs a crate's loom models (`--cfg loom -D warnings`, release mode) when its
  manifest declares `loom`; otherwise it is skipped. `loom-max-preemptions` bounds them (default
  none). A run with no `loom::model` or no passing test fails. It is required: run
  `script/apply-settings` after the pin bump.
- `deny.toml` and its `scaffold/` copy allow git sources on the project's GitHub organization
  (`[sources.allow-org]`). Other git sources stay refused. A crate pins a sibling by `rev`, with the
  version beside it.
- A repository of several crates is supported (`scaffold-workspace/README.md`); its releases are
  tagged `<crate>-v<version>`.
- The spelled-out check asks for `management_data_io` in place of `mdio` and `sd_io` in place of
  `sdio`. A crate that wrote `management_data_input_output` passes as before.

- The weekly fuzz run starts each target from the crate's committed seeds in
  `fuzz/seeds/<target>/` when that directory exists, beside `fuzz/corpus/<target>/`. New inputs go
  to the corpus only, so the committed seeds never change.
- The release workflow's `rehearse` and `publish` jobs tell git to ignore the template checkout
  at `.crate-workflows/`. It lies inside the crate's tree, so a crate without an `include` list
  failed `cargo package` and `cargo publish`.
- The scaffold's README starting shape gains a "Building and testing" section, and the stranger
  cadence page lists what a README must say.
- The unit check refuses `ppm` as the last part of a name with more than one part (`DRIFT_PPM`),
  and asks for `parts_per_million`. A bare `ppm` and one mid-name stay allowed.
- `check / standalone` compares the notices a crate carries with its `license` field. A
  notice opens with a line `SPDX-License-Identifier: <id>`, in a text file or a `LICENSE-<name>`
  file at the root; the set of those ids, minus `MIT` and `Apache-2.0`, must equal the `AND` terms
  of the field. A notice with no term and a term with no notice each fail, naming the file or the
  term.
- `actionlint` 1.7.12 is a required gate of `script/lint` and so of the selftest's lint job, no
  longer an optional one: a missing or different binary fails with the install command. It lints
  `.github/workflows/` and `scaffold/caller-workflows/` (placeholders filled in a scratch copy).
  The version and its SHA-256 are pinned in `helpers/install_actionlint.sh`, which the selftest
  runs.
- The `mutation` verdict reads a one-shard run, whose lone artifact `actions/download-artifact`
  extracts without a subdirectory. `mutants_gate.py --shards N` counts both layouts and refuses any
  count other than N, zero included.
- `check / mutation-diff` is a required check. A repository runs `script/apply-settings` after its
  pin bump brings the job, since a required check that never reports holds every pull request.
- `release / gate` also needs a green full mutation run at the released commit:
  `helpers/release-gate.sh` calls `mutation_plan.py verify`. A green `mutation.yml` run there counts
  when it recorded `full`, or `unchanged <fingerprint> since run N` where run N is a green full run
  of the same workflow and fingerprint. A deferred or repeat run never counts. Dispatch
  `mutation.yml` on main before a release.
- `check / mutation-diff` mutates each pull request's changed lines (`cargo mutants --in-diff`, the
  diff against the merge's first parent) through `helpers/mutation-diff.sh`. A survivor or timeout
  that `.github/mutants-exempts` does not list fails, through `mutants_gate.py --diff`. The run has
  a 20-minute cap, and reaching it fails. A diff with no Rust passes, saying so. Its budget is 30
  minutes in both budget files.
- The full mutation run runs weekly on each repository's own weekday and tests nothing when nothing
  changed. `helpers/mutation_plan.py` derives the weekday and minute from the repository's name, and
  the new caller `scaffold/caller-workflows/mutation.yml` tries at 08, 10 and 12 UTC (its
  `@MUTATION_CRON@` line comes from `mutation_plan.py schedule <name>`). A scheduled run that starts
  outside 08:00-13:00 UTC is deferred, and one on another weekday fails naming the right line. A
  later try the same day is a repeat. A tree matching the newest green full run records `unchanged
  since run N` and passes in seconds. Each run's `mutation-record` job keeps the record the next run
  reads. The `skip-unchanged` and `stagger` inputs (both on) turn the rules off for the selftest.
- The full mutation run moves out of `weekly.yml` into its own reusable workflow,
  `.github/workflows/mutation.yml`, with the `mutants-per-shard` input. `mutation-plan`, the
  `mutation` shards and `mutation-verdict` (named `mutation`) are unchanged, except that at most two
  shards run at once (`max-parallel: 2`); the workflow opens with the `lag` job like the others.
  `weekly.yml` loses the three jobs and the input. A caller reads `mutation / mutation` where it read
  `weekly / mutation`.
- `helpers/mutants_gate.py --diff` judges a run over changed lines (`cargo mutants --in-diff`): an
  exemption that names no survivor in it is out of the run's reach, not stale, so the stale check
  is skipped. Any survivor or timeout not exempted still fails.
- The step of `mutation / mutation` that runs `mutants_gate.py` is named "judge the survivors
  against the exemptions" and adds an error annotation when the gate refuses.
- `bus` joins `[address_qualifiers]`, so a bus address (`SYSTEM_MANAGEMENT_BUS_ADDRESS`) passes the
  address rule of `register_names.py`.
- A crate README opens with a badge row under its title: check and proofs status, license and
  minimum Rust version. `scaffold/README-crate.md` carries it. The new `helpers/readme_badges.py`
  holds the row in `check / standalone`, and a finding fails it. Each badge takes its one form, with
  images only from the repository's own Actions badges and img.shields.io and links only into the
  repository. The minimum-Rust-version badge equals `rust-version`. The new `weekly / crates.io
  badges` job fails when a published crate lacks the crates.io and docs.rs badges, or an
  unpublished one carries them. `readme_badges.py --add-published` writes the pair after the first
  publish.
- The prose and README checks read a line of nothing but badges as no prose, so a badge's alt text
  is not an acronym, an inflated phrase or the summary paragraph.
- `helpers/falsify.py` asks Kani for a harness inside an inline module by its full path. A
  `#[kani::proof]` in `#[cfg(kani)] mod verification { ... }` is `verification::<name>` after the
  file's own module path, so the replay no longer reports "no Kani verdict line" for it. Braces,
  comments, strings and `mod x;` declarations are read so that only an enclosing `mod name {` counts.
- `crc` is an accepted word in `helpers/naming_words.toml`: nobody says cyclic redundancy check
  (CRC) in a name, so `abbreviations.py` passes `has_crc` and `CRC_BYTES`. Prose still expands CRC
  at its first use.
- An integer constant is never kept from its source. `helpers/rust_names.py` no longer exempts a
  `const` or `static` of an integer type whose doc comment opens with `(<name>, <source>)` and that
  carries `#[doc(alias)]`. `helpers/spelled_out.py`, `unit_symbols.py` and `abbreviations.py` now
  judge it. A register, bit or command constant takes the spelled-out name: `SD_SEND_OP_COND` fails,
  and `SD_SEND_OPERATION_CONDITIONS` carries the source spelling as its alias.
- `helpers/register_names.py` reads a file named for registers (`src/registers.rs`,
  `src/registers/mod.rs`, a file under `src/registers/`) as a register module, as it already read an
  inline `mod registers`. A constant there with a plain integer value ends `_REGISTER`; a bit is
  written as a shift (`1 << 0`).
- The address rule reads fewer things that are not memory locations: `relative`, `block` and
  `logical` join `[address_qualifiers]`, a qualifier other than `virtual` or `physical` may stand
  one word back (`RELATIVE_CARD_ADDRESS`), and `address` as a verb (`can_address_blocks`,
  `address_and_select`) is not read. The new tables are `[address_verb_before]` and
  `[address_verb_after]` in `helpers/naming_words.toml`.
- Rule 5's source citation needs a source after the comma: a word from the new `[source_words]`
  table (`OpenBSD`, `databook`, `specification`), a file name or a section number. "(`FBE`, `DU` or
  `CES`)" no longer reads as one.
- Two literal readings no longer fail a correct name. `INTERRUPT_MASK_REGISTER`, a register named
  for the mask it holds, passes the mask rule. An integer constant whose first word is in the new
  `[command_verbs]` table (`SET_BLOCK_LENGTH`, a command) is not read by the size rule.

- Three report-only README checks in `check / standalone`, which write their findings to the job
  summary and fail only on a malformed configuration. `helpers/readme_acronyms.py` lists an acronym
  that the README or the crate root's doc comment uses before the text defines it.
  `helpers/inflated_wording.py` lists the rhetorical or inflated phrases in
  `helpers/inflated_wording.toml`, each with its plain replacement. `helpers/readme_sections.py`
  lists a README whose sections leave the shared order: title and summary, `What it does`,
  `EXAMPLES`, `What is proven`, the crate's own sections, `BUGS`, `How it differs from`,
  `Minimum Rust version`, `License`. Each reads its own ceiling file under `.github/` and reports
  against it without enforcing it.
- `helpers/abbreviations.py`, a report-only check. It lists every component of a name the crate
  defines that is not a word. A word is an English word (Spell Checker Oriented Word Lists (SCOWL),
  bundled as `helpers/english_words.txt`), a technical word (`helpers/technical_words.txt`), an
  `[accepted]` word in `helpers/naming_words.toml` or a word in the crate's `.github/accepted-words`.
  `check / standalone` writes the findings to its job summary and does not fail on them; a malformed
  configuration fails it. The check reads `.github/abbreviations-ceiling` and reports against it
  without enforcing it. The scaffold ships an empty `.github/accepted-words`.
- `label / label` rule 2 no longer dies on `An object with id ... could not be found` when it clones
  the baseline tag from a blobless checkout. `helpers/semver-run.sh` now reads the tag's files
  first, which fetches them in one batch.
- `.gitignore` ignores compiled Python files.
- `weekly / mutation` runs in shards, so a crate with thousands of mutants finishes inside the
  60-minute job timeout. `mutation-plan` makes ceil(mutants / `mutants-per-shard`) shards (default
  200), and `mutation-verdict`, named `mutation`, judges them against `.github/mutants-exempts`. A
  mutant that times out now fails the verdict unless exempted, as a survivor does. One exempt line
  covers every survivor on that line.
- The scaffold's typos gate now passes on the scaffold itself. The release caller's two secret names
  (`NIFE_SMELTER_APP_ID`, `NIFE_SMELTER_PRIVATE_KEY`) tripped the spelling check on their first
  word, so `scaffold/_typos.toml` ignores those two identifiers and nothing else. `script/lint` now
  runs the gate over `scaffold/`, and the stand-alone vocabulary check became
  `helpers/scaffold_alone.sh`, which `script/lint` proves with a bad and a good fixture.
- A weekly fuzz workflow, `fuzz.yml`, with a scaffold caller. Any signed-in GitHub user can read its
  crash inputs, so it fuzzes only when the caller sets `public-crash-inputs: true` (default false).
- An opt-in is refused, naming the file and line, when the crate's shipped source contains `unsafe`
  outside tests (`helpers/unsafe_scan.py`). The run covers every cargo-fuzz target for a bounded time
  on a hosted runner, never on a pull request or a self-hosted runner. It uploads the crashing inputs
  as the `fuzz-artifacts` artifact and files nothing. `weekly.yml` loses its opt-in `fuzz` input and
  job, and the scaffold's weekly caller loses `fuzz: false`. `script/lint` holds the job's safety
  rules and proves the scan and the verdicts; the selftest workflow proves them with cargo-fuzz.
- First version, from milestone 887 (crate repositories share one CI template). Four reusable
  workflows (`check`, `proofs`, `weekly`, `release`), plus the architect label and hold workflows.
  One settings file, with an apply script and a drift check. The lag check sits in every reusable
  workflow's first job. `sample/` is the fixture crate the selftest runs everything against.
- `check` lints each bare-metal target with `--lib --bins`, not `--all-targets`: the `test` crate
  does not exist on those targets, so a crate with unit tests could never pass. The host run keeps
  `--all-targets`, so tests are still linted once.
- The Disclosure section of `CONTRIBUTING.md`, here and in `scaffold/`, lets an outside contributor
  use any tools without saying which.
- `check` gains three gates, with no baseline files: passive voice (2 per 1,000 prose words),
  history phrases (the CHANGELOG is exempt) and functions within 100 code lines.
- `check / standalone` gains two prose gates, each with a selftest, ceiling 0 and no baseline file,
  over the README, CHANGELOG, `docs/*.md` and Rust doc comments. The acronym gate
  (`helpers/prose_acronyms.py`) requires every acronym of two or more capitals to be expanded at its
  first use, as `Extensible Firmware Interface (EFI)` or `EFI (Extensible Firmware
  Interface)`, or to sit on the short allowlist `helpers/prose_acronyms.toml`. Documents are judged
  per file and Rust doc comments once per crate. Document names, labels and capitalized words are
  not acronyms, and a width such as `FAT32` is covered once `FAT` is expanded. The banned-figures
  gate (`helpers/prose_figures.py`) refuses the figurative or vague phrases in
  `helpers/prose_figures.toml` and shows each plain replacement.
- `check / standalone` gains the naming checks, with no baseline files: every name a crate defines
  spells out the ruled words and its units (`helpers/spelled_out.py`, `helpers/unit_symbols.py`,
  words in `helpers/naming_words.toml`). A name kept from its source says so at the item, in its
  doc comment and a `#[doc(alias)]`, since a crate carries no provenance block.
- `check / standalone` gains the rest of the naming checks. Each has a selftest, no baseline file
  and the same kept form. They are American spelling (`helpers/british_spelling.py`), no Unix
  service model in a name or in tracked text (`helpers/service_model.py`), contract crates spelled
  `_contract` (`helpers/contract_names.py`), and yes-or-no functions named like questions
  (`helpers/question_shape.py`). A package or program has no item to carry an attribute, so it keeps
  a name through the crate root docs: `(<name>, <source>)`.
- `check / standalone` gains the typos step the README always listed: typos 1.51.1 at an exact
  version, run by `helpers/typos_gate.sh` with the en-us locale. A crate repository needs the
  `_typos.toml` that `scaffold/` carries; the gate fails without it or with another locale.
- The labeler's semver rule holds only a break the pull request introduces: `helpers/semver-rule.sh`
  also checks the merge base against the previous release tag, and `helpers/semver_major.py` keeps
  the major findings the merge base did not have. It runs only when the diff touches a `.rs` file
  or a `Cargo.toml`.
- The American-spelling name check also refuses the `ise` forms of two more stems
  (`unrecogn` and `plural`). The doubled-`l` forms stay refused, a stricter reading than typos takes.

- `check / standalone` gains the register naming rules (`helpers/register_names.py`), with a
  selftest and no baseline file: `_REGISTER` offsets, `_MASK` masks, renamed integer constants with
  the source spelling in `#[doc(alias)]`, and virtual or physical addresses and sized values with
  units. The word lists are in `helpers/naming_words.toml`.
- The orphan-module check no longer reports files rustc reaches. A child of a file that is not
  `mod.rs` is read from a directory named for that file. A `src/bin/<name>/main.rs` target is a
  root. Two `mod` lines on one line, and stacked attributes above a `#[path]` module, are read. A
  comment or a string never names a module.
- `scaffold/` and the release workflow's messages no longer name nife, calef or a roadmap fork,
  since a crate repository stands alone. `script/lint` refuses that vocabulary in `scaffold/`. The
  release app's secret names (`NIFE_SMELTER_APP_ID`, `NIFE_SMELTER_PRIVATE_KEY`) stay, because the
  organization secrets carry them.
