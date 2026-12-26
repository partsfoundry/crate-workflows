- `helpers/repository_settings.py` reads a repository's own `.github/repository-settings.toml` through
  the GitHub API and falls back to its row in `settings/repository-settings.json` when the file is
  absent, refusing a file that disagrees with the row; no script uses the reader yet (#534).
