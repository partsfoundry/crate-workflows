# What a crate repository copies

A crate repository carries none of this template's code. It carries thin callers, one configuration
file set, and the pins. Copy this directory's contents into the new repository's root:

    cp -R ../crate-workflows/scaffold/. .

then fill the placeholders from the template checkout with

    python3 ../crate-workflows/helpers/scaffold_fill.py --name <repository name> --pins <commit SHA> --tag <release tag> .

where the SHA is the commit of the release tag you are adopting (`git rev-parse v1^{commit}` in the
template checkout). It replaces `@PINS@` in every workflow file with `@<SHA> # <tag>` and `@MUTATION_CRON@` with the line
`mutation_plan.py schedule <repository name>` prints (the repository's own weekday, at 08, 10 and 12
UTC), and it fails, naming the file and line, if any other `@NAME@` placeholder is left. Commit
afterward. Dependabot's
github-actions ecosystem opens the bumps afterward; the lag check fails closed in the meantime.

| file | what it is |
|---|---|
| caller-workflows/ci.yml | calls check.yml on pull requests and on each push to main; the push run is at the merge commit's SHA, which is what the release gate reads; a dispatch on main stands in for a lost push |
| caller-workflows/proofs.yml | calls proofs.yml on pull requests and on each push to main, same |
| caller-workflows/weekly.yml | calls weekly.yml on a Monday cron and on dispatch |
| caller-workflows/mutation.yml | calls mutation.yml on the repository's own weekday, three tries inside 08:00-13:00 UTC, and on dispatch |
| caller-workflows/fuzz.yml | calls fuzz.yml on a Tuesday cron and on dispatch; fuzzes nothing until the caller sets `public-crash-inputs: true`, which only a crate with no `unsafe` code does (crash inputs are public); see the template README |
| caller-workflows/release.yml | calls release.yml on dispatch |
| caller-workflows/label.yml | calls label.yml on pull request pushes and changes of the base branch |
| caller-workflows/hold.yml | calls hold.yml on pull request and label events |
| caller-workflows/ruled.yml | calls ruled.yml on label events |
| caller-workflows/arm.yml | calls arm.yml on pull request events through pull_request_target, with the release app's two secrets |
| caller-workflows/stale-pull-requests.yml | calls stale-pull-requests.yml every hour and on dispatch; labels a pull request quiet for three hours `stalled` and never closes one |
| caller-workflows/agent-review.yml | calls agent-review.yml on pull request and review events, merge groups and a dispatch; posts the `agent review` commit status; not a required check |
| .github/mutants-exempts | empty; a survivor goes here with a reason, or the full mutation run goes red |
| .github/coverage-exemptions | empty; a file that cannot run on the host goes here with a reason |
| .github/dependabot.yml | cargo and github-actions ecosystems, both weekly; each waits 7 days after a third-party release, and security updates and our own workflows do not wait |
| .github/pull_request_template.md | the `## Blocked on` prompt a draft needs, what changed and why, then the EXAMPLES and BUGS checks |
| .github/ISSUE_TEMPLATE/ | bug report and feature request forms, blank issues off |
| .github/shared-copy-exceptions | optional; a shared copy this repository keeps different, one line `<key> # <reason>` |
| .github/repository-settings.toml | the repository's own settings file, starting at `profile = "unpublished-crate"`; the repository edits it for its profile, description, topics and site |
| `CODEOWNERS` | the organization's maintainer team owns every path; the copy replaces `<organization>` and `<team>` with the organization and its `CRATE_WORKFLOWS_MAINTAINER_TEAM` value (https://github.com/partsfoundry/crate-workflows/blob/main/docs/organization-variables.md) |
| caller `weekly.yml` | forwards the `SETTINGS_TOKEN` secret to the template's weekly workflow, and grants `issues: write` for the weekly and compared-crates issues |
| `CONTRIBUTING.md` | that outside contributions are welcome, how they are reviewed, and that any tools may be used |
| `SECURITY.md` | what a security report means here, and private reporting |
| CHANGELOG.md | one line per release; the release gate reads nothing from it, people do |
| README-crate.md | the crate README's starting shape: the badge row under the title (fill in `<crate>` and `<rust-version>`), then its sections in the order every crate shares, including a "Building and testing" section that holds the commands, the Kani install, the proofs' cost and the falsification run |
| deny.toml | the cargo-deny policy: no skipped crate, no ignored advisory, git sources only on the project's organization |
| _typos.toml | the en-us locale for the typos step; add a word only with its reason, never to hide a misspelling |
| rustfmt.toml | the stable subset; the two unstable options are refused |
| .githooks/commit-msg | the Co-Authored-By trailer, required of every agent's commit |
| .githooks/lane-owner | refuses a commit, merge or push in a worktree whose open pull request's first line names another lane owner than `git config lane.owner`; does nothing when that is unset |
| .githooks/pre-commit, pre-merge-commit, pre-push | each runs `lane-owner` |
| docs/stranger-test.md | the stranger test record: the date and the tag or commit tested; starts at `Last run: none`, which a real publish's release gate refuses |
| docs/compared-crates.toml | not copied: a crate whose README gains a `## How it differs from` section adds it, listing each crate compared at the version read and the date (`helpers/compared_crates.py` states the format). The section links the file as `https://github.com/<org>/<repo>/blob/main/docs/compared-crates.toml`, because a relative link is dead on docs.rs and crates.io; the link is live once the file is on `main`. A README that splits under the prose cap moves the section to a page of its own and names that page at the top of the file, `comparison-section-file = "docs/how-it-differs.md"`; the check then reads the page instead of the README, and a page it cannot find fails naming the page and the key |

