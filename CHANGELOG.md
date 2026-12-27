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

## v39 (2026-12-27)

### Shared copies in a release bump

- `shared-copies.toml` lists the whole files and page parts a release carries, and `helpers/shared_copies.py` checks or syncs them.
- `.github/shared-copy-exceptions` lets a repository keep a shared copy different with a reason.
- `weekly / shared copies` warns when a shared copy differs from the pinned release.
- `canary adopt` moves the shared copies with its adoption pull request; a Dependabot template bump does not yet.

## v38 (2026-12-26)

- `label.yml`'s dependency rule reads a git dependency on a nifeos or partsfoundry repository pinned by a release `tag`, with or without a `version`, as it reads one pinned by `rev`. A `branch`, any other `tag`, a `tag` on a foreign repository, and an entry naming both `tag` and `rev` stay findings (#576).

- `scaffold/deny.toml` states the tag-or-`rev` source rule. A git dependency is pinned by `tag` to a
  release tag when the crate has one, and by `rev` to a commit that has landed on its repository's
  main only while it has no release tag (#564).

- `docs/weekly-fuzz-run.md` no longer tells the owner of a crate moved by nife's `script/crate-move`
  to move its seeds by hand. The script stages them in `fuzz/seeds/<target>/` (#544).

- The blocked sweep's log line for a draft says that no visible `Blocked on:` line names a blocker
  (#541).

- `scaffold/CONTRIBUTING.md` links the shared workflows and lists the commands that check a change
  locally, and `scaffold/README.md` says the stale sweep labels a pull request quiet for an hour
  (#541).

- The release gate's own-dependency check reports a dropped response from crates.io as an answer it
  could not get, in place of a traceback (#541).

- `script/settings-census` reads each public repository's `.github/repository-settings.toml`, with
  the table row as a fallback that must agree while it exists. It fails for a missing file, an
  unclassified repository and an unreadable, invalid or differing file, and prints each profile's
  count and each repository that is not a crate (#534).

- The architect labeler holds a pull request that deletes `.github/repository-settings.toml`, adds a first file that does not match its table row, changes the profile other than `unpublished-crate` to `published-crate`, or adds an `actions_allowed` pattern (#534).

- `script/apply-settings` and `script/check-settings` read a repository's own
  `.github/repository-settings.toml` from its default branch, fall back to its row in
  `settings/repository-settings.json`, and print `settings source: <label>`.
  `--repository-settings PATH` (provisional) reads a local file for a repository with no default
  branch yet. `check-settings` fails when the profile contradicts the root `Cargo.toml` (#534).

- `check / tests (32-bit)` is a required check in `settings/repository-settings.json`, twelve in
  all. GitHub reports the job skipped when a caller sets `test-32-bit: false`, and a skipped
  required check counts as passed, so that caller still merges. Run `script/apply-settings` from
  this release on a repository only after its pin is at this release and the job is green or
  skipped there. Applied earlier, the check can hold its merges. The weekly settings drift job is red
  from the pin bump until the settings are applied (#514).

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
