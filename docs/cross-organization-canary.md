## The cross-organization canary

`partsfoundry/crate-workflows-test` is the reference canary. It is a throwaway crate in the same
organization with `publish = false`, its own stranger-test date, and `canary-adopt.yml` opening each
release's adoption pull request. This page gives the steps to stand up the same repository for the
organization `example`. The lane that wrote this page creates no repository; the architect creates
it and runs the steps.

### What to create

Create public `example/crate-workflows-test` outside partsfoundry, holding one crate like the
reference canary. Copy [sample/](../sample) as the fixture crate, and set the package name to
`crate_workflows_test` and `publish = false`. Add
`description = "A throwaway canary crate that adopts the shared crate workflows."` to its
`[package]` table. Add `docs/stranger-test.md` with a dated `Last run: YYYY-MM-DD` line. Add
`allow-unpublished: true` under `with:` in the copied `ci.yml`.

Add the `description` to the manifest, not a `descriptions` entry to
`settings/repository-settings.json`: the text belongs to the canary's own manifest, and a shared
entry would outlive a throwaway repository.

### The steps

1. Create the `example-smelter` App in `example`, with contents write, pull requests write and
   workflows write. Read its numeric actor ID with `gh api /apps/example-smelter --jq .id`.
2. Add the `owners.example` entry from
   [the worked example](adopting-this-template.md#the-owners-entry) to
   `settings/repository-settings.json` here, and merge it. `script/lint` must stay green.
3. Create the organization secrets `SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY` in `example`, visible
   to the canary. Never create repository-level secrets of either name. Create `SETTINGS_TOKEN`
   with Administration read-only and Contents read and write on the canary. Create the `crates-io`
   environment reviewer through `apply-settings` or by hand. Set the organization fork approval
   policy in organization settings. The canary needs no `CRATES_IO_FIRST_PUBLISH_TOKEN` while
   `publish = false`.
4. From a checkout of this repository with that entry on `main`, run the settings apply before the
   first push:

   ```sh
   script/apply-settings example/crate-workflows-test --cargo-toml <path to the canary Cargo.toml>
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
- A dispatched `weekly` run shows `lag` pinned at the release, `settings drift` green, and
  `stranger cadence` green with a dated record.
- A dispatched `release` run with `dry-run: true` is green. The gate dispatches `mutation.yml` when
  that commit has no run, and waits for it.
- Two rulesets exist, and the six labels exist.

### What the outside adopter does differently

The `owners.example` entry, its own App, its numeric actor ID and its own secrets are the
adopter's. Each job prints one informational mismatch notice, because `template.organization`
remains partsfoundry. `canary-adopt.yml` does not open this canary's adoption pull requests: it
targets partsfoundry's owner and canary and uses partsfoundry's App. The adopter bumps the pins by
hand, or with its own automation. The organization-scope setup is the adopter's: the team, the App
installation and the fork approval policy. The crate's crates.io trusted publisher, its owners and
`CRATES_IO_FIRST_PUBLISH_TOKEN` are the adopter's when it publishes. The template's shared data
lists (`helpers/own-crates.txt`, `helpers/crates-io-owners.txt`, `extra_topics` and
`descriptions`) name partsfoundry's crates and owners, and change only by pull request here. The
canary stays `publish = false` and exercises the dry-run path only.
