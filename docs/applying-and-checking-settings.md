## Applying and checking settings

Run both scripts from a Linux checkout of this repository, with `gh` authenticated. Before the
first push, run:

```sh
script/apply-settings <owner/name> [--crate NAME] [--cargo-toml PATH] [--member CRATE]... [--org-variable NAME=VALUE]... [--dry-run] [--repository-settings PATH]
```

The first push must wait for this: the Actions allowlist rejects a run that arrives before it.
Before `apply-settings`, the root `Cargo.toml` needs a `description`, or
`.github/repository-settings.toml` needs one; `apply-settings` refuses a crate with none of them.
Each script reads the repository's own `.github/repository-settings.toml` from its default branch
and prints `settings source: <label>`; the file is the only source of the profile, description,
topics and site, and a repository with no file is unclassified. `--repository-settings PATH`
(provisional) reads a local file for a repository with no default branch yet.
`apply-settings` merges `settings/repository-settings.json` for the repository's owner, reports
every API refusal, and exits 1 with the list of what a person still owes. It never skips a setting.
`script/check-settings <owner/name> [--member CRATE]... [--crate NAME] [--org-variable NAME=VALUE]...` reads the live settings
back and fails on any difference. The weekly `settings-drift` job runs the same check with
`SETTINGS_TOKEN`, which needs `Variables: read` and Code scanning alerts: read.
`check-settings` reads `security/code_scanning` as on when default setup is configured or a code
scanning analysis exists. A failed read is an unread finding, and `apply-settings` does not apply it.

Organization facts come from [docs/organization-variables.md](organization-variables.md) in this
order: explicit `--org-variable NAME=VALUE`, environment, repository variable, organization
variable and the legacy fallback. The legacy values in `settings/repository-settings.json` and
`helpers/crates-io-owners.txt` remain the fallback until the removal step. An unknown or malformed
`--org-variable` exits 2. `--labels-only` resolves no organization facts. When the variable read
fails, `apply-settings` prints one `::notice::apply-settings: variables unreadable: <error>` line
and continues from what it has. `check-settings` appends the finding `variables unreadable
on <repo>: <error>; SETTINGS_TOKEN needs the repository Variables: read permission to read the
organization facts and report repository overrides`. A `VariableError` prints `apply-settings:
<e>` and exits 1, or `check-settings: <e>` and exits 2. For each repository variable that overrides
an organization variable, `check-settings` prints one `::warning::check-settings: repository
variable <NAME> on <repo> overrides the organization variable; the repository value wins (see
<DOCS_URL>)` line and does not fail on it.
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

## The scheduled settings check

`.github/workflows/settings-watch.yml` (provisional name `settings watch`) checks every public
unarchived repository of the organizations named by `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` that has no
weekly settings check of its own. It runs Mondays at 05:10 UTC and on `workflow_dispatch`; a push
to `main` that changes the workflow, `helpers/settings_watch.py`, `script/check-settings` or
`settings/repository-settings.json` runs the `settings_watch.py` and `check-settings` selftests,
which need no secret. A repository with an active workflow job that calls
`partsfoundry/crate-workflows/.github/workflows/weekly.yml@` without `settings-drift: false` or
`caller-checks: false` is skipped. A public repository without
`.github/repository-settings.toml` is reported as unclassified. An unread settings file, workflow
list, workflow file or `check-settings` run is reported as unread, and the run exits 1.

The watch keeps one issue labeled `settings-drift` in this repository, marked
`<!-- settings-watch -->`. It opens or updates the issue while any difference or unread line
remains and closes it with a comment when none does. A rewrite keeps triage text above the marker
and adds one comment when the rows change. The template repository is judged like any other; its
three documented differences are left out.

Create two repository secrets on `partsfoundry/crate-workflows` (provisional names):
`SETTINGS_WATCH_TOKEN_NIFEOS` and `SETTINGS_WATCH_TOKEN_PARTSFOUNDRY`. Each holds a fine-grained
personal access token (PAT) whose resource owner is that organization, for all its repositories.
Each PAT needs Administration read-only, Contents read and write, Actions read, Variables read and
Code scanning alerts: read. The helper reads `SETTINGS_WATCH_TOKEN_` followed by the organization
name in upper case. The workflow uses the tokens only for reads and files its issue with
`github.token` and `issues: write` on this repository. A missing or empty secret fails a scheduled
or dispatched run red and names it; a push run needs no secret and passes while the tokens are
absent. The weekly `settings-drift` job's `SETTINGS_TOKEN` also needs Code scanning alerts:
read, because `script/check-settings` reads `security/code_scanning`.

## Listing settings differences at the pinned release

`script/settings-list` (provisional name) reads each named repository's default branch and finds
the `weekly.yml` call that pins a release of the template. It checks out that release and runs
that release's own `script/check-settings`. The command only reads and compares; it changes
nothing on GitHub.

```sh
script/settings-list example/example_crate --output approved.json
```

