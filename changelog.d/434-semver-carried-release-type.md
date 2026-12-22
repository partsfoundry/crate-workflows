- The labeler's semver rule checks the merge base with the same release type it checked the
  head with, so a version-only bump from `0.2.0` to `0.2.0-pre.1` does not hold a pull request
  for breaks the stable base already carries (#434).
