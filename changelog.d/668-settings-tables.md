- The settings tables and the table fallback are removed: a repository without
  `.github/repository-settings.toml` is unclassified, `script/settings-census` and
  `helpers/check_census.py` take the organizations with `--org`, and the labeler holds any first
  settings file.