The command prints one progress line for each repository to standard error. The output begins
with the marker `<!-- settings-list: <template> -->`. The consumer's tools put the text on one open
issue, rewritten and never repeated, with the question for calef. This repository does not name its
consumers (partsfoundry/crate-workflows#534), so repositories arrive as arguments or in a file
named by `--from FILE`.

```
<!-- settings-list: partsfoundry/crate-workflows -->

Settings to approve (1):

- example/example_crate (v38, a1b2c3d4e5f6):
  - metadata.description: file says 'Example crate', repository has 'Old description'

Question for calef: approve applying these settings? The approved list records each repository's pinned release and its differences; the apply command refuses a repository that has changed since.

Approved list: sha256 0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f
```

A repository whose root `Cargo.toml` has a glob member goes apart and asks for `--members
OWNER/NAME=PACKAGE[,PACKAGE...]`, the only case that needs the option. The value is passed as
given, and every `--members` name must be one of the named repositories or the command exits 2.

```sh
script/settings-list example/example_workspace --members example/example_workspace=member_a,member_b --output approved.json
```

With `--output FILE`, the command writes the approved-list JSON with two-space indent and a
trailing newline. It prints `Approved list: sha256 <digest>` of those bytes. Without `--output`,
the line says the list was not written. The JSON has `version`, `generated_at`, `template`,
`repositories` for repositories with differences and `apart` for repositories that must not be
applied yet. Each repository entry records `repo`, `tag`, `sha`, `members`, `differences` and, for
an apart entry, `reasons`. A clean repository is in neither list.

```json
{
  "version": 1,
  "generated_at": "2026-12-30T11:30:00Z",
  "template": "partsfoundry/crate-workflows",
  "repositories": [
    {
      "repo": "example/example_crate",
      "tag": "v38",
      "sha": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
      "members": [],
      "differences": [
        "metadata.description: file says 'Example crate', repository has 'Old description'"
      ]
    }
  ],
  "apart": []
}
```

A repository goes apart when applying the release's settings does not repair a difference. These
differences are unrepairable:

- a label outside the palette;
- an environment the profile says the repository has none of;
- a profile finding;
- a read that was unreadable;
- a required check no job in the most recent run of its workflow reports;
- a description refusal rather than a mismatch.

A new required check, or one whose ruleset is missing or disabled, also goes apart. It goes apart
when the last completed push, schedule or workflow_dispatch run of its workflow on the default
branch does not report it, or reports it as anything but success or skipped. A difference matching
`rulesets unreadable: environment ... (HTTP 404)` is repairable.

The workspace member rules follow the root `Cargo.toml`. The command reads the members from the
root manifest and adds the root package when the manifest has both `[package]` and `[workspace]`.
It passes `--member` only when there are two or more names. A glob member puts the repository apart
and asks for `--members OWNER/NAME=PACKAGE[,PACKAGE...]`.

Every new name in this section is provisional until calef's naming pass. That covers
`script/settings-list`, `helpers/settings_list.py`, the `--from`, `--members` and `--output`
options, the JSON keys and the marker. The apply command is the next section; only the
release-notes section comes in partsfoundry/crate-workflows#653. The limits are in
[known-limitations.md](known-limitations.md).

## Applying an approved list of settings

`script/apply-approved-settings` (provisional name) applies the JSON that
`script/settings-list --output` wrote. A person with administration rights runs it. No agent gets
that right through partsfoundry/crate-workflows#630.

```sh
script/apply-approved-settings <list.json> [--ruleset-backup DIR]
script/apply-approved-settings --selftest
```

It prints `Approved list sha256 <digest>` of the file bytes before applying anything. It takes the
template from `template.repository` of this checkout's `settings/repository-settings.json` through
`helpers/organization.py`. It exits 2 for bad usage, a missing or unreadable list, a malformed
list, a list whose `template` differs, a `tag` that does not match `^v[1-9][0-9]*$`, or a `sha`
that is not 40 hexadecimal digits.

For each approved repository it re-runs the list comparison at the release the repository pins.
It refuses, applying nothing to that repository, when the pinned release, the members or the
sorted differences are no longer those of the approved list. It also refuses when the repository
is now clean or apart. It computes members as `script/settings-list` does. Only a root manifest
with a glob member uses the approved `members` in place of the manifest names.

It copies the repository's rulesets before any write to
`<backup-dir>/<owner>__<name>.json`. The file holds `{"repo": ..., "list": ..., "details": [...]}`.
`list` is the rulesets listing and `details` is each ruleset's detail in the same order. The
default directory is `ruleset-backups/<UTC %Y%m%dT%H%M%SZ>` under the current directory. The
`--ruleset-backup DIR` option names another. An existing backup file is refused, not overwritten,
so an earlier copy stays as it was. The command prints
`apply-approved-settings: ruleset backups in <dir>` after the digest line.

It runs the pinned release's `script/apply-settings`, then its `script/check-settings` again. The
output of both pinned release scripts appears before each report line. It dispatches the caller's
weekly workflow with `gh workflow run <file> --repo <repo>` for each workflow file that pins the
release. A nonzero apply or a remaining difference dispatches nothing. When a repository has
several weekly workflow files, a failed dispatch names the files already dispatched. It reports
each repository and exits 1 when any was refused or failed. It exits 0 when all were applied, and
2 on bad usage or a malformed list.

After a failed dispatch, the same list refuses the repository as now clean. The person runs
`gh workflow run <file> --repo <repo>` by hand for the workflow that failed. After a failed apply
or recheck, the differences no longer match the list. The person makes a new list and has it
approved before applying again.

For example, with an invented repository `example/example_crate`:

```sh
script/apply-approved-settings approved.json
```

```
Approved list sha256 0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f
apply-approved-settings: ruleset backups in /work/ruleset-backups/20261230T113000Z
apply-approved-settings: example/example_crate: applied; check-settings clean; dispatched weekly.yml
```

The output of both pinned release scripts appears before each report line. With
`--ruleset-backup /srv/backups/settings`, the command writes
`/srv/backups/settings/example__example_crate.json`. It prints the same digest line, then
`apply-approved-settings: ruleset backups in /srv/backups/settings`.

```sh
script/apply-approved-settings approved.json --ruleset-backup /srv/backups/settings
```

Every new name in this section is provisional until calef's naming pass. That covers
`script/apply-approved-settings`, `helpers/settings_approved.py`, the `--ruleset-backup` option,
`GitHub.dispatch`, the backup file's keys `repo`, `list` and `details`, and the report lines.

