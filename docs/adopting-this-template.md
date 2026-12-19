## Adopting this template from another organization

This page works the whole path through for an organization called `example` and a crate repository
called `example/example_thing`. The values it shows are the ones to change. The rules are in
[the README](../README.md#adopting-this-template), and [the canary runbook](cross-organization-canary.md)
applies them to a real repository.

### The template block

The shipped `template` block in `settings/repository-settings.json` reads:

```json
"template": {
  "organization": "partsfoundry",
  "repository": "partsfoundry/crate-workflows",
  "repositories_elsewhere": ["nifeos/moho_abi"]
}
```

`organization` names the organization the template serves. `repository` names the repository whose
workflows callers pin. `repositories_elsewhere` lists the exact `owner/name` repositories in another
organization that count as ours. The adopter leaves the block unchanged. The runtime repository
owner decides what counts as ours: a repository counts when its owner is the organization running
the job, when it is `template.repository`, or when it appears in `repositories_elsewhere`.

### The owners entry

Add one entry to the `owners` table in `settings/repository-settings.json` in this repository:

```json
{
  "owners": {
    "example": {
      "team": { "org": "example", "slug": "crate-maintainers", "permission": "maintain" },
      "app": { "slug": "example-smelter" },
      "environment": { "reviewers": ["example-maintainer"] },
      "rulesets": [
        {
          "name": "tags: only the release workflow makes one",
          "bypass_actors": [
            { "actor_id": 1234567, "actor_type": "Integration", "bypass_mode": "always" }
          ]
        }
      ]
    }
  }
}
```

`1234567` is a stand-in. `gh api /apps/example-smelter --jq .id` prints the numeric ID to put there.
`example-maintainer` is the GitHub login of the person who approves a publish in the `crates-io`
environment. The adopter adds only the `owners` entry. The shared labels, features, merging, security,
Actions, and the `crates-io` environment name and wait timer stay as they are. `app.permission`
stays `write`.

### The App and the secrets

Create the App `example-smelter` in `example`. It needs contents write, pull requests write and
workflows write, and the adopter installs it on `example/example_thing`. Read its numeric ID with
`gh api /apps/example-smelter --jq .id`.

| secret | scope | what it holds |
|---|---|---|
| `SMELTER_APP_ID` | organization | the App's numeric ID |
| `SMELTER_PRIVATE_KEY` | organization | the App's whole Privacy-Enhanced Mail (PEM) private key |
| `SETTINGS_TOKEN` | organization or repository | a fine-grained personal access token (PAT) with repository Administration read-only and Contents read and write, for `settings-drift`, because `GITHUB_TOKEN` cannot carry Administration |
| `CRATES_IO_FIRST_PUBLISH_TOKEN` | the `crates-io` environment | a crate's first publish only, with the `publish-new` and `change-owners` scopes, for one day |

A crate absent from crates.io takes the first-publish token. A crate already there uses OpenID
Connect (OIDC) trusted publishing instead. A crate with `publish = false` needs no token. Never
define `SMELTER_APP_ID` or `SMELTER_PRIVATE_KEY` at repository level: a secret of either name
shadows the organization one silently. The release path is in
[the release path](release-path.md).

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

After the copy, make three edits. `CODEOWNERS` names `@example/crate-maintainers`. `deny.toml`
sets `github = ["example"]`. `README.md` comes from `scaffold/README-crate.md`, with `partsfoundry`
replaced by `example` and every placeholder filled. [The scaffold](../scaffold/README.md) describes
the copy and the placeholders.

### Apply and check

Run these from a Linux checkout of this repository, with `gh` authenticated. Run the first before
the first push:

```sh
script/apply-settings example/example_thing --cargo-toml <path to Cargo.toml>
script/check-settings example/example_thing
```

The first push must wait for `apply-settings`, because the Actions allowlist rejects a run that
arrives before it. Before `apply-settings`, the root `Cargo.toml` needs a `description`, or
`settings/repository-settings.json` needs a `descriptions` entry for the repository's name;
`apply-settings` refuses a crate with neither. `--cargo-toml` reads a local manifest, since a new
repository has no default branch yet. The check ends with:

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

1. Push the commit to a temporary branch. Because the repository has no commits yet, GitHub makes
   that branch the default branch:

   ```sh
   git push origin HEAD:bootstrap
   ```

2. Push the same commit to `main`. The ruleset targets the temporary default branch, not `main`,
   so this push succeeds:

   ```sh
   git push origin HEAD:main
   ```

3. Point `default_branch` back at `main`:

   ```sh
   gh api -X PATCH repos/example/example_thing -f default_branch=main
   ```

4. Delete the temporary branch:

   ```sh
   git push origin --delete bootstrap
   ```

The order ran for real on `nifeos/nifefs` on 2026-12-18 (UTC), while creating that repository for
nifeos/nife#5033. It changes no rule or workflow: the ruleset stays active as it is.

### The notice

The template still names `partsfoundry` in `template.organization`, so every job that judges an
`example` repository prints one informational notice:

```text
this repository is owned by example, and template.organization names partsfoundry: judging for example
```

The notice is informational, and the job judges the repository as `example`.
