## Repository configuration

`settings/repository-settings.json` holds the configuration of a crate repository, not of this
template, whose own differences live in `docs/known-limitations.md`. It covers features and merge
behavior. It also covers the two
rulesets, the `crates-io` environment with a person as required reviewer, security features, Actions
permissions, team and app access, metadata and labels. `script/apply-settings` applies it to a repository with `gh api`. When the API refuses a setting, the script reports it and fails, never skipping it. `script/check-settings` reads the live settings
back and fails on any difference. `script/settings-list` (provisional name) lists each
repository's settings differences at the release it pins and puts apart what must not be applied
yet. The command, its output, the approved-list JSON and the apart rules are in
[applying-and-checking-settings.md](applying-and-checking-settings.md). A repository's description is its Cargo.toml `description`; a crate without one fails. Its homepage follows one rule: the `site` key in the repository's `.github/repository-settings.toml` is used as it stands; otherwise a package on crates.io whose `repository` field names this repository takes `https://docs.rs/<package>`; every other repository has the empty homepage. A first publish does not set it yet; [docs/known-limitations.md](known-limitations.md) says what to run. The weekly `settings-drift` job runs the check, so a hand edit is a red run. `script/check-settings` also reads `security/code_scanning`, which is on when default setup is configured or a code scanning analysis exists. A failed read is an unread finding, and `apply-settings` does not apply it. `SETTINGS_TOKEN` needs Code scanning alerts: read for that read. The scheduled check of repositories without a weekly settings check and its tokens are in [applying-and-checking-settings.md](applying-and-checking-settings.md#the-scheduled-settings-check).

A repository's own settings live in `.github/repository-settings.toml` (provisional path), read
from the default branch by `helpers/repository_settings.py` (provisional name). It is the only
source of the profile, description, topics and site; a repository with no file is unclassified.
The labeler also reads it for its own-crate check (`helpers/own_crates.py`).
`script/apply-settings` reads a local file with `--repository-settings PATH` (provisional)
when the repository has no default branch yet. `script/check-settings` reports the source it read,
refuses an unclassified repository and fails when the profile contradicts the root `Cargo.toml`.

An organization's maintainer team, release App, tag bypass actor, environment reviewers, crates.io
owners and own organizations come from the six GitHub Actions organization variables of
[docs/organization-variables.md](organization-variables.md). A second organization sets those six
variables and changes nothing in this repository. The legacy values in
`settings/repository-settings.json` and `helpers/crates-io-owners.txt` remain the fallback until
the removal step. `helpers/organization.py` (provisional name) reads the template identity and the
trusted release Apps at run time.

`script/lint` refuses the five retired tables (`kinds`, `descriptions`, `extra_topics`,
`own_sites` and `overrides`) in `settings/repository-settings.json`, and it refuses any tracked
file outside the changelog and `docs/stranger-test-runs/` that names an `nifeos/<name>` or
`partsfoundry/<name>` repository that `helpers/consumer_names.toml` does not allow with a reason.
Test data and examples use invented organizations.

A crate repository keeps three architect rules. The first is a dependency new to the crate's graph.
A dependency is approved as one of our own crates at run time only when the dependency repository's
`full_name`, read from GitHub, has an owner in one of our organizations and its
`.github/repository-settings.toml` gives a crate profile. For a
plain crates.io requirement, crates.io has the package from that repository with only owners in
`CRATE_WORKFLOWS_CRATES_IO_OWNERS` (`helpers/own_crates.py`). A failed or missing answer holds the
dependency.
The second is a breaking change cargo-semver-checks reports against the previous release tag. The
third is a change to its `.github/repository-settings.toml` that deletes the file, adds a file for
the first time, changes the profile other than `unpublished-crate` to `published-crate`, or adds an
`actions_allowed` pattern. The semver rule holds
only a break the pull request introduces. It checks the merge base against the same tag; a break
already on the base branch had its own pull request and ruling, so the rule does not hold a later
one. A diff that touches no `.rs` file (build scripts included) and no `Cargo.toml` does not run
the tool. `Cargo.lock` is not in that filter: a dependent resolves its own lockfile, and the tool
reads only the crate's own items. A pull request that the semver rule cannot judge goes to a
person: the report is empty, or build code changed. A crate with no baseline stays nothing major
yet. Everything else
nife's labeler watched (the application binary interface (ABI) surface, the spawn protocol, the syscall errors, the decisions
tree) lives in nife and stays there.

