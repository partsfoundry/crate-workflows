- `script/apply-settings` and `script/check-settings` read a repository's own
  `.github/repository-settings.toml` from its default branch, fall back to its row in
  `settings/repository-settings.json`, and print `settings source: <label>`.
  `--repository-settings PATH` (provisional) reads a local file for a repository with no default
  branch yet. `check-settings` fails when the profile contradicts the root `Cargo.toml` (#534).
