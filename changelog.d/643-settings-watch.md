- The scheduled `settings watch` workflow checks every public repository of the organizations named
  by `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` that has no weekly settings check. It reports a public
  repository without `.github/repository-settings.toml` and keeps one `settings-drift` issue in
  this repository. `script/check-settings` reads `security/code_scanning`, so `SETTINGS_TOKEN`
  also needs Code scanning alerts: read. Add that permission to each organization's
  `SETTINGS_TOKEN` before a caller takes this release.
