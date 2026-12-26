- `proofs.yml` retries the Kani release bundle download of `cargo kani setup` up to three times. It
  retries when the download fails with HTTP 429 or 5xx or a connection error. A single HTTP 502 from
  GitHub then no longer fails a `kani` or `falsify` shard. Any other setup failure still fails at
  once (#433).
