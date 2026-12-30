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

The owner of this repository dispatches `release-weekly.yml` on `main`, with no inputs, when an
open issue in another repository waits for a change that has merged here and that no release holds.
The owner needs no approval
([ruling](https://github.com/partsfoundry/crate-workflows/issues/550#issuecomment-8084277191)).
The Sunday run and the workflow's own checks stay, and one release serves every issue that waits
at that moment. Publishing a crate on crates.io is not covered.

```sh
gh workflow run release-weekly.yml --ref main
```

Before the dispatch, the owner checks that a green commit holds the change and that the last
release's canary pull request is not red, and fixes a red canary first. The caller census for a
new or stricter refusing check stays required ([docs/release-path.md](docs/release-path.md)).
After it, the owner checks the release, the canary and the changelog pull request, and says on
each waiting issue which release holds its change. Once the canary has adopted the release
([docs/testing-a-release.md](docs/testing-a-release.md)), only the repositories whose issues waited
move to it at once, each by its own owner; the others take it with their weekly Dependabot
run.

## The release path

`release.yml` runs on a dispatch naming a version: `gate`, `tag` and `publish`, the
trusted-publishing door, and the app secrets `tag` uses. The refusals, the first-publish token and
the rehearsal script are in [docs/release-path.md](docs/release-path.md). A publish also refuses a
public name whose `Name:` block is not `ratified`, listing every such name; the record and the
census are in [docs/ratified-names.md](docs/ratified-names.md).

A release that adds or tightens a refusing check censuses every caller first and links the
checklist issue, and any caller's own issue, in its release notes. [docs/release-path.md](docs/release-path.md) has the step
(`helpers/check_census.py`, provisional name).

## What each nife gate became

Each gate nife runs maps to a job here, or appears with a reason for dropping it. The table of all of them is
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

`settings/repository-settings.json` holds the configuration of a crate repository, and
`script/apply-settings` applies it while `script/check-settings` reads it back and fails on any
difference. Its scope, the homepage rule and the architect rules are in
[docs/repository-configuration.md](docs/repository-configuration.md).

`script/settings-list` (provisional name) lists each repository's settings differences at the
release it pins and puts apart what must not be applied yet. It changes nothing on GitHub. The
command, its output and the approved-list JSON are in
[docs/applying-and-checking-settings.md](docs/applying-and-checking-settings.md).

## An opt-in ratchet for a large debt

A crate under the fixed limits never needs this, and `check.yml` does not call it. A caller whose debt is too large to pay at once may hold it with `helpers/ratchet.py`.

It reads `<measure>`, `<key>` and `<count>` lines, tab separated, on standard input. A count above its row, or above 0 with no row, fails. Each row is a ceiling: a count below it passes, and `bank` lowers it. A row whose count is 0 fails until `bank` drops it. With `--base REF`, a change cannot add or raise a row. `--base-counts FILE`: the caller's counts at the base; a count above its count there fails.

Three counters print that format: `passive_voice.py --counts`, `typos_counts.py` and `in_body_comments.py`. Each file's header is its manual.

## Required checks

The ruleset on `main` requires twelve checks through a merge queue: the eight `check /` jobs, the
three `proofs /` jobs, and the hold. The queue builds each entry on current `main`, so the entry
needs no branch update first. Each reporting workflow takes `merge_group`, the check workflows
with `types: [checks_requested]` and the hold without one; without it an entry waits for checks that
never start.

```
check / fmt, check / clippy, check / tests, check / tests (32-bit), check / coverage, check / standalone,
check / supply-chain, check / mutation-diff, proofs / kani, proofs / falsify, proofs / loom,
hold / architect hold
```

## Arming bot pull requests

`arm.yml` (provisional name) arms our own bots' pull requests and marks other Dependabot pull
requests for a dependency review; read [docs/arming-bot-pull-requests.md](docs/arming-bot-pull-requests.md).

## Adopting this template

### Who it is for

The template serves a crate repository of `partsfoundry`, and a crate repository of any other GitHub
organization. One crate and a Cargo workspace of several crates are both supported. The adopter
needs repository administration rights, a GitHub App in its organization, and a Linux host for the
scripts. Each workflow's jobs, inputs and defaults are in
[docs/reusable-workflows.md](docs/reusable-workflows.md). The worked path for an organization
called `example` is [docs/adopting-this-template.md](docs/adopting-this-template.md), and the
runbook for a canary outside partsfoundry is
[docs/cross-organization-canary.md](docs/cross-organization-canary.md).

### The pin and tag policy

Every caller pins one reusable workflow by a full 40-hex commit SHA, with the release tag in a
trailing comment: `uses: partsfoundry/crate-workflows/.github/workflows/check.yml@<SHA> # v<N>`.
Never pin a branch, `main` or a fork. Releases are lightweight `v<N>` tags. `release-weekly.yml`
cuts one from the newest main commit whose `selftest` push run is green, on Sundays at 22:00 UTC and
when the owner dispatches it ([The weekly release](#the-weekly-release)).
`git rev-parse v<N>^{commit}` prints the SHA of a tag. `helpers/scaffold_fill.py` writes
`@<SHA> # <tag>` into every caller, and it writes the mutation cron line too. Dependabot's weekly
`github-actions` run bumps the pin in the copied `dependabot.yml`. The lag check fails closed with
no release, and it fails a pin that has diverged from the release line. The rule is under
[The lag check](#the-lag-check).

### The caller scaffold

Copy [scaffold/](scaffold/README.md) for one crate, or
[scaffold-workspace/](scaffold-workspace/README.md) for a repository of several crates. Then fill
the placeholders:

```sh
cp -R ../crate-workflows/scaffold/. .
python3 ../crate-workflows/helpers/scaffold_fill.py --name <repository> --pins <SHA> --tag v<N> .
```

Each caller fixes its job ids, so `check / fmt` and the other required-check names resolve. In a
workspace, `settings_members.py` expands the checks to `check-<crate> / ...` and
`proofs-<crate> / ...`, and the tags become `<crate>-v<version>`. The `label`, `hold`, `ruled`,
`arm` and `stale` callers copy unchanged from `scaffold/caller-workflows/`. An adopter in another
organization edits three files after copying. `CODEOWNERS` names its own `@<org>/<team>`,
`deny.toml` sets `github = ["<org>"]`, and it creates `README.md` from
[scaffold/README-crate.md](scaffold/README-crate.md) with its organization in place of
`partsfoundry`. The badge gate refuses a badge that points at another repository.

The release carries the shared copies that `shared-copies.toml` lists: the whole files, the part
of `docs/stranger-test.md` before `Last run:`, and the listed `CONTRIBUTING.md` sections. The
weekly `shared copies` job fails on a finding, and the canary adoption runs `sync`. The template's
arm workflow syncs the shared copies on a Dependabot template bump to a release on main. For a
repository before its base pin reaches that release, bring the copies to the pinned release by
hand: run
`python3 helpers/shared_copies.py sync --repo <crate> --template <template checkout at the pinned release>`.
A copy a repository must keep different goes in `.github/shared-copy-exceptions` as
`<key> # <reason>`. `scaffold/README.md` lists the shared and repository-owned files and sections.

A job takes its default from `helpers/job_budget.py`, which is 20 minutes for a job the table does
not name. A job measured above its default takes one line with its reason in
`.github/ci-job-budgets`. `.github/mutants-exempts` is optional; without it one survivor fails
`mutation / mutation`. The stranger test belongs to a release. Run it on the pre-release tag
during the soak with `script/stranger_run` from
[nifeos/agent_workflow](https://github.com/nifeos/agent_workflow), and write the assessment that
`docs/stranger-test.md` describes.
Then record the date as `Last run: YYYY-MM-DD` in that file, and the tag or commit tested
as `Tested: <tag or commit>`. A real publish's release gate refuses when the record has no run or
the tested commit is no ancestor of the release. It also refuses when the README or the public
interface changed since that commit. It passes a change that the record names as
`Correction: <path> answers <finding>`.
A `Correction:` line covers its file until a release ships it. When a release tag (`v<version>` or
`<crate>-v<version>`, without a pre-release suffix) before the release commit has a record that
holds the line, the line covers the file only as that release shipped it. And a later change needs
a new line or a new run.
A numbered finding reads `finding <number> of YYYY-MM-DD`, with the date of the report.
[docs/release-path.md](docs/release-path.md) has the gate's rule.

### Applying and checking settings

`script/apply-settings` applies `settings/repository-settings.json` and `script/check-settings` reads
the live settings back. The commands, the workspace handling, the homepage rule and the measured
Actions reads are in [docs/applying-and-checking-settings.md](docs/applying-and-checking-settings.md).

### The template block and the owners entry

The shipped `template` block is:

```json
"organization": "partsfoundry",
"repository": "partsfoundry/crate-workflows",
"repositories_elsewhere": ["nifeos/moho_abi"]
```

`organization` names the organization the template serves. `repository` names the repository whose
workflows callers pin. `repositories_elsewhere` lists exact `owner/name` entries that count as ours;
the loader refuses a glob. A repository also counts when its owner is in
`CRATE_WORKFLOWS_OWN_ORGANIZATIONS`; an adopter sets that variable before it calls `arm.yml`, or
`arm.yml` fails and names it. An adopter in another organization leaves the block unchanged. It adds
one `owners.<org>` entry to `settings/repository-settings.json` in this repository, merged before
apply and check. The entry carries its `team`, `app.slug`, `environment.reviewers`, and the tags
ruleset `bypass_actors` naming its App's numeric `actor_id`. `helpers/settings_owner.py` merges a
dictionary key by key and rulesets by name, and replaces any other value, lists included. A `_` key
is a comment. The loader refuses an override of a ruleset the file does not name. The shared
`actions.patterns_allowed` keeps `partsfoundry/crate-workflows/.github/workflows/*@*`, because every
caller pins this template. `helpers/organization.py` derives the trusted `{slug}[bot]` logins from
the shared `app.slug` and every owners entry's `app.slug`. No helper changes. The exact JSON is in
[docs/adopting-this-template.md](docs/adopting-this-template.md).

### The App and the secrets

One GitHub App serves one organization. Its slug is `owners.<org>.app.slug`, for example
`example-smelter`. Install it on the repository with contents write, pull requests write and
workflows write. Its numeric ID and its whole private key are the organization secrets
`SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY`. A repository-level secret of either name shadows the
organization one silently. A missing secret fails the job and names it; nothing falls back to
`github.token`. A called workflow sees only the secrets passed to it, so each caller passes every
secret by name.

| secret | scope | what it holds |
|---|---|---|
| `SMELTER_APP_ID` | organization | the App's numeric ID |
| `SMELTER_PRIVATE_KEY` | organization | the App's whole Privacy-Enhanced Mail (PEM) private key |
| `SETTINGS_TOKEN` | organization or repository | a fine-grained personal access token (PAT) with repository Administration read-only and Contents read and write, for `settings-drift`, because `GITHUB_TOKEN` cannot carry Administration |
| `CRATES_IO_FIRST_PUBLISH_TOKEN` | the `crates-io` environment | a crate's first publish only, with the `publish-new` and `change-owners` scopes, for one day |

A crate absent from crates.io takes the first-publish token. A crate already there uses OpenID
Connect (OIDC) trusted publishing instead. A crate with `publish = false` needs no token. The
release path is in [docs/release-path.md](docs/release-path.md).

### The required checks

The merge queue on `main` requires the twelve checks listed under
[Required checks](#required-checks). Each caller takes `merge_group`, so a queue entry runs them. A
workspace repository names each crate's checks `check-<crate> / ...` and `proofs-<crate> / ...`. The
Each caller fixes its job ids, and that is what makes these names resolve.

### The label set

`label_palette` in `settings/repository-settings.json` decides every label's color. The helpers
and `stale-pull-requests.yml` repeat the color of each label they create, and `script/lint` refuses
a copy that differs.
`script/lint` also refuses a duplicate or malformed color in the palette. The key name is
provisional until calef's naming pass.

`labels` names the six labels every repository gets, and `apply-settings` creates them:

| label | meaning |
|---|---|
| `needs-architect` | an open question for the architect; the hold stays red until it is ruled |
| `architect-ruled` | ruled; the hold releases and the labeler stands down |
| `held-by-lane` | ruled, but a lane change is still owed; it holds beside `architect-ruled` |
| `dependency-review` | a bot pull request not armed; a review reads it before arming |
| `triaged` | assessed, ordered and claimable unless a hold label says otherwise |
| `blocked` | assessed, and waiting on a named event or issue |

The other palette labels are recolored only where a repository already has them and are never
created. Dependabot creates `dependencies` in its own color when a repository lacks it, so
`check-settings` reports it until the labels-only repair runs. A live label whose name is not in the
palette is never renamed or deleted.
`check-settings` compares colors of both kinds and reports a live label the palette does not name.
To repair a repository's labels without applying any other setting, run:

```sh
script/apply-settings <owner>/<name> --labels-only
```

Add `--dry-run` to preview the plan without writing.

The workflows create `stalled`, `stuck`, `starved-pool`, `mutation-survivors` and `weekly-failure`
when they need one. `arm.yml` fails a review that names `dependency-review` when the labels were
not applied.

### The seven-day lag

Every reusable workflow's first job, `lag`, compares `job.workflow_sha` with the newest release of
`partsfoundry/crate-workflows`. No release fails closed. A pin not on the release line fails. A pin
behind passes with a notice for 7 days (`LAG_GRACE_DAYS`) from the oldest missed release, and fails
after that. The weekly schedule runs the same check, so an untouched repository still learns of it.
The rule is in [The lag check](#the-lag-check).

### What the adopter owns

The adopter owns its crate code, tests, proofs, falsification patches, README, CHANGELOG, licenses,
copied configuration and exemption lists. It owns its pin-bump pull requests and its responses to a
lag or settings-drift failure. Its organization owns the App, the secrets, the team, the `crates-io`
environment reviewer, the fork approval policy, the crates.io trusted publisher, the first-publish
token and the crates.io owner list. An adopter requests an entry in this repository's shared data
lists (`helpers/own-crates.txt`, `helpers/crates-io-owners.txt`, `extra_topics`, `descriptions`)
by pull request here. This repository's releases, canary, settings and description remain
`partsfoundry`'s.

## EXAMPLES

Adopt the template for a crate called `example_thing`. The new repository starts empty, so push the
first commit by [the empty-repository bootstrap order](docs/adopting-this-template.md#the-first-push-to-an-empty-repository):

```sh
gh repo create partsfoundry/example_thing --public --clone
script/apply-settings partsfoundry/example_thing --cargo-toml /path/to/Cargo.toml   # before the first push
cd example_thing
cp -R ../crate-workflows/scaffold/. .
python3 ../crate-workflows/helpers/scaffold_fill.py --name example_thing --pins <release SHA> --tag <release tag> .
# put the crate under src/, its proofs under src/ with #[kani::proof],
# its falsification patches under falsifications/
git add -A && git commit -m "adopt the shared crate workflows"
# push the first commit by the bootstrap order named above
gh workflow run release.yml -f version=0.1.0 -f dry-run=true
gh workflow run release.yml -f version=0.1.0 -f dry-run=false -f publish=false  # tag only
gh workflow run release.yml -f version=0.1.0 -f dry-run=false -f publish=true   # publish
```

Run the settings drift check by hand:

```sh
script/check-settings partsfoundry/example_thing
```

Record the architect's own ruling on a pull request:

```sh
script/record-ruling 12 --text "The new dependency is fine: it is no_std and proven."
```

A ruling that is already given releases a labeler hold only through `ruling.py release` in a checkout of [nifeos/agent_workflow](https://github.com/nifeos/agent_workflow), after a final review, as ["Release a hold under a ruling"](https://github.com/nifeos/agent_workflow/blob/main/skills/writing/SKILL.md#release-a-hold-under-a-ruling) in its writing skill says. `script/record-ruling` records only the architect's own ruling on the pull request.

## Testing a release

The canary repository adopts every release before anything depends on one; read [docs/testing-a-release.md](docs/testing-a-release.md).

## BUGS

The recorded limitations, from the provisional names to the tag ruleset, are in
[docs/known-limitations.md](docs/known-limitations.md).
