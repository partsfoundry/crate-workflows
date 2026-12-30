# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

Nothing yet.

## v41 (2026-12-30)

- `arm.yml` counts a repository whose owner is in `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` as
  ours. It takes a `withhold` input that withholds arming without adding the dependency-review
  label. It takes an `environment` input, under which a caller also passes the environment's
  `AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY` secrets by name. An adopter sets
  `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` before it takes this release, or `arm.yml` fails and
  names it.

- `helpers/name_census_json.py` reads rustdoc JSON format 62, which nightly 2026-12-30 writes, so
  the census selftest and the release gate's census pass on that nightly.

- The label palette names `needs-orchestrator` (`aa7700`) and moves `needs-maintainer` to `cc5500`:
  `script/check-settings` reports neither as unnamed, and a labels-only repair recolors each where a
  repository already has it (#614).

- The architect label rules allow a tag pin on a repository of the organization's
  `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` or one `organization.owns` counts. An organization the
  legacy settings do not name sets that variable, or the labeler holds the pull request. A fork
  pull request there is judged with empty own organizations.

- The crates.io owner and sibling organization readers in the release workflow come from the
  organization's `CRATE_WORKFLOWS_CRATES_IO_OWNERS` and `CRATE_WORKFLOWS_OWN_ORGANIZATIONS`
  variables, with legacy fallback for an organization the legacy settings name.

- A Dependabot template bump to a release on main brings the shared copies with it. They arrive in
  one app commit on the bump branch. `shared-copies.toml` names them. That commit is judged by
  content. Each changed shared copy must equal what `sync` produces for the pinned release. A
  changed workflow may move only template pin lines. A difference goes to dependency review. A
  failed `sync` job leaves the pull request unarmed. `weekly / shared copies` now fails on a
  finding. partsfoundry/crate-workflows#642 lists the callers that must run `sync` by hand once.

- `scaffold/` and `shared-copies.toml` no longer carry the Work and escaped-defect issue forms.
  Agents use the forms of nifeos/agent_workflow (nifeos/agent_workflow#922).

## v40 (2026-12-28)

- `helpers/unsafe_scan.py` passes a crate whose `Cargo.toml` sets `unsafe_code = "forbid"` under
  `[lints.rust]` without a search, as it does for `#![forbid(unsafe_code)]` in every crate root
  (#612).

- `settings/repository-settings.json` adds `Swatinem/rust-cache@*` to nifeos/nife's allowed
  actions, so a selected-actions allowlist admits the cache step nife's workflows call (#609).

- `register_names` keeps an exemption live while its file holds the refused name.
  One exemptions file now serves every crate of a workspace (#608).

- `helpers/check_census.py --file-issue` opens or updates one checklist issue in
  partsfoundry/crate-workflows with a line for each refused caller, and files a caller's own
  issue when `--own-issue` names it; `docs/release-path.md` states the rule for a census and for
  `check / tests (32-bit)`.

- The label comment and the hold message name `ruling.py release` for a ruling that is already given.

- `helpers/organization_variables.py` takes GitHub Actions organization variables and falls back only
  for the organizations the legacy settings name. It refuses a missing, empty or malformed variable
  with the variable, organization and documentation page named, and reads repository overrides
  over organization values through the API; no workflow or script uses the reader yet.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
