- The labeler's semver rule routes a pull request that changes build code to a person. Build code
  is a build script, a procedural macro crate, a package or patch in the repository that the build
  runs, or a Cargo configuration file. A repository that tracks a symbolic link counts too. That
  code runs in the semver job and can write the helpers, the report and the job's output. The
  rule's step now sets `RUSTUP_TOOLCHAIN` to stable. An empty cargo-semver-checks report is
  unreadable and routes to a person instead of counting as no major break. A crate with no
  baseline still counts as nothing major yet.
