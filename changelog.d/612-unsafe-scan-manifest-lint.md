- `helpers/unsafe_scan.py` passes a crate whose `Cargo.toml` sets `unsafe_code = "forbid"` under
  `[lints.rust]` without a search, as it does for `#![forbid(unsafe_code)]` in every crate root
  (#612).
