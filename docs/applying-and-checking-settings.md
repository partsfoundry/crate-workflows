## Applying and checking settings

Run both scripts from a Linux checkout of this repository, with `gh` authenticated. Before the
first push, run:

```sh
script/apply-settings <owner/name> [--crate NAME] [--cargo-toml PATH] [--member CRATE]... [--dry-run] [--repository-settings PATH]
```

The first push must wait for this: the Actions allowlist rejects a run that arrives before it.
Before `apply-settings`, the root `Cargo.toml` needs a `description`, or
`.github/repository-settings.toml` needs one (fallback: a `descriptions` entry in
`settings/repository-settings.json`); `apply-settings` refuses a crate with none of them.
Each script reads the repository's own `.github/repository-settings.toml` from its default branch
and prints `settings source: <label>`; the tables in `settings/repository-settings.json` are the
fallback until removed. `--repository-settings PATH` (provisional) reads a local file for a
repository with no default branch yet.
`apply-settings` merges `settings/repository-settings.json` for the repository's owner, reports
every API refusal, and exits 1 with the list of what a person still owes. It never skips a setting.
`script/check-settings <owner/name> [--member CRATE]... [--crate NAME]` reads the live settings
back and fails on any difference. The weekly `settings-drift` job runs the same check with
`SETTINGS_TOKEN`.
A Cargo workspace repository of several members passes each crate with `--member`: both scripts
refuse such a workspace without it, naming the members they read from the root `Cargo.toml`.
The homepage rule applies to every profile that judges metadata, which is all four. `--crate NAME`
names the package whose crates.io entry decides it, defaulting to the repository name.
`apply-settings` sets the homepage, including the empty string that clears a wrong docs.rs link,
and `check-settings` reports any difference. When crates.io cannot be asked, both print a notice
and skip the homepage for that run rather than guess.
[docs/known-limitations.md](known-limitations.md) records that a first publish does not set
the homepage yet. Neither script reads team membership, App installation or the organization fork
approval policy.
`check-settings` also compares each required check with the job names in the newest completed run
of its workflow and reports any required check no job reports. On a public repository the three
Actions reads answered 200 to a GitHub App installation token without Actions read (measured
2026-12-20); a `SETTINGS_TOKEN` without Actions read and the weekly `github.token` fallback
(contents: read) were not measured. On a private repository an installation token of the same App
and grant, minted for that repository, answered 403 `Resource not accessible by integration` to the
workflows, runs and jobs endpoints. Measured 2026-12-21; no completed run exists. With that token no
required check is compared: the workflows read is refused. When a read is refused, the run prints a
notice and skips the comparison for that workflow's required checks.

