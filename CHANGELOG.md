# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

- The crate pull request template shows a `## Blocked on` heading and says what the draft check
  wants; a crate that copied the template earlier takes the new text by hand.
- A repository's homepage follows one rule. An entry in the settings file's `own_sites` table is
  used as it stands; otherwise a package on crates.io whose `repository` field names the repository
  takes `https://docs.rs/<package>`; every other repository has the empty homepage.
  `helpers/settings_homepage.py` (provisional name) holds the rule with its selftest,
  `settings/repository-settings.json` declares `basalt` at `https://basalt.nifeos.org`, and
  `script/check-settings` and `script/apply-settings` judge and set the value for every profile
  that judges metadata, including the empty string that clears a wrong docs.rs link.
  `script/settings-census` asks whether a crate-profile row's package name belongs to the
  repository. A first publish does not set the homepage yet;
  [docs/known-limitations.md](docs/known-limitations.md) records why.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
