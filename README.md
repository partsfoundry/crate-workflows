# crate-workflows

One CI template for every crate repository under `partsfoundry`. A crate repository's own workflow files
are a few lines each that call the reusable workflows here, pinned by commit SHA, the way nife pins
every action it runs.

A repository of several crates calls each workflow once for each crate; see
`scaffold-workspace/README.md`.

The ruling behind it: 857's Fork 1 put one repository per crate under the organization and said every one
of them uses one shared CI template (Kani, lint, release) through reusable workflows. Fork 4 ruled
the proof job and that a release refuses to publish while it is red. Fork 6 ruled trusted
publishing from a `partsfoundry` workflow. This repository is where all three land.

## The reusable workflows

| workflow | called on | jobs |
|---|---|---|
| `.github/workflows/check.yml` | every pull request | `lag`, `fmt`, `clippy`, `tests`, `miri build`, `coverage`, `standalone`, `supply-chain`, `mutation-diff` |
| `.github/workflows/proofs.yml` | every pull request | `lag`, `kani-plan`, `kani` (one per shard), `kani-verdict` (named `kani`), `falsify-plan`, `falsify` (one per shard), `falsify-verdict` (named `falsify`), `loom-plan` (named `loom plan`), `loom` |
| `.github/workflows/weekly.yml` | a weekly schedule, no pull request open | `lag`, `drift`, `msrv`, `semver`, `miri`, `settings-drift`, `crates-io-badges`, `stranger`, `compared-crates`, `weekly-issue` |
| `.github/workflows/mutation.yml` | a schedule and a dispatch, no pull request open | `lag`, `mutation-plan`, `mutation` (one per shard), `mutation-verdict` (named `mutation`), `mutation-record`, `mutation-issue` |
| `.github/workflows/fuzz.yml` | a weekly schedule, no pull request open | `lag`, `fuzz` |
| `.github/workflows/release.yml` | a dispatch naming a version | `gate`, `tag`, `publish` |
| `.github/workflows/release-weekly.yml` | this repository only: a weekly schedule and a dispatch; a dispatch naming refold cuts that release's changelog pull request again from main | `release`, `refold` |
| `.github/workflows/label.yml` | every pull request push; adds `needs-architect` when a rule fires and removes its own when none does | `label` |
| `.github/workflows/hold.yml` | pull request, body and label events; every 15 minutes | `hold`, `rerun` |
| `.github/workflows/ruled.yml` | label events | `clear`, `rerun` |
| `.github/workflows/arm.yml` (provisional name) | every pull request event, through `pull_request_target` | `judge`, `act`, `disarm-after-failure` |
| `.github/workflows/arm-this-repository.yml` (provisional name) | this repository only: its own pull request events | `arm` |
| `.github/workflows/stale-pull-requests.yml` (provisional name; read [docs/stale-pull-requests.md](docs/stale-pull-requests.md)) | a schedule the caller sets | `stale` |

Inputs, optional unless named: `manifest-path` (default `Cargo.toml`),
`targets` (space-separated bare-metal targets, default none), `toolchain`
(`stable`), `coverage-floor` (85). `check.yml` takes `exclude-features` (all-features clippy skips them; default none), `mutation-diff-test-tool` (`cargo`), `mutation-diff-mutants-per-shard` (32), `mutation-diff-most-shards` (8) and `allow-unpublished` for
fixture crates with `publish = false`. `proofs.yml` takes `kani-args`, `kani-shards` (1), `loom-max-preemptions`, `harnesses-per-shard` (3), `exact-falsification-patches`.
`weekly.yml` takes `caller-checks` (settings drift, stranger, the compared-crates issue; off in the selftest). `mutation.yml` takes `mutants-per-shard` (200), `max-parallel` (2), `skip-unchanged` and `stagger` (both on). `fuzz.yml` takes `public-crash-inputs` (default false), `seconds-per-target` (default 300) and `total-seconds` (default
1,200). `release.yml` takes `version` (required, e.g. `0.1.0`) and `dry-run`
(default true).

## The full mutation run

`mutation.yml` splits cargo-mutants over a matrix, since one hosted job cannot test a large crate's
mutants inside its 60-minute timeout. `mutation-plan` counts the mutants with `cargo mutants --list`
and makes ceil(mutants / `mutants-per-shard`) shards, at least one. Each `mutation` job tests one
shard (`--shard k/n --sharding round-robin`) and uploads its `mutants.out` as `mutants-shard-k`.
`mutation-verdict`, named `mutation`, judges all shards against `.github/mutants-exempts`.

A shard holds at most `mutants-per-shard` mutants (200 is about 25 minutes), in at most 256 shards.
The plan first decides whether to test: a scheduled run outside 08:00-13:00 UTC is deferred,
and an unchanged tree after a green full run is skipped. `helpers/mutation_plan.py` states the
rules and prints a caller's weekday cron line.

