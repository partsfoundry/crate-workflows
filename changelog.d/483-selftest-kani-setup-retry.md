- This repository's selftest retries the Kani release bundle download in its `falsify-targets` job as
  `proofs.yml` does, so one HTTP 502 from GitHub no longer fails it (#483).
