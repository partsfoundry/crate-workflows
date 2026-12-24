- `helpers/coverage-floor.sh` strips a doubled slash from the `SF` paths in lcov's output before it
  matches the root. The per-file floor and its relative exemptions then work on a host whose
  `TMPDIR` ends with a slash, the macOS default (#431).