A scheduled or dispatched run on the default branch keeps one `mutation-survivors` issue
(provisional) per crate, listing each refused mutant and its fix (`helpers/mutation_issue.py`).

| the run | the crate's issue |
|---|---|
| red | opened, or its body rewritten and one comment linking the run |
| green, every mutant tested | a comment linking the run, then closed |
| tested nothing (deferred, repeat, unchanged) | left as it is |

Callers grant `issues: write`; without it, filing only warns. It never changes the run's conclusion.

## Comparisons with other crates

| part | does |
|---|---|
| a README's `## How it differs from` section | names each crate it compares at the version read (`fatfs 0.3.6`), and links the file below |
| `docs/compared-crates.toml` (provisional) | one `[[crate]]` per compared crate: `name`, `version`, `read` (the UTC date); `helpers/compared_crates.py` states the format, its gaps and the designs rejected |
| `[[project]]` in the same file | a compared project that is not on crates.io (a driver inside an operating system, a manual page): `name`, `repository`, `revision` (a release tag for a large repository, a full commit for a small one, with an optional `path`), `read`; the section names it and cites the revision, and the weekly run asks the repository by git whether a newer tag of the same shape exists or the path has changed |
| `check / standalone` | fails, offline, when the section and the file disagree: a crate named without its entry, an entry the section never names at its version, a version changed in one place only, a section or file without the other |
| `weekly / compared crates` | asks crates.io (User-Agent `crate-demand-check`) whether a crate has released past the version read, pre-releases included; on the caller's scheduled or dispatched default-branch run it keeps one `compared-crates` issue (provisional): opened when one is behind, rewritten with one comment when the list changes, left alone when it does not, closed when none is behind; a network failure is a notice and leaves the issue alone; filing never fails the run, and needs the caller's `issues: write` |

## The weekly fuzz run

Every crate repository carries the `fuzz.yml` caller, and a repository created from the scaffold
fuzzes nothing until someone opts it in. The caller passes `public-crash-inputs: false`; a repository
that has not opted in passes with a short note and runs no fuzz step.

A crash input goes to the run log and the `fuzz-artifacts` artifact, which any signed-in GitHub user
can read. A crash in `unsafe` code may be a memory-safety flaw published before its fix. So an
opt-in is refused, and the job red, when a fuzz target could reach `unsafe` in the crate's shipped
source (`src/**/*.rs`, outside `#[cfg(test)]` and `#[cfg(kani)]`). Only the body of an `unsafe fn`
is out of reach, and only while nothing under `fuzz/` holds `unsafe`. The check
(`helpers/unsafe_scan.py --unsafe-fn-only`) ignores comments and literals, and passes a crate whose
every root carries `#![forbid(unsafe_code)]`. It does not look at dependencies.

Standing approval (ruled 2026-11-12 UTC): `libfuzzer-sys` 0.4 is approved in advance as a dependency of
the unpublished `fuzz/` crate of any crate repository, and nowhere else.

A suspected security flaw goes to the private channel in the repository's `SECURITY.md`, never to
an issue or a comment. Whoever suspects one deletes the run and its artifact.

To opt in, set `public-crash-inputs: true` in the repository's `.github/workflows/fuzz.yml`. To opt
out, set it to `false` and delete earlier runs and artifacts whose inputs should not stay public.

A crate with a `fuzz/Cargo.toml` that has opted in runs every target it lists for a bounded time
each, on a hosted runner, on a Tuesday cron and on dispatch. A crate without one passes with a note.
Each target runs for the smaller of `seconds-per-target` and an even share of `total-seconds`, and
never under 10 seconds.

A crate that is refused is fuzzed only by hand (`cargo +nightly fuzz run <target>`); keep its
inputs private.

The run files nothing: no issue, advisory or comment. A crash, timeout, out-of-memory or leak turns
it red, and it uploads `fuzz/artifacts` for 14 days. Daily,
`fuzz-watch.yml` keeps one `fuzz-red` issue here (provisional names) that links each repository's red
or disabled fuzz run, and closes when none is.

The job never runs on a pull request, a fork or a self-hosted runner; `script/lint` holds those
rules.

## The lag check

Every reusable workflow's first job is `lag`. It compares the commit the caller pinned
(`job.workflow_sha`) with this repository's newest release. It fails on a diverged line, and on a
pin that lacks a release more than 7 days old (`LAG_GRACE_DAYS`). Inside that week a pin behind
passes with a notice, however many releases it lacks, so a release does not turn every crate red
before Dependabot's weekly pull request can merge. The weekly schedule runs
the same check, so an untouched repository still finds out. With no release yet it fails closed.

## The weekly release

