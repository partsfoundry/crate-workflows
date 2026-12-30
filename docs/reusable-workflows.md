## The reusable workflows

| workflow | called on | jobs |
|---|---|---|
| `.github/workflows/check.yml` | every pull request | `lag`, `fmt`, `clippy`, `tests`, `tests (32-bit)`, `miri build`, `coverage`, `standalone`, `supply-chain`, `mutation-diff` |
| `.github/workflows/proofs.yml` | every pull request | `lag`, `kani-plan`, `kani` (one per shard), `kani-verdict` (named `kani`), `falsify-plan`, `falsify` (one per shard), `falsify-verdict` (named `falsify`), `loom-plan` (named `loom plan`), `loom` |
| `.github/workflows/weekly.yml` | a weekly schedule, no pull request open | `lag`, `shared-copies`, `drift`, `msrv`, `semver`, `miri`, `settings-drift`, `crates-io-badges`, `stranger`, `compared-crates`, `weekly-issue` |
| `.github/workflows/mutation.yml` | a schedule and a dispatch, no pull request open | `lag`, `mutation-plan`, `mutation` (one per shard), `mutation-verdict` (named `mutation`), `mutation-record`, `mutation-issue` |
| `.github/workflows/fuzz.yml` | a weekly schedule, no pull request open | `lag`, `fuzz` |
| `.github/workflows/release.yml` | a dispatch naming a version | `gate`, `tag`, `publish` |
| `.github/workflows/release-weekly.yml` | this repository only: a weekly schedule and a dispatch; a dispatch naming refold cuts that release's changelog pull request again from main, or opens it when the release has no fold, and may name `fragments-commit` on main for corrected fragments; a release whose fold did not appear dispatches that refold itself once the marker catches up | `release`, `refold` |
| `.github/workflows/recut.yml` (provisional name) | this repository only: a push to main and a dispatch; re-cuts an armed app pull request that fell behind its base | `recut` |
| `.github/workflows/selftest-not-selected.yml` (provisional name) | this repository only: the selftest, in place of a call that owns a required context and is not selected | `fmt`, `clippy`, `tests`, `coverage`, `standalone`, `supply-chain`, `mutation-diff`, `kani`, `falsify`, `loom`, `mutation` |
| `.github/workflows/label.yml` | every pull request push and change of the base branch; adds `needs-architect` when a rule fires and removes its own when none does; a semver rule it cannot judge (an empty report, a change to build code) goes to a person | `dependency`, `semver`, `label` |
| `.github/workflows/hold.yml` | pull request, body and label events; every 15 minutes | `hold`, `rerun` |
| `.github/workflows/ruled.yml` | label events | `clear`, `rerun` |
| `.github/workflows/arm.yml` (provisional name) | every pull request event, through `pull_request_target` | `sync`, `judge`, `act`, `disarm-after-failure` |
| `.github/workflows/arm-this-repository.yml` (provisional name) | this repository only: its own pull request events | `arm` |
| `.github/workflows/stale-pull-requests.yml` (provisional name; read [stale-pull-requests.md](stale-pull-requests.md)) | a schedule the caller sets | `stale` |
| `.github/workflows/agent-review.yml` (provisional name; read [agent-review.md](agent-review.md)) | pull request, review, merge group and dispatch events, through its caller | `report` |

Inputs, optional unless named: `manifest-path` (default `Cargo.toml`),
`targets` (space-separated bare-metal targets, default none), `toolchain`
(`stable`), `coverage-floor` (85). `check.yml` takes `exclude-features` (all-features clippy skips them; default none), `mutation-diff-test-tool` (`cargo`), `mutation-diff-mutants-per-shard` (32), `mutation-diff-most-shards` (8), `test-32-bit` (true; see [the 32-bit tests](#the-32-bit-tests)) and `allow-unpublished` for
fixture crates with `publish = false`. `proofs.yml` takes `kani-args`, `kani-shards` (1),
`loom-max-preemptions`, `harnesses-per-shard` (3) and `exact-falsification-patches` (true). With
`true`, a patch with no `Region:` line that applies at an offset or with fuzz fails. A crate whose
records are not yet regenerated sets `exact-falsification-patches: false` in its own caller's
`with:` block as a temporary exemption, and deletes that line once its records are regenerated with
`git diff`.
`weekly.yml` takes `caller-checks` (settings drift, stranger, the compared-crates issue; off in the selftest). `mutation.yml` takes `mutants-per-shard` (200), `max-parallel` (2), `skip-unchanged` and `stagger` (both on). `fuzz.yml` takes `public-crash-inputs` (default false), `seconds-per-target` (default 300) and `total-seconds` (default
1,200). `release.yml` takes `version` (required, e.g. `0.1.0`) and `dry-run`
(default true).

### The 32-bit tests

`tests (32-bit)` runs the crate's tests, doc tests included, on `i686-unknown-linux-musl`. It finds a
size or an index that wraps only where `usize` holds 32 bits. The input `test-32-bit` (provisional
name) is `true` by default. A crate that supports only 64-bit targets turns the job off in its own
`ci.yml` and says why:

```yaml
    with:
      # Page addresses need 64 bits, and the crate refuses to build with fewer.
      test-32-bit: false
```

Set the input in the change that moves the pin to a release that has it, or in a later one. An
earlier release does not declare it, and GitHub refuses a call that passes an undeclared input.

A test that states a size in bytes can fail there too, because a pointer and a `u64` are laid out
differently. Put `#[cfg(target_pointer_width = "64")]` on that test, or state both sizes.

`check / tests (32-bit)` is a required check. A caller that sets `test-32-bit: false` reports the
job skipped, which a required check counts as passed, so it still merges. A red job stops a merge,
and it also stops a release, because the release gate accepts only a check run in which no job
failed.

### The full mutation run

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
| red | opened, or its marker block rewritten with any triage text kept above it and one comment linking the run |
| green, every mutant tested | a comment linking the run, then closed |
| tested nothing (deferred, repeat, unchanged) | left as it is |

Callers grant `issues: write`; without it, filing only warns. It never changes the run's conclusion.

### The other workflows

The label, hold and ruled workflows act on a pull request's events, and the gate table at
[nife-gates.md](nife-gates.md) holds the rule behind each one. The arming workflow has a document of
its own, [arming-bot-pull-requests.md](arming-bot-pull-requests.md), and the stale-pull-request
workflow [stale-pull-requests.md](stale-pull-requests.md). The agent review workflow has a document
of its own, [agent-review.md](agent-review.md).
