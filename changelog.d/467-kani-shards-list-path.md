- `helpers/kani_shards.py` reads the harness list from the path `cargo kani list` prints, so
  sharded proofs work on Kani 0.68.0, which writes `kani-list.json` beside the manifest, and
  Kani 0.69.0, which writes `<target-dir>/kani/kani-list.json` (#467).