`release-weekly.yml` runs Sundays at 22:00 UTC. Each crate's Dependabot run follows within a week, on
the day GitHub chooses for that repository. It tags the newest main commit since the newest tag whose
`selftest` push run is green as the next `v<N>`, a lightweight tag. It creates
the release as latest, with the `## Unreleased` entries of `CHANGELOG.md` as notes, which starts
`canary-adopt`, and opens a pull request that folds those entries under `## v<N>`. With no green
commit since the newest tag it does nothing.

## The release path

`release.yml` runs on a dispatch naming a version. `gate` refuses while `docs/stranger-test.md`
reads `Last run: none`, since a stranger-test run must be on record before the first release, and
unless the check and proof runs at that exact commit are green. A green `mutation.yml` run there
must have tested every mutant, or found the tree unchanged since a green full run. Before a real
publish tags, `gate` refuses a dependency `cargo publish` cannot package (a git source, or a path
without a version), naming it and its manifest; a rehearsal lists them
(`helpers/publishable_dependencies.py`). `tag` creates `v<version>`, refusing a version the manifest
does not state or a tag that exists. A failed publish resumes on its own tag at this commit, and
no tag is moved or deleted (`helpers/existing_tag.py`).
`publish` runs last, in the `crates-io` environment (a person approves), gets
`id-token: write` and nothing else, and exchanges the OpenID Connect (OIDC) token for a temporary crates.io token
through trusted publishing. `dry-run` defaults to true, so a rehearsal publishes nothing and needs
no approval. With `publish=false` a real run tags and stops.

crates.io binds a trusted publisher only to a crate that already exists, so a crate's first publish
uses a token instead. `helpers/publish_mode.py` picks the door by whether the crate is on crates.io:
absent means the `crates-io` environment secret `CRATES_IO_FIRST_PUBLISH_TOKEN`. Its name is
provisional. The maintainer creates it limited to the crate name, with the `publish-new` and
`change-owners` scopes, for one day. The caller passes it by name
(`scaffold/caller-workflows/release.yml` does), since a called workflow sees only the secrets passed
to it, environment secrets included. Present means trusted publishing only, even if the secret is
still set. A failed lookup or a missing secret is a red job; nothing falls back. It passes the same
gate and approval as every later publish, then adds each owner in `helpers/crates-io-owners.txt` the
crate lacks; a dry run reports both. `helpers/publish-rehearsal.sh <manifest> [--token-present]`
runs the package build and the door by hand, with no credential, and publishes nothing.

## What each nife gate became

