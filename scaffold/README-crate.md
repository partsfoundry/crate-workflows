# <crate>

[![check](https://github.com/partsfoundry/<crate>/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/partsfoundry/<crate>/actions/workflows/ci.yml?query=branch%3Amain)
[![proofs](https://github.com/partsfoundry/<crate>/actions/workflows/proofs.yml/badge.svg?branch=main)](https://github.com/partsfoundry/<crate>/actions/workflows/proofs.yml?query=branch%3Amain)
[![license](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](https://github.com/partsfoundry/<crate>#license)
[![minimum Rust version](https://img.shields.io/badge/rust-<rust-version>%2B-blue.svg)](https://github.com/partsfoundry/<crate>/blob/main/Cargo.toml)

One line: what the crate is for.

The crate is `no_std`-friendly and dual licensed `MIT OR Apache-2.0`. Where a property it claims
is carried by a proof harness in the tree, the harness carries a falsification patch that shows
what turns it red, or a stated reason it cannot.

## EXAMPLES

```rust
// The smallest thing a user does with this crate, as real code that compiles.
```

## What is proven

- One line per property, in the words a user would use. Name the harness only where a reader
  needs it to run one.

## Building and testing

```sh
cargo build
cargo test   # add --features <name> for any feature a test target requires
rustup target add <bare-metal target>
cargo build --lib --target <bare-metal target>
```

Name every command a reader needs, with the feature flags. A test target that needs a feature
(`required-features` in `Cargo.toml`) does not run under a plain `cargo test`, and Cargo says
nothing about it, so say which flag runs it. Do not state how many tests there are: the count goes stale, and `check / standalone` refuses it. Say to run `rustup target add` before the first bare-metal build, and list the
targets the crate's `ci.yml` builds. Delete the bare-metal lines for a host-only crate.

### Running the proofs

Install Kani here, before any other mention of `cargo kani`: `cargo install --locked
kani-verifier --version <the version in the template's .kani-version>`, then `cargo kani setup`.
The setup step downloads a model checker, so say that it needs network access.

Then say how long `cargo kani` takes and its peak memory, as you measured them (`/usr/bin/time -v
cargo kani`, from Ubuntu's `time` package; name it in the README with its install command,
`sudo apt-get update && sudo apt-get install time`), and how to run one harness:
`cargo kani --harness <module>::<name> --exact`, with the
full path, since `--exact` refuses a bare name. If the crate's `proofs.yml` passes `kani-args`
(for example `--jobs 2 --output-format=terse`), give those flags and why.

Say what a passing run prints that looks alarming and means nothing: the `use of an unstable feature`
warning, the `Found the following unsupported constructs` warning, the `aborting path on
assume(false)` lines, checks described as unreachable code, and the future-compatibility warnings
Kani's toolchain raises. Point the reader to the last line (`Complete - N successfully verified
harnesses, 0 failures, N total.`) as the answer.

### Running one falsification patch

```sh
patch -p1 --no-backup-if-mismatch < falsifications/<module>.<harness>.patch
cargo kani --harness <module>::<harness> --exact   # ends VERIFICATION:- FAILED
patch -R -p1 --no-backup-if-mismatch < falsifications/<module>.<harness>.patch
```

Give one real example from the crate in place of these placeholders, and say what the failing run
prints. A crate whose proofs are loom models replays a model's patch the same way, with the loom
command in place of `cargo kani`:

```sh
patch -p1 --no-backup-if-mismatch < falsifications/<module>.<model>.patch
RUSTFLAGS="--cfg loom" cargo test --release --lib <module>::<model> -- --exact   # ends 1 failed
patch -R -p1 --no-backup-if-mismatch < falsifications/<module>.<model>.patch
```

A patch is recorded rather than typed. Each hunk's `Region:` line, in the prose head beside
`Architecture:`, names the item the weakening lives in and the SHA-256 digest of the text it
replaces, and the check holds the hunk to that text rather than to a line number, so a hunk that
moved whole is accepted and one whose text changed is refused. Write it with
`python3 helpers/falsify.py --record <module>::<harness>`, and see it fail with the `patch -p1`
line and the harness command above. For a harness whose record names a list of patches, record each
patch with `python3 helpers/falsify.py --record <module>::<harness> --write <path>`. A hunk you
widen by hand has a digest other than the one its
`Region:` line records, so record it again; the recorder refuses rather than guess when the text is
gone or occurs more than once.

## BUGS

- The starting shape carries none. A limit you know of lands here, beside the feature it limits, the
  day you learn of it.

## Minimum Rust version

The `rust-version` in `Cargo.toml`, as `Rust 1.xx`. The badge under the title says the same
number, and `check / standalone` fails when the two disagree. Say how to check it:
`rustup toolchain install 1.xx --profile minimal`, then `cargo +1.xx test`, and the bare-metal
build with the same `+1.xx`.

## License

Licensed under either of the MIT license (`LICENSE-MIT`) or the Apache License,
Version 2.0 (`LICENSE-APACHE`), at your option.
