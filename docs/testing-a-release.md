## Testing a release

The canary repository `partsfoundry/crate-workflows-test` adopts every release before anything depends
on one. After cutting a tag, open a pull request there that moves every caller's pin
to the new release's commit, expect the eleven required checks green, and merge it through the
queue. A release is not depended on until the canary has adopted it, and a canary pin behind the
newest release is the lag check's red, by design. The canary is also the repository `apply-settings` and `check-settings` run
against, so the drift check always reads a real one.

`.github/workflows/canary-adopt.yml` opens that pull request when a release is published (or on a
dispatch naming a tag). It copies the release's `scaffold/caller-workflows` into the canary with
the pin filled in, on the branch `adopt-<tag>`, and a re-run updates the same pull request. A
scheduled run every 30 minutes re-cuts a pull request that has fallen behind the canary's main, so a
re-cut arrives within the cron interval rather than immediately. It
authenticates as nife-smelter (`NIFE_SMELTER_APP_ID`, `NIFE_SMELTER_PRIVATE_KEY`), which needs
contents, pull requests and workflows write on the canary, and fails naming a missing secret. It
never merges: a person reads the checks, and a release that renames a required check also needs
`apply-settings` run from it first.
