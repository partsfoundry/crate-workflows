## Known limitations

- Names are provisional: this repository's name, the workflow names, and the release cadence
  wait for calef's naming pass. The team slug is ruled (`crate-maintainers`), and the organization's
  `CRATE_WORKFLOWS_MAINTAINER_TEAM` variable carries it (legacy fallback: the settings team slug
  until the removal step; [docs/organization-variables.md](organization-variables.md)).
- The required-check names above describe what GitHub shows for cross-repository reusable workflow
  calls. The canary repository's runs are the evidence; if GitHub names the checks
  differently, this section and the ruleset in the settings file are both wrong until they match.
- `check / tests (32-bit)` tests one 32-bit target, `i686-unknown-linux-musl`. It is little-endian
  and aligns `u64` to 4 bytes, so a defect that needs another byte order or alignment is not found.
  A crate whose tests compile C code needs a 32-bit C compiler, which the job does not install.
- The coverage floor here is 85, matching nife's current floor.
- The semver baseline is the newest `v<x>.<y>.<z>` tag before the commit, pre-release tags
  included (`helpers/semver_baseline.py`), so a crate not yet on crates.io has one; a package
  renamed since that tag is compared under its new name (`helpers/semver_renamed.py`). With no tag
  a crate that may be published is compared against the last published version; a crate that may
  not be published has no baseline, so nothing counts as major. A pre-release is checked as minor
  (`helpers/semver-run.sh`).
- `weekly / semver` is a report: a semver break between releases is deliberate waiting, so it
  never fails a release. The per-pull-request semver rule in the labeler is the one that holds a
  merge.
- The stranger-test release gate compares the public interface through the rustdoc JSON census:
  each public name with a fingerprint of its declaration. It does not see a change to an auto
  trait, or to an implementation of a trait of this crate for a type of another crate. It cannot
  tell apart two local types of one name that both sit behind private modules. An item whose value
  comes from `env!("CARGO_PKG_VERSION")` changes its fingerprint with the version, and a constant
  computed by a private `const fn` does not show a change to that function's result. The census
  builds the library target, so the release of a crate with only `src/main.rs` fails.
- The semver rule reads build code from tracked manifests and `.cargo` configuration files.
  `.cargo/mutants.toml` is not read as Cargo configuration. A file that unchanged build code reads
  or includes from elsewhere is not detected. Unchanged build code, and an unchanged configuration
  file or a program it names, still takes effect in the `semver` job. A dependency from outside the
  repository is not read, so a new or moved one can run its own build code in the `semver` job. A
  configuration file or program outside a `.cargo` directory is not detected.
  cargo-semver-checks applies the lint levels that the pull request's manifests set, so a level of
  `allow` there hides that break from this rule.
- `check / standalone` skips a stranger run report in four checks only. The vocabulary and spelling
  checks skip all of `docs/stranger-test-runs/`. The service-model prose and link checks skip only
  `docs/stranger-test-runs/YYYY-MM-DD.md`, so another file name there is still read. A report with a
  line that opens with an SPDX marker for a license the crate's `license` field does not name still
  fails the job.
