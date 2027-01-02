## The cross-organization canary

`partsfoundry/crate-workflows-test` is the reference canary. It is a throwaway crate in the same
organization with `publish = false`, its own stranger-test record, and `canary-adopt.yml` opening each
release's adoption pull request. This page gives the steps to stand up the same repository for the
organization `example`. The lane that wrote this page creates no repository; the architect creates
it and runs the steps.

### What to create

Create public `example/crate-workflows-test` outside partsfoundry, holding one crate like the
reference canary. Copy [sample/](../sample) as the fixture crate, and set the package name to
`crate_workflows_test` and `publish = false`. Add
`description = "A throwaway canary crate that adopts the shared crate workflows."` to its
`[package]` table. Add `docs/stranger-test.md` with `Last run: YYYY-MM-DD` and `Tested: <tag or commit>` lines from a stranger run. Add
`allow-unpublished: true` under `with:` in the copied `ci.yml`.

Add the `description` to the manifest, not a `description` key to
`.github/repository-settings.toml`: the text belongs to the canary's own manifest.

### The steps

1. Create the `example-smelter` App in `example`, with contents write, pull requests write and
   workflows write. Read its numeric actor ID with `gh api /apps/example-smelter --jq .id`.
2. Set the six organization variables in `example`, visible to all repositories, with the values
   from [docs/organization-variables.md](organization-variables.md):

   | variable | example value |
   |---|---|
   | `CRATE_WORKFLOWS_MAINTAINER_TEAM` | `crate-maintainers` |
   | `CRATE_WORKFLOWS_APP_SLUG` | `example-smelter` |
   | `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID` | `1234567` |
   | `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS` | `example-maintainer` |
   | `CRATE_WORKFLOWS_CRATES_IO_OWNERS` | `example-maintainer,github:example:crate-maintainers` |
   | `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` | `example` |

   `1234567` is a stand-in for the numeric actor ID step 1 prints. No pull request in this
   repository is needed. The legacy values in `settings/repository-settings.json` and
   `helpers/crates-io-owners.txt` remain the fallback until the removal step.
3. Create the organization secrets `SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY` in `example`, visible
   to the canary. Never create repository-level secrets of either name. Create `SETTINGS_TOKEN`
   with Administration read-only, Contents read and write, and `Variables: read` on the canary.
   Create the `crates-io` environment reviewer through `apply-settings` or by hand. Set the
   organization fork approval policy in organization settings. The canary needs no
   `CRATES_IO_FIRST_PUBLISH_TOKEN` while `publish = false`.
4. From a checkout of this repository, create `.github/repository-settings.toml` in the canary
   with `profile = "unpublished-crate"` (the manifest carries its description; add `topics` for
   any the canary needs beyond the shared ones), then run the settings apply before the first push:

   ```sh
   script/apply-settings example/crate-workflows-test --cargo-toml <path to the canary Cargo.toml> \
     --repository-settings <path to the canary .github/repository-settings.toml>
   ```

   Finish by hand any refused organization-scope step: create the `crate-maintainers` team and
   grant it maintain, and install the App on the repository. Then run:

   ```sh
   script/check-settings example/crate-workflows-test
   ```

   Run both before the first push; step 5 pushes the first commit by
   [the empty-repository bootstrap order](adopting-this-template.md#the-first-push-to-an-empty-repository).

5. Copy `scaffold/` into the canary and fill the pins:

   ```sh
   cp -R ../crate-workflows/scaffold/. .
   python3 helpers/scaffold_fill.py --name crate-workflows-test --pins <SHA> --tag v<N> .
   ```

   Make the post-copy edits in
   [the worked example](adopting-this-template.md#the-pin). Commit, then push the first commit by
   [the empty-repository bootstrap order](adopting-this-template.md#the-first-push-to-an-empty-repository).
   The canary starts as an empty repository, so a direct first push to `main` fails once
   `apply-settings` has installed the ruleset.

### What green looks like

- The merge-queue pull request shows the twelve required checks green:

  ```text
  check / fmt, check / clippy, check / tests, check / tests (32-bit), check / coverage,
  check / standalone, check / supply-chain, check / mutation-diff, proofs / kani,
  proofs / falsify, proofs / loom, hold / architect hold
  ```
- The push on `main` shows `check` and `proofs` green.
- `script/check-settings example/crate-workflows-test` prints
  `==> check-settings: example/crate-workflows-test matches the template`.
- A dispatched `weekly` run shows `lag` pinned at the release and `settings drift` green.
- A dispatched `release` run with `dry-run: true` is green. The gate dispatches `mutation.yml` when
  that commit has no run, and waits for it.
- Two rulesets exist, and the six labels exist.

### What the outside adopter does differently

The adopter sets the six organization variables and owns their values, and owns its App, its
numeric actor ID and its secrets. `canary-adopt.yml` does not open this canary's adoption pull
requests: it targets partsfoundry's owner and canary and uses partsfoundry's App. The adopter bumps
the pins by hand, or with its own automation. The organization-scope setup is the adopter's: the
team, the App installation and the fork approval policy. The crate's crates.io trusted publisher,
its owners and `CRATES_IO_FIRST_PUBLISH_TOKEN` are the adopter's when it publishes. The template
lists no crate names: the labeler approves an own crate from the dependency repository's
`.github/repository-settings.toml` and crates.io owners at run time. The canary stays
`publish = false` and exercises the dry-run path only.
