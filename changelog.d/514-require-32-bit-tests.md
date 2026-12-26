- `check / tests (32-bit)` is a required check in `settings/repository-settings.json`, twelve in
  all. GitHub reports the job skipped when a caller sets `test-32-bit: false`, and a skipped
  required check counts as passed, so that caller still merges. Run `script/apply-settings` from
  this release on a repository only after its pin is at this release and the job is green or
  skipped there. Applied earlier, the check can hold its merges. The weekly settings drift job is red
  from the pin bump until the settings are applied (#514).
