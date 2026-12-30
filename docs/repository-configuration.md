## Repository configuration

`settings/repository-settings.json` holds the configuration of a crate repository, not of this
template, whose own differences live in `docs/known-limitations.md`. It covers features and merge
behavior. It also covers the two
rulesets, the `crates-io` environment with a person as required reviewer, security features, Actions
permissions, team and app access, metadata and labels. `script/apply-settings` applies it to a repository with `gh api`. When the API refuses a setting, the script reports it and fails, never skipping it. `script/check-settings` reads the live settings
back and fails on any difference. `script/settings-list` (provisional name) lists each
repository's settings differences at the release it pins and puts apart what must not be applied
yet. The command, its output, the approved-list JSON and the apart rules are in
[applying-and-checking-settings.md](applying-and-checking-settings.md). A repository's description is its Cargo.toml `description`; a crate without one fails. Its homepage follows one rule: an entry in the file's `own_sites` table is used as it stands; otherwise a package on crates.io whose `repository` field names this repository takes `https://docs.rs/<package>`; every other repository has the empty homepage. A first publish does not set it yet; [docs/known-limitations.md](known-limitations.md) says what to run. The weekly `settings-drift` job runs the check, so a hand edit is a red run.

A repository's own settings live in `.github/repository-settings.toml` (provisional path), read
from the default branch by `helpers/repository_settings.py` (provisional name). The tables in
`settings/repository-settings.json` are the fallback, and they must agree with the file while both
exist. `script/apply-settings` reads a local file with `--repository-settings PATH` (provisional)
when the repository has no default branch yet. `script/check-settings` reports the source it read,
refuses an unclassified repository and fails when the profile contradicts the root `Cargo.toml`.

Its `template` block names the organization this template serves, the repository whose workflows
callers pin, and the exact repositories elsewhere that count as ours. The `app` slugs name the
trusted release Apps. `helpers/organization.py` (provisional name) reads both at run time, so a
second organization changes the settings values and no helper.

A crate repository keeps three architect rules. The first is a dependency new to the crate's graph.
The second is a breaking change cargo-semver-checks reports against the previous release tag. The
third is a change to its `.github/repository-settings.toml` that deletes the file, adds a first file
that does not match its table row, changes the profile, or adds an `actions_allowed` pattern. A
profile change from `unpublished-crate` to `published-crate` is allowed. The semver rule holds
only a break the pull request introduces. It checks the merge base against the same tag; a break
already on the base branch had its own pull request and ruling, so the rule does not hold a later
one. A diff that touches no `.rs` file (build scripts included) and no `Cargo.toml` does not run
the tool. `Cargo.lock` is not in that filter: a dependent resolves its own lockfile, and the tool
reads only the crate's own items. A pull request that the semver rule cannot judge goes to a
person: the report is empty, or build code changed. A crate with no baseline stays nothing major
yet. Everything else
nife's labeler watched (the application binary interface (ABI) surface, the spawn protocol, the syscall errors, the decisions
tree) lives in nife and stays there.