| nife gate | here | where |
|---|---|---|
| `script/fmt` (rustfmt) | `cargo fmt --check` on stable; nife's two unstable rustfmt options are refused | `check / fmt`, and `standalone` refuses them in `rustfmt.toml` |
| clippy `-D warnings` | host and each listed target, also with `--all-features`, and a `--cfg kani` pass over a shipped Kani shim | `check / clippy` |
| rustdoc broken links | `-D rustdoc::broken_intra_doc_links -D rustdoc::invalid_html_tags` | `check / standalone` |
| cargo-machete | `cargo machete` on the manifest | `check / supply-chain` |
| host tests | `cargo test` | `check / tests` |
| coverage, 85% per file | cargo-llvm-cov, per-file floor; the caller's `.github/coverage-exemptions` names a file from the repository root with its figure and reason after a `#`, and an entry for a file at the floor or not in the report fails | `check / coverage` |
| fuzz (cargo-fuzz) | nightly, weekly, a bounded time per target, only when the caller opts in; see below | `fuzz / fuzz` |
| Miri build, every pull request | `cargo +nightly miri test -- --list`: compiles every test binary for Miri and runs no test; doc tests are covered only by the weekly run; a nightly that cannot be installed with the miri component is a notice and the job passes | `check / miri build` |
| Miri, weekly | `cargo +nightly miri test` | `weekly / miri` |
| mutation | cargo-mutants on a pull request's changed lines (up to `mutation-diff-most-shards` shards, 8 by default, 20-minute cap each; a reached cap fails unless `mutation.yml` has a green run at the pull request's head commit, which `gh workflow run mutation.yml -R <owner>/<name> --ref <branch>` dispatches; a pull request the caller's own app opens from `mutation-diff-exempt-branch-prefix`, named by `mutation-diff-exempt-author`, passes without mutating), and weekly over every mutant in shards; a survivor or a timeout fails unless `.github/mutants-exempts` lists it with a reason; an entry the pull request's diff leaves behind, or on a line that holds no mutant, fails too | `check / mutation-diff`, `mutation / mutation` |
| `script/verify` (Kani) | `cargo kani` at the version in `.kani-version`, on every pull request; with `kani-shards` above 1, split across that many jobs by the seconds in `.github/kani-harness-seconds` (`helpers/kani_shards.py`; `kani-args` may then hold only `--jobs`, `-j` and `--output-format`), which the `kani` verdict judges together | `proofs / kani` |
| falsification sweep | every patch applied with `-p1` must turn its harness red at its own assertion; the form check (every harness carries a patch or a reason, and each patch applies) runs once in `falsify-plan`; a patch is held to the text its `Region:` line names rather than its line numbers, so a moved hunk is accepted and named in the log where a changed one warns (fails under `require-falsification-regions`); a patch with no `Region:` line is held to its line numbers, and warns under `exact-falsification-patches` when it drifted, and the replays run in ceil(replayable records / `harnesses-per-shard`) shards, round-robin in file order, which the `falsify` verdict judges together | `proofs / falsify` |
| kani-reach | dropped: a dispatch-only measurement of nife's reach | |
| loom interleavings | the tests under `--cfg loom -D warnings` in release mode, when the manifest declares a `loom` dependency of any kind (`helpers/crate_info.py uses-loom`), and skipped otherwise; a crate opts in with `loom` under `[target.'cfg(loom)'.dependencies]`, `cfg(loom)` in its `unexpected_cfgs` list, and its models in `#[cfg(loom)]` tests. A run fails when no Rust file names `loom::model` or no test passes. A model (a `#[test]` whose body names `loom::model`) may carry a `Falsification:` record above it, opt-in; each patch is applied and that one model must fail under `--cfg loom` (`helpers/falsify.py --loom`) | `proofs / loom` |
| cargo-deny | nife's policy without its exceptions, with git sources allowed on the project's organization only, pinned by `rev`. A repository with several committed lockfiles runs the same check over each through `helpers/deny-each-lockfile.sh` (provisional name), which nife calls at a pin. | `check / supply-chain` |
| vendor-verify, vendor-watch | dropped: no vendored code | |
| toolchain drift and bump | weekly build on newest stable and beta | `weekly / drift` |
| MSRV build | the manifest's `rust-version` builds and tests | `weekly / msrv` |
| semver check | cargo-semver-checks against the previous release tag (`--baseline-rev`), weekly, as a report | `weekly / semver`; the labeler runs it per pull request (below) |
| `script/crate-standalone` | the file, license, vocabulary and lint checks run in the repository itself | `check / standalone` |
| file-length ratchet, 2,000 lines | same limit, no baseline file (a new repository starts under the cap) | `check / standalone` |
| comment-block ratchet, 40 lines | same rule | `check / standalone` |
| workspace lints | `unsafe_op_in_unsafe_fn`, `missing_docs`, and `unexpected_cfgs` naming `cfg(kani)` required in the crate's own `[lints]` | `check / standalone` |
| orphan Rust files | every `.rs` file sits in the module tree; the `path` of `[lib]` and of each `[[bin]]`, `[[test]]`, `[[example]]` and `[[bench]]` in `Cargo.toml` is a root, and code another project owns may be listed in `.github/orphan-modules-exemptions` | `check / standalone` |
| prose ratchet | README and CHANGELOG at nife's caps (3,000 words, median 20, longest 40) | `check / standalone` |
| passive-voice ratchet | README, the CHANGELOG's `## Unreleased` section (released entries are history and skipped; the limit and the 200-word floor use the whole file's words; a heading that names Unreleased but is not one is refused) and `docs/*.md` at nife's limit of 2 passives per 1,000 prose words; no baseline | `check / standalone` |
| history ratchet | README and `docs/*.md` carry no phrase that only a history uses (`supersede`, `renamed from`, `moved from` a document, a Timeline heading); the CHANGELOG is exempt; no baseline | `check / standalone` |
| acronym gate | every acronym (two or more capitals, `FSInfo` included) is expanded at its first use, as `Extensible Firmware Interface (EFI)` or `EFI (Extensible Firmware Interface)`, or is listed in `helpers/prose_acronyms.toml`. The README, CHANGELOG and each `docs/*.md` are judged per file; Rust doc comments are judged once per crate (the README's expansions and the first use in the crate root count for every source file). A width (`FAT32` once `FAT` is expanded) is covered. Code spans, code blocks, headings, document names, labels such as `SAFETY:` and capitals whose lowercase form the file also uses (`THIS`) are exempt; ceiling 0, no baseline | `check / standalone` |
| banned-figures gate | the same files carry none of the phrases in `helpers/prose_figures.toml` (`oracle`, `battle-tested`, `under the hood` and similar), and the failure shows each plain replacement; ceiling 0, no baseline | `check / standalone` |
| README test-count gate | a README sentence that states a count of tests (`118 unit tests`, `all 147 tests pass`, `tests: 118`) is refused, and the failure says to state the test command instead, for example `cargo test`. Counts of anything else, the word `test` alone, code spans and fenced blocks (a `cargo test` transcript) are not read; exemptions live in `helpers/readme_test_counts.toml`, each with a reason; ceiling 0, no baseline | `check / standalone` |
| function-length ratchet, 100 code lines | the count clippy's `too_many_lines` makes, read from source; no baseline | `check / standalone` |
| imperial-units check | `helpers/imperial_units.py FILE...` refuses an imperial quantity (`three feet`, `1.5 ft`, `70 °F`, `12″`; idioms such as `foot gun`, product designations such as `3.5-inch drive`, URLs and Markdown quoted lines are not read) and says to write it in metric units; it reads only the files it is given; ceiling 0, no baseline. `check.yml` does not call it: a crate opts in by calling it from its own lint | nife's `helpers/house_style.py` imperial half, called by the caller |
| house style, typos | `typos` 1.51.1 with the en-us locale over the tree, through `helpers/typos_gate.sh`; the crate carries its own `_typos.toml` (copied from `scaffold/`), and the gate refuses a missing file or another locale | `check / standalone` |
| markdown links resolve | every relative link resolves | `check / standalone` |
| `EXAMPLES` and `BUGS` | the README must carry both headings | `check / standalone` |
| actions pinned to a SHA | each `uses:` in the caller's workflows names a full commit SHA and, in a trailing comment, its release (`@<SHA> # v<N>`) | `check / supply-chain` |
| a swallowed failure says where it goes | the template's own `script/lint`; callers inherit the workflows' behavior | template selftest |
| shellcheck, `sh -n` | over the caller's `script/` and the template's helpers | `check / standalone` |
| tracked-but-ignored files | same check | `check / standalone` |
| job budgets | a budgets file and a warn-at-85%, fail-over check on the heavy jobs | `.github/ci-job-budgets` in the caller, `helpers/job_budget.py` |
| CodeQL | same job, advanced setup, `build-mode: none` | `check / supply-chain` |
| `Co-Authored-By` commit hook | documented in the scaffold's `.githooks`; a crate repository copies nife's hook file | scaffold |
| lane owner hooks | the same files as nife's `.githooks`, refusing a commit or push under another lane owner (nifeos/agent_workflow#22) | scaffold |
| empty diff | a merge that changes no file is refused | `check / supply-chain` |
| a draft says what it is blocked on | a draft's body carries a `Blocked on:` line naming what has not happened ([docs](docs/draft-pull-requests.md)) | `check / supply-chain` |
| architect label | the dependency rule (our own crates are approved: a git source in `partsfoundry` or `nifeos/moho_abi`, or a crates.io name in `helpers/own-crates.txt`), plus a semver rule: a major break against the previous release tag that the merge base did not already carry, run only when the diff touches a `.rs` file or a `Cargo.toml` (`helpers/semver-rule.sh`) | `label / label` |
| architect hold | red while `needs-architect` or `held-by-lane` is on, green on `architect-ruled`; red while a `Held on` line names an unmerged pull request (nifeos/record:notes/held-on-line.md); a required check | `hold / architect hold` |
| `script/record-ruling` | a ruling swaps `needs-architect` for `architect-ruled` | `script/record-ruling` |
| spelled-out words, unit symbols | every name the crate defines spells out the ruled words (`receive`, not `rx`) and its unit (`_MILLISECONDS`, not `_MS`); the words are `helpers/naming_words.toml`, ceiling 0, no baseline. A name kept from a datasheet, a specification or the standard library opens its doc comment with `(<name>, <source>)` and carries `#[doc(alias)]`; an integer constant (a register, bit, field or command) is never kept and takes the spelled-out name, with the source spelling as its alias; a package or program keeps its name by opening the crate root docs with `(<name>, <source>)` | `check / standalone` |
| register names | a register offset ends `_REGISTER`, in an inline `mod registers` or a file such as `src/registers.rs`; a mask of several bits ends `_MASK`; a register, field or bit constant is spelled out, with the source's spelling in `#[doc(alias)]`; an address in memory is `_VIRTUAL_ADDRESS` or `_PHYSICAL_ADDRESS` (a relative, logical or block address is not one); a size, length or limit carries its unit, except an integer constant that is an operation code, listed one per line as `<module path>::<NAME> <reason>` in the caller's `.github/opcode-names` (`block::SIZE the command that asks the device for its size`), which exempts the unit rule on that constant only (`helpers/register_names.py`); ceiling 0, no baseline | `check / standalone` |
| American spelling | no name the crate defines holds a British form (an `our` ending for `or`, an `ise` ending for `ize`, a doubled `l` before `ed`); the forms are `[british]` and the three stem families in `helpers/naming_words.toml`; ceiling 0 | `check / standalone` |
| no Unix service model | no name holds `daemon` or ends in a lone `d` component; a crate or program name of four or more characters does not end in `d`; the word `daemon` appears in no tracked text; ceiling 0 | `check / standalone` |
| contract crates | a package or program name does not end in `proto` or `protocol` (spell it `_contract`) nor glue `contract` on (`fscontract`); ceiling 0 | `check / standalone` |
| question-shaped functions | a function returning `bool` and taking no `&mut` is named `is_`, `has_`, `can_`, `was_`, `will_`, `all_`, `any_` or with a finite verb; ceiling 0 | `check / standalone` |
| naming exemptions by path | the naming checks above skip each file the caller's `.github/naming-exempt-paths` lists, one `<path> <reason>` per line (a directory ends `/`), for code another project owns and a fork sends upstream under that project's names; a missing reason, or an entry that covers no file, fails (`helpers/naming_exempt_paths.py`); every other gate still reads those files | `check / standalone` |
| exemptions for code another project owns | a fork keeps such code as written so its fixes go upstream, and lists each finding there in the caller's `.github/file-length-exemptions` (`<path> <lines> <reason>`), `.github/function-length-exemptions` (`<path> <name> <code lines> <reason>`), `.github/acronym-exemptions` (`<path> <token> <reason>`) or `.github/orphan-modules-exemptions` (`<path> <reason>`); a length entry holds the measured length exactly, and an entry with no reason or no finding fails (`helpers/exemptions_file.py`) | `check / standalone` |
| fork mode | a repository that carries another project's crate declares it in `.github/fork-upstream.toml` (`repository`, a full `commit`, the crate's `path` there); the crate whose package name is upstream's must carry upstream's license field exactly, read from upstream's manifest at that commit, with each license's file holding its text (`LICENSE-APACHE` or `LICENSE` for `Apache-2.0`, `LICENSE-MIT` or `LICENSE` for `MIT`), and need not set `unsafe_op_in_unsafe_fn`, `missing_docs` or the `cfg(kani)` entry of `unexpected_cfgs`; every other check still runs, and a declaration that cannot be read or fetched fails (`helpers/standalone.py`) | `check / standalone` |
| name provenance blocks, citations, roadmap, branch names, merge drain | dropped: another project's process. A crate carries no `Name:` block, and a TODO in a crate cites an issue there | |
| audit and stranger cadence | a stranger builds and proves the crate from its README alone; the job fails when the recorded run is overdue | `weekly / stranger` |
| kernel and image gates | dropped: a library crate has none | |

