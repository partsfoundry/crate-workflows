# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

Changes for the next release are in changelog.d/.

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

## v39 (2026-12-27)

### Shared copies in a release bump

- `shared-copies.toml` lists the whole files and page parts a release carries, and `helpers/shared_copies.py` checks or syncs them.
- `.github/shared-copy-exceptions` lets a repository keep a shared copy different with a reason.
- `weekly / shared copies` warns when a shared copy differs from the pinned release.
- `canary adopt` moves the shared copies with its adoption pull request; a Dependabot template bump does not yet.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
