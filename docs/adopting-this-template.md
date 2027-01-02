## Adopting this template from another organization

This page works the whole path through for an organization called `example` and a crate repository
called `example/example_thing`. The values it shows are the ones to change. The rules are in
[the README](../README.md#adopting-this-template), and [the canary runbook](cross-organization-canary.md)
applies them to a real repository.

### The organization variables

The organization's facts live in six GitHub Actions organization variables, documented in
[docs/organization-variables.md](organization-variables.md):

| key | variable | example value |
|---|---|---|
| `team_slug` | `CRATE_WORKFLOWS_MAINTAINER_TEAM` | `crate-maintainers` |
| `app_slug` | `CRATE_WORKFLOWS_APP_SLUG` | `example-smelter` |
| `tag_bypass_actor_id` | `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID` | `1234567` |
| `environment_reviewers` | `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS` | `example-maintainer` |
| `crates_io_owners` | `CRATE_WORKFLOWS_CRATES_IO_OWNERS` | `example-maintainer,github:example:crate-maintainers` |
| `own_organizations` | `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` | `example` |

The adopter sets all six in its own organization, visible to all repositories. `1234567` is a
stand-in; `gh api /apps/example-smelter --jq .id` prints the App's numeric ID. `example-maintainer`
is the GitHub login of the person who approves a publish in the `crates-io` environment. The
adopter sets `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` before it calls `arm.yml`, or `arm.yml` fails and
names it. The shared labels, features, merging, security, Actions, and the `crates-io` environment
name and wait timer stay as they are. `app.permission` stays `write`.

The sources apply in this order, and the first present one wins: explicit `--org-variable`, the
environment, a repository variable, an organization variable, and the legacy fallback. The local
`--org-variable NAME=VALUE` option is repeatable:

```sh
script/check-settings example/example_thing --org-variable CRATE_WORKFLOWS_APP_SLUG=example-smelter
```

The legacy `template` and `owners` values in `settings/repository-settings.json` and the owners in
`helpers/crates-io-owners.txt` stay the fallback until the removal step.

### The App and the secrets

Create the App `example-smelter` in `example`. It needs contents write, pull requests write and
workflows write, and the adopter installs it on `example/example_thing`. Read its numeric ID with
`gh api /apps/example-smelter --jq .id`.

| secret | scope | what it holds |
|---|---|---|
| `SMELTER_APP_ID` | organization | the App's numeric ID |
| `SMELTER_PRIVATE_KEY` | organization | the App's whole Privacy-Enhanced Mail (PEM) private key |
| `SETTINGS_TOKEN` | organization or repository | a fine-grained personal access token (PAT) with repository Administration read-only, Contents read and write, `Variables: read` and Code scanning alerts: read, for `settings-drift`, because `GITHUB_TOKEN` cannot carry Administration |
| `CRATES_IO_FIRST_PUBLISH_TOKEN` | the `crates-io` environment | a crate's first publish only, with the `publish-new` and `change-owners` scopes, for one day |

A crate absent from crates.io takes the first-publish token. A crate already there uses OpenID
Connect (OIDC) trusted publishing instead. A crate with `publish = false` needs no token. Never
define `SMELTER_APP_ID` or `SMELTER_PRIVATE_KEY` at repository level: a secret of either name
shadows the organization one silently. The release path is in
[the release path](release-path.md).

### A dependency that is not on crates.io yet

A release rehearsal of a crate with `publish = false` stands in for an unpublished dependency when
its repository belongs to one of the repository's own organizations, named by
`CRATE_WORKFLOWS_OWN_ORGANIZATIONS`
([docs/organization-variables.md](organization-variables.md)). Once an organization such as
`example` sets that variable, it counts; a dependency outside those organizations needs a
published release first. [The known limitations](known-limitations.md) have the rule.

### The pin

Each caller pins this template by a full 40-hex commit SHA with the release tag in a trailing
comment:

```yaml
uses: partsfoundry/crate-workflows/.github/workflows/check.yml@<40-hex SHA> # v<N>
```

`git rev-parse v<N>^{commit}` in a checkout of this repository prints the SHA. Fill a copied
scaffold with:

```sh
python3 helpers/scaffold_fill.py --name example_thing --pins <SHA> --tag v<N> .
```

The release also carries the shared copies that `shared-copies.toml` lists. The weekly `shared
copies` job fails on a finding, and the canary adoption runs `sync`. The template's arm workflow
syncs the shared copies on a Dependabot template bump to a release on main. For a repository before
its base pin reaches that release, bring the copies to the pinned release by hand: run
`python3 helpers/shared_copies.py sync --repo <crate> --template <template checkout at the pinned release>`.
A copy this repository must keep different goes in `.github/shared-copy-exceptions` as
`<key> # <reason>`. `scaffold/README.md` lists the copies and the repository-owned files.

After the copy, make three edits. `CODEOWNERS` names the organization's
`CRATE_WORKFLOWS_MAINTAINER_TEAM` value, for example `@example/crate-maintainers`. `deny.toml`
sets `github = ["example"]`. `README.md` comes from `scaffold/README-crate.md`, with `partsfoundry`
replaced by `example` and every placeholder filled. [The scaffold](../scaffold/README.md) describes
the copy and the placeholders.

### The profile

A repository's `.github/repository-settings.toml` judges it by what it delivers. Before anything
else, add a `profile` key there, naming one of four profiles:

| profile | what the repository delivers |
|---|---|
| `published-crate` | Rust libraries that reach crates.io, so the `crates-io` environment with its reviewers is required |
| `unpublished-crate` | Rust libraries that have not reached crates.io: every crate value except that environment, which is named for removal if it exists |
| `program` | a Rust program: the description comes from a `description` key in `.github/repository-settings.toml`, the topics from a `topics` key in that file, `actions` states which actions may run, and the merge and tag rules belong to the repository |
| `not-rust` | no Rust at the root: the description comes from a `description` key in `.github/repository-settings.toml` and is required rather than optional, and the security toggles, the actions reading and the queue's labels are judged; the topics stay the repository's own, since the shared ones name Rust crates |

A fork is not one of these repositories at all (ruled 2026-12-19 UTC): the organization holds what it
governs, and a fork carries a project it does not. A carried fork lives in the personal account, which is
where `nifeos/kani` went when its riscv64 patch series moved to `calef/kani`. A fork that reappears here
has no `.github/repository-settings.toml`, so the census names it and no profile hides it.

A repository with no `.github/repository-settings.toml` is refused, not judged as a crate:
`check-settings` exits 2 as `unclassified`, and `script/apply-settings` refuses to apply anything.
The refusal names the file, because silence reading as "crate" is what put a `crates-io`
environment on a repository whose packages all say `publish = false`.

The scaffold carries `.github/repository-settings.toml` starting at
`profile = "unpublished-crate"`. The first release that publishes a crate moves its `profile` in
`.github/repository-settings.toml` to `published-crate` in the same change that creates the
`crates-io` environment, so the first green reading includes it. Nothing else moves a profile: the
census asks crates.io and reports a disagreement as a question, and a person settles it.

The labeler approves a dependency as one of our own crates at run time, from three conditions. The
dependency repository's `full_name`, read from GitHub, has an owner in
`CRATE_WORKFLOWS_OWN_ORGANIZATIONS` or counted by `organization.owns`, and its own
`.github/repository-settings.toml` on its default branch gives a crate profile. For a plain
crates.io requirement, crates.io has the package from that repository with at least one owner and
every owner in the organization's `CRATE_WORKFLOWS_CRATES_IO_OWNERS` value
([docs/organization-variables.md](organization-variables.md)). A failed or missing answer holds the
dependency, and a repository moved to an outside owner is refused. No list in this template names
crate repositories.

`script/settings-census --org OWNER` lists each named organization's repositories that are not
archived and fails for every public unarchived repository without `.github/repository-settings.toml`.
It never names a private repository, because this file is public; it counts them and says how many
it skipped. An archived repository is not listed.

### The homepage rule

A repository's homepage follows one rule (ruled 2026-12-19 UTC). A `site` key in the repository's
`.github/repository-settings.toml` is used as it stands, declared there and never parsed from a
description. Otherwise a package on crates.io whose `repository` field names this repository takes
`https://docs.rs/<package>`. Every other repository has the empty homepage.

`script/check-settings` and `script/apply-settings` apply the rule for every profile that judges
metadata, which is all four. `--crate NAME` names the package looked up, defaulting to the
repository name, and the empty string clears a wrong docs.rs link. When crates.io cannot be asked,
both print a notice and skip the homepage for that run. `script/settings-census` asks about each
crate-profile file's package and reports a crates.io `repository` field that names another
repository as a question beside the file, never a change.

### Apply and check

Run these from a Linux checkout of this repository, with `gh` authenticated. Run the first before
the first push:

```sh
script/apply-settings example/example_thing --cargo-toml <path to Cargo.toml> \
  --repository-settings <path to .github/repository-settings.toml>
script/check-settings example/example_thing
```

A copied scaffold already carries `.github/repository-settings.toml`. Before that run, edit its
`profile`, `description`, `topics` and `site`; a library before its first release starts with:

```toml
profile = "unpublished-crate"
description = "Example thing."
topics = ["example"]
```

A repository that is a Cargo workspace of several members passes each crate with `--member`; both
scripts refuse such a workspace without it, naming its members.
`script/check-settings` reads `security/code_scanning`, which is on when default setup is
configured or a code scanning analysis exists; `apply-settings` does not apply it.

A repository whose caller workflows do not yet name `merge_group` passes `--defer merge_queue`. The
queue rule is then left out of the payload and the reading keeps showing it missing, which is honest;
the alternative is a queue whose entries start no check and drop after the ruleset's timeout. The flag
takes only a deferrable rule name, so a typo fails rather than deferring nothing.

The first push must wait for `apply-settings`, because the Actions allowlist rejects a run that
arrives before it. Before `apply-settings`, the root `Cargo.toml` needs a `description`, or
`.github/repository-settings.toml` needs one; `apply-settings` refuses a crate with none of them.
`--cargo-toml` reads a local manifest and `--repository-settings` reads the local settings file,
since a new repository has no default branch yet to read either from. The check ends with:

```text
==> check-settings: example/example_thing matches the template
```

### The first push to an empty repository

`script/apply-settings` installs the `main: pull requests and the shared checks` ruleset. That
ruleset targets `~DEFAULT_BRANCH`, carries no bypass actor, and requires the shared checks. On a new
empty repository the default branch is `main`, and those checks cannot pass before any commit exists
on `main`. A direct first `git push` to `main` then fails with `GH013`: changes must go through the
merge queue, and the required status checks do not yet exist.

Commit the filled tree on your local `main`. After `script/apply-settings` succeeds, push the first
commit in this order instead:

1. Push the commit to a temporary branch. Because the repository has no commits yet, GitHub may
   make that branch the default branch, or it may keep `main`; step 2 sets it either way:

   ```sh
   git push origin HEAD:bootstrap
   ```

2. Make the temporary branch the default branch and read the setting back:

   ```sh
   gh api -X PATCH repos/example/example_thing -f default_branch=bootstrap
   gh api repos/example/example_thing --jq .default_branch
   ```

   Push to `main` only when the read answers `bootstrap`.

3. Push the same commit to `main`. The ruleset targets the temporary default branch, not `main`,
   so this push succeeds:

   ```sh
   git push origin HEAD:main
   ```

4. Point `default_branch` back at `main`:

   ```sh
   gh api -X PATCH repos/example/example_thing -f default_branch=main
   ```

5. Check that the ruleset covers `main` again:

   ```sh
   gh api repos/example/example_thing/rules/branches/main --jq '[.[].type]'
   ```

   Delete the temporary branch only when the list names `pull_request` and
   `required_status_checks`.

6. Delete the temporary branch:

   ```sh
   git push origin --delete bootstrap
   ```

The order, steps 2 and 5 included, ran for real on `partsfoundry/ethernet_physical_layer_device`
on 2026-12-22 (UTC). It changes no rule or workflow: the ruleset stays active as it is.

### The notice

The template still names `partsfoundry` in `template.organization`, so every job that judges an
`example` repository prints one informational notice:

```text
this repository is owned by example, and template.organization names partsfoundry: judging for example
```

The notice is informational, and the job judges the repository as `example`.
