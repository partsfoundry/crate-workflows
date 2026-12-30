## The caller scaffold

Copy [scaffold/](../scaffold/README.md) for one crate, or
[scaffold-workspace/](../scaffold-workspace/README.md) for a repository of several crates. Then fill
the placeholders:

```sh
cp -R ../crate-workflows/scaffold/. .
python3 ../crate-workflows/helpers/scaffold_fill.py --name <repository> --pins <SHA> --tag v<N> .
```

Each caller fixes its job ids, so `check / fmt` and the other required-check names resolve. In a
workspace, `settings_members.py` expands the checks to `check-<crate> / ...` and
`proofs-<crate> / ...`, and the tags become `<crate>-v<version>`. The `label`, `hold`, `ruled`,
`arm`, `stale` and `agent-review` callers copy unchanged from `scaffold/caller-workflows/`. Every new repository
edits `CODEOWNERS`, replacing `<organization>` and `<team>` with the organization and its
`CRATE_WORKFLOWS_MAINTAINER_TEAM` value ([docs/organization-variables.md](organization-variables.md)).
An adopter in another organization also sets `deny.toml`'s `github = ["<org>"]`, and creates
`README.md` from [scaffold/README-crate.md](../scaffold/README-crate.md) with its organization in
place of `partsfoundry`. The organization's values come from the six organization variables of
[docs/organization-variables.md](organization-variables.md); the legacy values in
`settings/repository-settings.json` and `helpers/crates-io-owners.txt` remain the fallback until
the removal step. The badge gate accepts a badge that points at the repository running the check or at the repository the crate's `Cargo.toml` names, and refuses any other.

The release carries the shared copies that `shared-copies.toml` lists: the whole files, the part
of `docs/stranger-test.md` before `Last run:`, and the listed `CONTRIBUTING.md` sections. The
weekly `shared copies` job fails on a finding, and the canary adoption runs `sync`. The template's
arm workflow syncs the shared copies on a Dependabot template bump to a release on main. For a
repository before its base pin reaches that release, bring the copies to the pinned release by
hand: run
`python3 helpers/shared_copies.py sync --repo <crate> --template <template checkout at the pinned release>`.
A copy a repository must keep different goes in `.github/shared-copy-exceptions` as
`<key> # <reason>`. `scaffold/README.md` lists the shared and repository-owned files and sections.

A job takes its default from `helpers/job_budget.py`, which is 20 minutes for a job the table does
not name. A job measured above its default takes one line with its reason in
`.github/ci-job-budgets`. `.github/mutants-exempts` is optional; without it one survivor fails
`mutation / mutation`. The stranger test belongs to a release. Run it on the pre-release tag
during the soak with `script/stranger_run` from
[nifeos/agent_workflow](https://github.com/nifeos/agent_workflow), and write the assessment that
`docs/stranger-test.md` describes.
Then record the date as `Last run: YYYY-MM-DD` in that file, and the tag or commit tested
as `Tested: <tag or commit>`. A real publish's release gate refuses when the record has no run or
the tested commit is no ancestor of the release. It also refuses when the README or the public
interface changed since that commit. It passes a change that the record names as
`Correction: <path> answers <finding>`.
A `Correction:` line covers its file until a release ships it. When a release tag (`v<version>` or
`<crate>-v<version>`, without a pre-release suffix) before the release commit has a record that
holds the line, the line covers the file only as that release shipped it. And a later change needs
a new line or a new run.
A numbered finding reads `finding <number> of YYYY-MM-DD`, with the date of the report.
[docs/release-path.md](release-path.md) has the gate's rule.