- `weekly / settings-drift` reads the rulesets and environments APIs, which need repository
  Administration read-only. The GITHUB_TOKEN cannot carry that scope: GitHub's parser refuses
  `administration` in any `permissions` block, at the workflow level as well as the job level
  (this repository's first selftest runs are the evidence). The check authenticates as the
  caller's `SETTINGS_TOKEN` secret instead, a fine-grained personal access token (PAT) with that
  scope, the repository `Variables: read` permission and Code scanning alerts: read. The Variables
  permission lets `check-settings` read the organization facts and report repository overrides
  ([docs/organization-variables.md](organization-variables.md)). The Code scanning alerts
  permission lets it read `security/code_scanning`; a failed read is an unread finding, and
  `apply-settings` does not apply it. The secret is stored once as an organization secret. Until
  it exists, the job is red on its 403 with instructions. The merge settings
  (`allow_merge_commit` and the other five) are returned only to a caller with push access, so the
  PAT also needs Contents read and write; without it each one is an "unreadable" finding naming
  that scope, not a mismatch.
- `check-settings` compares each required check name with the job names in the newest completed run
  of the workflow that supplies it. On a public repository the three Actions reads that comparison
  makes answered 200 to a repository-scoped GitHub App installation token with contents read, issues
  write and metadata read (measured 2026-12-20 on `partsfoundry/device_tree_blob`). On a private
  repository an installation token of the same App with the same grant, minted for that repository,
  answered 403 `Resource not accessible by integration` to the workflows read, the runs read and the
  jobs endpoint. Measured 2026-12-21; no completed run exists. With that token the comparison does
  not run: the workflows read is refused for every workflow, with one notice each. Neither a public
  repository with a `SETTINGS_TOKEN` (a fine-grained personal access token) without Actions read nor
  a public repository with the weekly job's `github.token` fallback (contents: read) was measured.
  When a read is refused, the run prints the notice and skips the comparison for that workflow's
  required checks.
- `script/settings-list` (provisional name) needs `gh` and a token that reads every named
  repository. Member names come from the directory names in the root `Cargo.toml`, while the weekly
  job uses package names, so a repository where they differ is put apart. The required checks of a
  missing or disabled ruleset are read from the release's settings file with this checkout's
  helpers. Only the newest 100 completed runs on the default branch are searched. Workspace members
  that are a glob need `--members`. A repository put apart needs a person or a later list. The
  consumer's tools own the one issue.
- `script/apply-approved-settings` (provisional name) needs `gh` and a person with administration
  rights. It applies repositories in list order and keeps going after a refusal or failure, then
  exits 1. The backup holds only the rulesets, not labels, environments, actions, metadata, team or
  App settings. A rerun into the same backup directory refuses an existing backup file rather than
  overwrite it. It does not revert settings already applied when a later step fails. A repository
  whose settings change between the comparison and the apply is caught by the recheck. That
  recheck dispatches nothing but cannot undo the apply. After a failed dispatch the same list
  refuses the repository as now clean, so the person runs `gh workflow run <file> --repo <repo>`
  by hand. After a failed apply or recheck, the person makes a new list and has it approved. The
  release-notes section is a later part (partsfoundry/crate-workflows#653).
- Publishing for real needs the trusted publisher configured on crates.io for the crate and
  repository pair, which needs calef's crates.io account. Until then only `dry-run` rehearsals
  run.
- A rehearsal of a crate with `publish = false` stands in for an unpublished dependency only when
  its repository belongs to one of the repository's own organizations, named by
  `CRATE_WORKFLOWS_OWN_ORGANIZATIONS`. Once an organization such as `example` sets that variable,
  it counts. For the organizations the settings file names,
  `helpers/organization_variables.py` supplies `nifeos,partsfoundry` as the legacy fallback until
  the removal step ([docs/organization-variables.md](organization-variables.md))
  (`helpers/unpublished_siblings.py`). A dependency outside those organizations needs a published
  release first.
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
- `proofs.yml`, like the `falsify-targets` job of this repository's `selftest.yml`, retries only the
  Kani release bundle download of `cargo kani setup` (`helpers/kani-setup-retry.sh`). A failed
  `cargo install` of kani-verifier, or a failed download of the Rust toolchain that setup installs,
  still fails the job, and so does a bundle download that fails four times. No gate checks the string
  the retry matches, `Failed to download Kani release bundle`, so whoever merges a bump of
  `.kani-version` checks that the new kani-verifier still prints it.
- The fork pull request approval policy is organization state, and nothing here can set or read
  it. The org Actions endpoints answer 403 to a non-admin token; the fork-policy path answers
  Not Found (measured 2026-10-16). Set it once in the org's Actions settings. A public
  repository's default is approval for first-time outside contributors only.
- Tag rules: the tags ruleset is a tag-target ruleset on every tag (`~ALL`: creation, update,
  deletion), because a push-target ruleset refuses ref_name conditions ("Target ref_name is not
  supported for push rulesets"). Its only bypass actor is the release app named by the
  organization's `CRATE_WORKFLOWS_APP_SLUG` value and its numeric
  `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID` value, which the release workflow's `tag` job
  authenticates as. The legacy fallback is the settings app slug and actor id until the removal
  step ([docs/organization-variables.md](organization-variables.md)). The GitHub Actions integration is refused as a bypass
  actor ("must be part of the ruleset source or owner organization"), so `github.token` cannot
  tag. The app is accepted as a bypass actor only once it is installed on the repository. Measured
  on the canary 2026-10-17: a repository-level tag ruleset is accepted, a hand-made tag that
  the ruleset names is refused (422).
- A `Name:` block is read as form, and the parenthetical after the date is never read, so `(UTC)`
  and `(calef, issue#95)` are the same text to `helpers/name_block.py`. A block that names a
  timezone records that a ruling exists without saying who made it. Requiring `<who>, <where>` is a
  grammar change in `nifeos/record` and this repository does not make it. The same reads hold at
  the merge, where `check / standalone` reports the record and refuses nothing.
- The census is the crate that the release runner's target compiles, with every feature on and no
  `cfg(test)` and no `cfg(kani)`. A `pub` item behind `#[cfg(target_arch = ...)]` for another
  architecture is outside it. A build per target is not in the release path.
- Every crate that pins the template at or after the release that carries this gate refuses its
  next publish until its public names carry `ratified` blocks. That is the ruling of 2026-12-15
  working, not a defect: there is no per-crate switch and no default-off period, and the remedy is
  to ratify the names the refusal lists and re-dispatch at the same commit. The retrofit is one
  pull request per crate, in the exposure order the issue records.
- A feature name, a `[[bin]]` name, a dependency's re-exported path and an item a macro emits into
  another crate are not in this gate. The first two are ratified in the manifest's review, the
  third is another crate's contract, and the fourth belongs to that crate's gate.
- A first publish does not set the repository homepage yet. The rule makes a repository whose
  package is on crates.io, with its `repository` field naming this repository, take
  `https://docs.rs/<package>`. The `publish` job holds `contents: read` and `id-token: write` only,
  and updating a repository's homepage needs Administration write, which `GITHUB_TOKEN` cannot
  carry; widening the release App's token to carry it is a credential change, not a clean addition.
  Run `script/apply-settings` after the first publish until a later change carries the homepage
  into the release run.
- A repository adopts the sync on the first template bump after its base pin reaches the release
  that carries the arm workflow's `sync` job; the previous pin's arm workflow judges that bump
  before the sync can run. To bring a repository's copies to the release it pins by hand, run
  `python3 helpers/shared_copies.py sync --repo <crate> --template <template checkout at the pinned release>`.
  A bump grouped with a third-party action is not synced and needs the manual `sync`.
- The first canary adoption is judged by the canary's previous pin, which does not know the shared
  copies, so a person merges it.
- A bump to a release that adds a shared copy is not armed. The previous release's manifest does
  not name the new path, so the pull request goes to dependency review.
- `CONTRIBUTING.md` sections that `shared-copies.toml` does not list, and `SECURITY.md`, are
  repository-owned and never synced.

## The template's own settings

`.github/repository-settings.toml` gives this repository the profile `not-rust`. The profile leaves
features, merging, topics, the environment and rulesets to this repository, and `script/check-settings
partsfoundry/crate-workflows` prints each as declined. It then reports three differences, and each is
a choice this repository made:

- `actions`: every action and workflow is allowed, because the selftests call the actions they need.
- `actions approval_policy`: `first_time_contributors` is this repository's own policy, not the
  crate policy.
- `actions allowlist`: with every action allowed there is no allowlist to read.

Do not run `script/apply-settings` on this repository. It leaves the rulesets alone, but it would
replace these three settings with the crate policy, and give the team named by
`CRATE_WORKFLOWS_MAINTAINER_TEAM` (legacy fallback: `crate-maintainers` until the removal step;
[docs/organization-variables.md](organization-variables.md)) maintain access, which
`script/check-settings` does not read. A reader who runs `script/check-settings
partsfoundry/crate-workflows` should expect these three differences, and its exit code 1.