## The abbreviations report

A name spells out what it holds. `helpers/spelled_out.py` refuses the abbreviations it lists;
`helpers/abbreviations.py` finds the ones nobody listed. It reads the same names and splits each
into components the same way. It reports every component that is not one of these:

- an English word (`helpers/english_words.txt`, from Spell Checker Oriented Word Lists (SCOWL);
  its source and license are in its header and `helpers/english_words.LICENSE`);
- a technical word (`helpers/technical_words.txt`);
- a short word in `[accepted]` in `helpers/naming_words.toml`, each with its reason (`id`, `pci`,
  `len`);
- a word in the crate's own `.github/accepted-words`, one per line followed by its reason.

`[abbreviations]` in the same file names dictionary words that a name still spells out (`err`,
`info`). The check skips a name kept from a datasheet, a specification or the standard library in
the form `helpers/rust_names.py` describes; it never skips an integer constant, which is never kept. Each finding reads
`file:line: name: component 'val' is not a word (did you mean 'value'?)`, followed by a count per
file and a total.

The check is report only: `check / standalone` writes its findings to the job summary and never
fails on one. It fails only on a malformed configuration, such as an
accepted word without a reason. The check reads `.github/abbreviations-ceiling`, one number, and
compares the total with it; nothing enforces it yet.