`shared-copies.toml` in the template lists the files and page parts a release carries. The
whole files are `.githooks/commit-msg`, `.githooks/lane-owner`, `.githooks/pre-commit`,
`.githooks/pre-merge-commit`, `.githooks/pre-push`, `.github/ISSUE_TEMPLATE/bug_report.yml`,
`.github/ISSUE_TEMPLATE/config.yml`, `.github/ISSUE_TEMPLATE/feature_request.yml`,
`.github/dependabot.yml`, `.github/pull_request_template.md` and `rustfmt.toml`. On
`docs/stranger-test.md` only the text before `Last run:` is shared, and in `CONTRIBUTING.md` only
the `## Git hooks` section is shared. The weekly `shared copies` job fails on a finding, and the
canary adoption runs `sync`. The template's arm workflow syncs the shared copies on a Dependabot
template bump to a release on main. For a repository before its base pin reaches that release,
bring the copies to the pinned release by hand: run
`python3 helpers/shared_copies.py sync --repo <crate> --template <template checkout at the pinned release>`.
A repository that must keep a shared copy different
lists it in `.github/shared-copy-exceptions` as `<key> # <reason>`, where `<key>` is the path or
`<path>:<heading>`. The repository owns `README-crate.md`, `CHANGELOG.md`, `CODEOWNERS`,
`deny.toml`, `_typos.toml`, `SECURITY.md`, `.gitignore`, `.github/accepted-words`,
`.github/coverage-exemptions`, `.github/mutants-exempts`, `.github/repository-settings.toml`,
`.github/shared-copy-exceptions`, all
`caller-workflows/`, and `## What the gates will ask of a change` in `CONTRIBUTING.md`. It keeps
`.gitignore` and the gates section because a crate states its own ignore rules and its own license.

The pull request template's `## Blocked on` heading is where a draft says what it waits for. The
body needs a line that begins `Blocked on:` with words after the colon, or `Blocked on: nothing`
when nothing blocks it; `check / supply-chain` refuses a draft without one. A `Blocked on:` line
inside an HTML comment does not count.

A copied repository carries no budgets file, and a job it measures above its default takes one line
with its reason.

A crate repository wires the hooks with `git config core.hooksPath .githooks`.

The caller workflow files fix the job ids (`check`, `proofs`, `weekly`, `mutation`, `release`, `label`, `hold`),
which is what makes the required-check names in the settings file stable: GitHub shows a called
reusable workflow's jobs as `<caller job id> / <job name>`, so `check / fmt` and friends resolve
exactly when the caller ids are these. The agent-review caller's job id is `agent-review`, while
the required-check context is the commit status `agent review`.

The README starts with a badge row under its title: check and proofs status on `main`, the license
and the minimum Rust version. `check / standalone` holds the row (`helpers/readme_badges.py` in the
template), and fails on a badge that links a repository that is neither the one running the check
nor the one `Cargo.toml` names, or a minimum Rust version that disagrees with `rust-version`. The crates.io and docs.rs badges come after the first publish, since
both answer "not found" before it: run `python3 <template checkout>/helpers/readme_badges.py
--add-published` in the crate's root and commit the two lines it adds. `check / standalone` and `weekly / crates.io badges`
are red until they are there, and red if they arrive before the publish; `check` skips that one
judgment with a notice when crates.io cannot be reached.
