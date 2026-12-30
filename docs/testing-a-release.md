## Testing a release

The canary repository `partsfoundry/crate-workflows-test` adopts every release before anything depends
on one. After cutting a tag, open a pull request there that moves every caller's pin
to the new release's commit, expect the twelve required checks green, and merge it through the
queue. A release is not depended on until the canary has adopted it, and a canary pin behind the
newest release is the lag check's red, by design. The canary is also the repository `apply-settings` and `check-settings` run
against, so the drift check always reads a real one.

Before the canary adopts anything, the tag itself: `release.yml`'s gate holds `ci.yml`, `proofs.yml`
and `mutation.yml` at the tagged commit, and a merge commit carries no mutation run, because
nothing a merge produces starts `mutation.yml`. When that commit has none, the gate dispatches
`mutation.yml` there itself, polls it for up to 80 minutes, and judges the run it started. That
judgment is the one a run that was already there gets, except that the gate reads a green run it
started up to ten times, 20 seconds apart, before it refuses it. A run at another commit is never
accepted, and a dispatched run that goes red fails the gate naming that run and its conclusion.
Nothing is dispatched by hand before a release, and a release needs no second dispatch once the
mutation run finishes.

`.github/workflows/canary-adopt.yml` opens that pull request when a release is published (or on a
dispatch naming a tag). It copies the release's `scaffold/caller-workflows` into the canary with
the pin filled in, on the branch `adopt-<tag>`, and a re-run updates the same pull request. The
adoption pull request also moves the shared copies named by the release's `shared-copies.toml` and
lists each kept exception in its body. A
scheduled run every 30 minutes re-cuts a pull request that has fallen behind the canary's main, so a
re-cut arrives within the cron interval rather than immediately. It runs only from `main` or a
`v<N>` release, and adopts only a `v<N>` release whose commit is on `main`; it refuses any other
tag, and a dispatch from another branch. It
authenticates as `partsfoundry-smelter`, the organization's `CRATE_WORKFLOWS_APP_SLUG` value
([docs/organization-variables.md](organization-variables.md)). The legacy fallback is the settings
app slug until the removal step. It uses `SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY`, which need
contents, pull requests and workflows write on the canary, and it fails naming a missing secret
when either is absent. It never merges: a person reads the checks, and a release that renames a
required check also needs `apply-settings` run from it first.