## The README reports

Three checks read a crate's two front pages, the README and the crate root's `//!` doc comment
(`helpers/readme_documents.py`). Each writes its findings to the job summary and never fails on one:

- `helpers/readme_acronyms.py`: an acronym used before the page defines it, in parentheses, in the
  same sentence or in Title Case earlier, unless an accepted word allows it. It reads headings and
  forms the acronym gate skips (`exFAT`).
- `helpers/inflated_wording.py`: the phrases in `helpers/inflated_wording.toml`, each with its plain
  replacement. An entry no crate uses any more can move to `helpers/prose_figures.toml`, which fails.
- `helpers/readme_sections.py`: the README's sections in the one order its header states, which
  `scaffold/README-crate.md` and `sample/README.md` follow.

Each reports against its own ceiling file under `.github/`, named in its header.

## How Kani moves

`.kani-version` holds the one exact kani-verifier version that `proofs.yml` installs. Every
Wednesday `.github/workflows/kani-bump.yml` compares it with the newest release on crates.io and,
when that is newer, opens or updates a single pull request that changes only that file. This
repository's own `selftest (proofs)` run is the verification, and the default is to merge. A crate
repository receives the new Kani at its next weekly pin bump. The job authenticates
as nife-smelter (`NIFE_SMELTER_APP_ID`, `NIFE_SMELTER_PRIVATE_KEY`, with contents and pull requests
write here) and fails naming the secret when one is missing.

