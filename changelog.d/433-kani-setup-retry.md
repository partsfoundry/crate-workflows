- `proofs.yml` retries the Kani release bundle download of `cargo kani setup` up to three times when
  it fails with HTTP 429 or 5xx or a connection error, so one HTTP 502 from GitHub no longer fails a
  `kani` or `falsify` shard. Any other setup failure still fails at once (#433).
