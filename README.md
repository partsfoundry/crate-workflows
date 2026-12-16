# crate-workflows

One CI template for the crate repositories of `partsfoundry`, and for another organization that
changes the template identity in `settings/repository-settings.json`. A crate repository's own
workflow files are a few lines each that call the reusable workflows here, pinned by commit SHA,
the way nife pins every action it runs.

A repository of several crates calls each workflow once for each crate; see
`scaffold-workspace/README.md`.

The ruling behind it: 857's Fork 1 put one repository per crate under the organization and said every one
of them uses one shared CI template (Kani, lint, release) through reusable workflows. Fork 4 ruled
the proof job and that a release refuses to publish while it is red. Fork 6 ruled trusted
publishing from the template's release workflow. This repository is where all three land.

## The reusable workflows

The workflows are `check`, `proofs`, `weekly`, `mutation`, `fuzz` and `release`, with the label,
hold, ruled and arm workflows beside them. Each one's jobs, inputs and defaults, and the full
mutation run, are in [docs/reusable-workflows.md](docs/reusable-workflows.md); the stale-pull-request
workflow has its own document, [docs/stale-pull-requests.md](docs/stale-pull-requests.md).

## Comparisons with other crates

A README's `## How it differs from` section names each crate it compares at the version read, and
`docs/compared-crates.toml` records that version and the date. `check / standalone` holds the two
together and `weekly / compared crates` asks crates.io; the format and both runs are in
[docs/comparisons-with-other-crates.md](docs/comparisons-with-other-crates.md).

## The weekly fuzz run

Every crate repository carries the `fuzz.yml` caller, and a repository fuzzes nothing until
someone opts in with `public-crash-inputs: true`. The opt-in rule, the refusal of a target that
could reach `unsafe`, and the artifact lifetime are in
[docs/weekly-fuzz-run.md](docs/weekly-fuzz-run.md).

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

`release.yml` runs on a dispatch naming a version: `gate`, `tag` and `publish`, the
trusted-publishing door, and the app secrets `tag` uses. The refusals, the first-publish token and
the rehearsal script are in [docs/release-path.md](docs/release-path.md). A publish also refuses a
public name whose `Name:` block is not `ratified`, listing every such name; the record and the
census are in [docs/ratified-names.md](docs/ratified-names.md).

## What each nife gate became

Each gate nife runs maps to a job here, or was dropped with a reason. The table of all of them is
in [docs/nife-gates.md](docs/nife-gates.md).

## When a shared engine grows

A nife helper that computes close to an engine here either moves, grows the engine, or stays with a
reason. The test and the verdict on the seven rows nifeos/record#619 left open are in
[docs/when-a-shared-engine-grows.md](docs/when-a-shared-engine-grows.md).

## The abbreviations report

`helpers/abbreviations.py` reports every name component that is not an English, technical or
accepted word, and never fails on one. Its word lists, the form of a finding and its ceiling are in
[docs/abbreviations-report.md](docs/abbreviations-report.md).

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
as the release app (`SMELTER_APP_ID`, `SMELTER_PRIVATE_KEY`, with contents and pull requests
write here) and fails naming the secret when one is missing.

## Repository configuration

`settings/repository-settings.json` is the one description of what a crate repository is
configured to be. It covers features and merge behavior. It also covers the two
rulesets, the `crates-io` environment with a person as required reviewer, security features, Actions
permissions, team and app access, metadata and labels. `script/apply-settings` applies it to a repository with `gh api`; a setting the API refuses
is reported and failed, never skipped. `script/check-settings` reads the live settings
back and fails on any difference. A repository's description is its Cargo.toml `description`; a crate without one fails. The weekly `settings-drift` job runs it, so a hand edit is a red run.
Its `template` block names the organization this template serves, the repository whose workflows
callers pin, and the exact repositories elsewhere that count as ours. The `app` slugs name the
trusted release Apps. `helpers/organization.py` (provisional name) reads both at run time, so a
second organization changes the settings values and no helper.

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
first push**: without its Actions allowlist the first run is rejected. A job takes its default from
`helpers/job_budget.py` (20 minutes for one the table does not name); a job measured above its
default takes one line with its reason in `.github/ci-job-budgets`. `.github/mutants-exempts` is
optional; without it one survivor fails `mutation / mutation`.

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

## Testing a release

The canary repository adopts every release before anything depends on one; read [docs/testing-a-release.md](docs/testing-a-release.md).

## BUGS

The recorded limitations, from the provisional names to the tag ruleset, are in
[docs/known-limitations.md](docs/known-limitations.md).