## Repository configuration

`settings/repository-settings.json` is the one description of what a crate repository is
configured to be. It covers features and merge behavior. It also covers the two
rulesets, the `crates-io` environment with a person as required reviewer, security features, Actions
permissions, team and app access, metadata and labels. `script/apply-settings` applies it to a repository with `gh api`; a setting the API refuses
is reported and failed, never skipped. `script/check-settings` reads the live settings
back and fails on any difference. A repository's description is its Cargo.toml `description`; a crate without one fails. The weekly `settings-drift` job runs it, so a hand edit is a red run.

The architect rules a crate repository keeps: a dependency new to the crate's graph, and a
breaking change cargo-semver-checks reports against the previous release tag. The semver rule holds
only a break the pull request introduces. It checks the merge base against the same tag, and a
break already on the base branch was ruled in its own pull request, so it does not hold a later
one. A diff that touches no `.rs` file (build scripts included) and no `Cargo.toml` does not run
the tool. `Cargo.lock` is not in that filter: a dependent resolves its own lockfile, and the tool
reads only the crate's own items. Everything else
nife's labeler watched (the application binary interface (ABI) surface, the spawn protocol, the syscall errors, the decisions
tree) lives in nife and stays there.

## An opt-in ratchet for a large debt

A crate under the fixed limits never needs this, and `check.yml` does not call it. A caller whose debt is too large to pay at once may hold it with `helpers/ratchet.py`.

It reads `<measure>`, `<key>` and `<count>` lines, tab separated, on standard input. A count above its row, or above 0 with no row, fails. Each row is a ceiling: a count below it passes, and `bank` lowers it. A row whose count is 0 fails until `bank` drops it. With `--base REF`, no row may be added or raised. `--base-counts FILE`: the caller's counts at the base; a count above its count there fails.

Three counters print that format: `passive_voice.py --counts`, `typos_counts.py` and `in_body_comments.py`. Each file's header is its manual.

## Required checks

The ruleset on `main` requires eleven checks through a merge queue: the seven `check /` jobs, the
three `proofs /` jobs, and the hold. The queue builds each entry on current `main`, so no branch
update is needed first. Each reporting workflow takes `merge_group`, the check workflows
with `types: [checks_requested]` and the hold without one; without it an entry waits for checks that
never start.

```
check / fmt, check / clippy, check / tests, check / coverage, check / standalone, check / supply-chain,
check / mutation-diff, proofs / kani, proofs / falsify, proofs / loom, hold / architect hold
```

## Arming bot pull requests

`arm.yml` (provisional name) arms our own bots' pull requests and marks other Dependabot pull
requests for a dependency review; read [docs/arming-bot-pull-requests.md](docs/arming-bot-pull-requests.md).

## Adopting it for a crate

Copy `scaffold/` into a new crate repository, and fill the pins with `helpers/scaffold_fill.py` (see
`scaffold/README.md`). The pin is the commit SHA of the release you are adopting and its tag: run
`git rev-parse v1^{commit}` in a checkout of this repository. Then run `script/apply-settings
<owner/name>` once, from a checkout, as somebody with repository administration rights, **before the
first push**: without its Actions allowlist the first run is rejected. `.github/ci-job-budgets` is
optional; without it every heavy job assumes 20 minutes. `.github/mutants-exempts` is optional;
without it one survivor fails `mutation / mutation`.

