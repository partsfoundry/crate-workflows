- `script/apply-approved-settings` (provisional name) applies an approved settings list. It refuses
  a repository whose approved list changed, copies its rulesets to a backup, runs the pinned
  release's apply and check scripts, and dispatches the weekly workflow after a clean recheck. The
  new `GitHub.dispatch` method runs `gh workflow run`.
