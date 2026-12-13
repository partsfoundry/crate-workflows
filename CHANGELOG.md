# Changelog

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. Releases up to
`v8` are in [CHANGELOG-v8-and-earlier.md](CHANGELOG-v8-and-earlier.md).

## Unreleased

- `helpers/falsify.py` replays for a named architecture: `--architecture ARCH` (default the host's) and
  `--cargo-kani PATH` (provisional name), the launcher run in place of `cargo kani`. A foreign run
  replays only the records whose patch declares that architecture, passes `--target <triple> -Z
  unstable-options`, and fails a record whose replay wrote no Kani output for the triple. A host run
  is unchanged, and this repository's workflows never pass either option.

- `helpers/orphan_modules.py` takes the `path` of `[lib]` and of every `[[bin]]`, `[[test]]`,
  `[[example]]` and `[[bench]]` in `Cargo.toml` as roots, so their children are no longer reported,
  and `--exemptions FILE` (`<path> <reason>`, wired as `.github/orphan-modules-exemptions`) lists
  orphans in code another project owns. Roots only grow, and a missing file exempts nothing, so no
  caller that passes fails afterwards.

- `helpers/prose_caps.py` ends a sentence at a blank line and at a stop followed by closing markup
  (`**`, `)`, `]`, a quote mark), and counts bold as spans outside fenced blocks and code spans. Each
  change splits a sentence or counts less, so no caller that passes fails afterwards.

- `helpers/mutation_ledger.py` (provisional name) is the triage-ledger survivor model from nife: a
  ledger keyed by crate, function and mutation, with the inflow check, the per-pull-request gate
  and the census check that read it. It is opt-in and called with a settings file; the exempts
  model (`helpers/mutants_gate.py`) is unchanged and no workflow here calls the new one.

- `helpers/falsify.py` widens for nife's Kani records, and every record that held keeps its verdict.
  - A Kani record may follow its harness's doc prose and attributes, as a loom record already could.
  - Each harness replays in its own Cargo target. A package of several uses `--lib` or `--bin <name>`,
    and the module path comes from that target's root.
  - A replay past its limit kills its whole process group, so the C Bounded Model Checker (CBMC)
    does not outlive it.
  - A patch may declare `Architecture: aarch64` in its prose head. A harness the host does not
    compile is then a `hostless` verdict, not a failure.
  - A crate sets any Kani flag in its own `[package.metadata.kani]`. The replay reads it where it runs.
  - `fixtures/falsify-targets` and the selftest job `falsify-targets` exercise all four. The names
    `crate_targets`, `target_of`, `file_mods`, `run_bounded`, `patch_architectures`,
    `host_architecture` and `ARCHITECTURES` are provisional.

- `helpers/naming_words.toml` maps the British double-l spelling of `labeled` to `labeled`; it had
  mapped `labeled` to itself, which refused the American form and let the British one pass.

## v21 (2026-12-13)

- Sharded Kani lists harnesses with the crate's unstable features. Kani 0.68.0 ignores
  `[package.metadata.kani] unstable` for `cargo kani list`, so a crate that uses `#[kani::stub]`
  failed to compile while listing. `helpers/kani_shards.py` now passes `-Z <feature>` for each
  feature the table sets to true. The run is unchanged, since `cargo kani` reads the table.

## v20 (2026-12-13)

- `release` refuses, before it tags a real publish, a dependency `cargo publish` cannot package:
  a normal or build dependency from git or given by a path with no version, and a dev-dependency
  from git with a version. Each finding names the dependency and the manifest, and says to drop
  the git source or publish the dependency first. A rehearsal or a tag-only run prints the same
  findings as warnings and goes on (`helpers/publishable_dependencies.py`, provisional name).
- The Kani lint shim gains `kani::any_where` and the function form `kani::cover(condition,
  message)`, so a harness that uses either compiles under `clippy (--cfg kani)` instead of failing
  with E0425. The shim's selftest fixture calls both.
- `helpers/deny-each-lockfile.sh` (provisional name) runs cargo-deny once over every committed
  `Cargo.lock`, since cargo-deny reads one graph at a time. It takes `--config` (default
  `deny.toml`), `--skip PREFIX`, `--allow CHECK`, `--version-file` (default `.cargo-deny-version`)
  and `--list`, and refuses a lockfile with no `Cargo.toml` beside it. No caller's behavior
  changes: `check.yml` keeps its own single-manifest call.
- A crate's first publish adds the crate's other crates.io owners with the first-publish token,
  which now carries the `change-owners` scope as well as `publish-new`. The owners are listed
  once, in `helpers/crates-io-owners.txt` (provisional name), and `helpers/crates_io_owners.py`
  (provisional name) adds each one the crate lacks. A rehearsal prints which it would add. Only
  the token door adds owners; trusted publishing never does.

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

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
