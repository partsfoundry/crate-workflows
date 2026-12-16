- `helpers/name_census_json.py` (provisional name) lists every name a client can write, from a
  crate's rustdoc JSON: top-level items, public fields, enum variants, a trait's items, and an
  inherent impl's public methods, associated constants and associated types. A method of
  `impl Trait for Type` is skipped, because the trait owns the name. The crate's own name is the
  first row of NAMES, kind `crate`, or `program` for a bin-only crate; every other row is `item`
  with the file, the line and the path a client writes. A missing or malformed artifact, an unknown
  rustdoc format, an artifact from another crate, or one holding no name exits 2. No workflow calls
  it yet; the publish gate of part four does (#300, part three).
