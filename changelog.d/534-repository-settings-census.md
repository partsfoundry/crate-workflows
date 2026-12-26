- `script/settings-census` reads each public repository's `.github/repository-settings.toml`, with
  the table row as a fallback that must agree while it exists. It fails for a missing file, an
  unclassified repository and an unreadable, invalid or differing file, and prints each profile's
  count and each repository that is not a crate (#534).
