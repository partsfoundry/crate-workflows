- `helpers/falsify.py --check` refuses a `falsifications/*.patch` file that no `Falsification:`
  record names, naming the file, and a replayable record may name a comma-separated list of
  patches on its one line, each replayed alone and each required to turn its harness red; a
  record naming the same patch twice is refused, and a crate whose second patch is named only in
  prose moves it onto the record line before its pin bump (#379).
