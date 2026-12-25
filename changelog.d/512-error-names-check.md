- `check / standalone` gains two error-name rules: a public error type's name ends in `Error`, and
  a public error variant does not open with `Multiple`. A name is kept only by one
  `<path> <name> <reason>` line in `.github/error-name-exemptions`, and an entry that no longer
  breaks the rule fails as stale.
