# Changelog

Released history is in [CHANGELOG-archive.md](CHANGELOG-archive.md).

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. This file keeps `## Unreleased` and the newest two
releases. Releases `v16` to `v23` are readable at their tags in
[the release tags](https://github.com/partsfoundry/crate-workflows/tags), and releases up to `v15`
are in [CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

- `script/check-settings` compares each required status check name with the job names in the
  repository's newest completed run of the workflow that supplies it, and reports a required check
  that no job in that run reports. On a public repository the three Actions reads answered 200 to a
  GitHub App installation token without Actions read (measured 2026-12-20). On a private repository
  an installation token of the same App with the same grant, minted for that repository, answered
  403 `Resource not accessible by integration` to the workflows read, the runs read and the jobs
  endpoint. Measured 2026-12-21; no completed run exists. With that token the comparison does not
  run: the workflows read is refused for every workflow, with one notice each. Neither a public
  repository with a `SETTINGS_TOKEN` (a fine-grained personal access token) without Actions read
  nor a public repository with the weekly job's `github.token` fallback (contents: read) was
  measured. The measuring session held no fine-grained personal access token. An Actions secret's
  value cannot be read. A `github.token` exists only inside a running job. A run read the token
  cannot make prints a notice and skips that workflow for the run.

## v35 (2026-12-21)

- `helpers/falsify.py --record --weakening` now accepts a unified diff with no `diff --git`
  line, and one whose `+++` line carries a timestamp (#372).

- `helpers/falsify.py --loom --record` replays the loom model under `--cfg loom` and writes the
  patch only when the model turns red; it looked the model up among the Kani harnesses and
  refused every loom model unless `--no-replay` was passed (#371).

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
- `script/apply-settings` and `script/check-settings` refuse a Cargo workspace of several members
  when no `--member` is passed, naming every member the root `Cargo.toml` declares. A one-member
  workspace and a single-crate repository are not refused, and a glob member is still refused on
  its own.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