Before the first release, run the stranger test with `script/stranger_run` from
[nifeos/agent_workflow](https://github.com/nifeos/agent_workflow) and record its date as
`Last run: YYYY-MM-DD` in `docs/stranger-test.md` (ruled 2026-11-01 UTC). Until then, `release / gate`
and the weekly `stranger cadence` job both fail.

## EXAMPLES

Adopt the template for a crate called `example_thing`:

```sh
gh repo create partsfoundry/example_thing --public --clone
script/apply-settings partsfoundry/example_thing --cargo-toml /path/to/Cargo.toml   # before the first push
cd example_thing
cp -R ../crate-workflows/scaffold/. .
python3 ../crate-workflows/helpers/scaffold_fill.py --name example_thing --pins <release SHA> --tag <release tag> .
# put the crate under src/, its proofs under src/ with #[kani::proof],
# its falsification patches under falsifications/
git add -A && git commit -m "adopt the shared crate workflows"
git push
gh workflow run release.yml -f version=0.1.0 -f dry-run=true
gh workflow run release.yml -f version=0.1.0 -f dry-run=false -f publish=false  # tag only
gh workflow run release.yml -f version=0.1.0 -f dry-run=false -f publish=true   # publish
```

Run the settings drift check by hand:

```sh
script/check-settings partsfoundry/example_thing
```

Record an architect ruling on a pull request:

```sh
script/record-ruling 12 --text "The new dependency is fine: it is no_std and proven."
```

## Release secrets

`release / tag` creates the tag as the nife-smelter app, because the tags ruleset refuses every
other actor. Two organization secrets, visible to every crate repository, feed it:

| secret | holds |
|---|---|
| `NIFE_SMELTER_APP_ID` | the nife-smelter app's ID |
| `NIFE_SMELTER_PRIVATE_KEY` | a private key generated for the app (the whole Privacy-Enhanced Mail (PEM) file) |

The caller passes both (`scaffold/caller-workflows/release.yml` does). If either is missing the
job fails naming it; it never falls back to `github.token`. The app must also be installed on the
repository, with contents write.

`arm.yml` uses the same two secrets, and the caller passes both (`scaffold/caller-workflows/arm.yml` does). For it the app also needs pull requests and workflows write on the repository.

## Testing a release

The canary repository adopts every release before anything depends on one; read [docs/testing-a-release.md](docs/testing-a-release.md).

## BUGS

- Names are provisional: this repository's name, the workflow names, and the release cadence
  wait for calef's naming pass; the team slug is ruled (`crate-maintainers`).
- The required-check names above describe what GitHub shows for cross-repository reusable workflow
  calls. The canary repository's runs are the evidence; if GitHub names the checks
  differently, this section and the ruleset in the settings file are both wrong until they match.
- The coverage floor here is 85, matching nife's current floor.
- The semver baseline is the newest `v<x>.<y>.<z>` tag before the commit, pre-release tags
  included (`helpers/semver_baseline.py`), so a crate not yet on crates.io has one; a package
  renamed since that tag is compared under its new name (`helpers/semver_renamed.py`). With no tag
  the tool uses the last published version; with neither, nothing counts as major. A pre-release
  is checked as minor (`helpers/semver-run.sh`).
- `weekly / semver` and `weekly / stranger` are reports: a semver break between releases is
  deliberate waiting, and the stranger run needs a person, so neither fails a release. The release gate refuses only a record that still reads `none`. The
  per-pull-request semver rule in the labeler is the one that holds a merge.
- `weekly / settings-drift` reads the rulesets and environments APIs, which need repository
  Administration read-only. The GITHUB_TOKEN cannot carry that scope: GitHub's parser refuses
  `administration` in any `permissions` block, at the workflow level as well as the job level
  (this repository's first selftest runs are the evidence). The check authenticates as the
  caller's `SETTINGS_TOKEN` secret instead, a fine-grained personal access token (PAT) with that scope, stored once as an
  organization secret. Until it exists, the job is red on its 403 with instructions. The merge
  settings (`allow_merge_commit` and the other five) are returned only to a caller with push
  access, so the PAT also needs Contents read and write; without it each one is an "unreadable"
  finding naming that scope, not a mismatch.
- Publishing for real needs the trusted publisher configured on crates.io for the crate and
  repository pair, which needs calef's crates.io account. Until then only `dry-run` rehearsals
  run.
- The repository's Actions allowlist is `patterns_allowed` in the settings file, and each pattern
  needs the `@*` suffix: `taiki-e/install-action` alone matches no reference. Every caller
  workflow using a third-party action then ends in `startup_failure` with empty `referenced_workflows`
  (measured on the canary). The file must name
  `taiki-e/install-action` and the template's reusable workflows, whichever organization owns the
  crate. `check-settings` compares the list exactly.
- `proofs / loom` cannot see whether a model reaches the code it checks; the crate asserts
  that itself.
- Kani is installed with `cargo install --locked kani-verifier` at the version in `.kani-version`.
  The version is read from the template's own pinned checkout, so a crate inherits it through its
  pin. The `model-checking/kani-github-action` is not used: it calls `dtolnay/rust-toolchain@stable` and
  `actions/checkout@v3` unpinned, which a repository requiring SHA pinning refuses.
- The fork pull request approval policy is organization state, and nothing here can set or read
  it. The org Actions endpoints answer 403 to a non-admin token; the fork-policy path answers
  Not Found (measured 2026-10-16). Set it once in the org's Actions settings. A public
  repository's default is approval for first-time outside contributors only.
- Tag rules: the tags ruleset is a tag-target ruleset (`refs/tags/v*`: creation, update,
  deletion), because a push-target ruleset refuses ref_name conditions ("Target ref_name is not
  supported for push rulesets"). Its only bypass actor is the nife-smelter app, which the release
  workflow's `tag` job authenticates as. The GitHub Actions integration is refused as a bypass
  actor ("must be part of the ruleset source or owner organization"), so `github.token` cannot
  tag. The app is accepted as a bypass actor only once it is installed on the repository. Measured
  on the canary 2026-10-17: a repository-level tag ruleset is accepted, a hand-made `v*` tag is
  refused (422), and a tag that does not match `v*` is allowed.