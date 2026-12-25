## The weekly fuzz run

Every crate repository carries the `fuzz.yml` caller, and a repository created from the scaffold
fuzzes nothing until someone opts it in. The caller passes `public-crash-inputs: false`; a repository
that has not opted in passes with a short note and runs no fuzz step.

A crash input goes to the run log and the `fuzz-artifacts` artifact, which any signed-in GitHub user
can read. A crash in `unsafe` code may be a memory-safety flaw published before its fix. So an
opt-in is refused, and the job red, when a fuzz target could reach `unsafe` in the crate's shipped
source (`src/**/*.rs`, outside `#[cfg(test)]` and `#[cfg(kani)]`). Only the body of an `unsafe fn`
is out of reach, and only while nothing under `fuzz/` holds `unsafe`. The check
(`helpers/unsafe_scan.py --unsafe-fn-only`) ignores comments and literals, and passes a crate whose
every root carries `#![forbid(unsafe_code)]`. It does not look at dependencies.

Standing approval (ruled 2026-11-12 UTC): `libfuzzer-sys` 0.4 is approved in advance as a dependency of
the unpublished `fuzz/` crate of any crate repository, and nowhere else.

A suspected security flaw goes to the private channel in the repository's `SECURITY.md`, never to
an issue or a comment. Whoever suspects one deletes the run and its artifact.

To opt in, set `public-crash-inputs: true` in the repository's `.github/workflows/fuzz.yml`. To opt
out, set it to `false` and delete earlier runs and artifacts whose inputs should not stay public.

A crate with a `fuzz/Cargo.toml` that has opted in runs every target it lists for a bounded time
each, on a hosted runner, on a Tuesday cron and on dispatch. A crate without one passes with a note.
Each target runs for the smaller of `seconds-per-target` and an even share of `total-seconds`, and
never under 10 seconds.

A crate moved by nife's
[`script/crate-move`](https://github.com/nifeos/nife/blob/main/script/crate-move) arrives with the
fuzz targets that link only the crate and its own dependencies, staged under `fuzz/`. When it has
such a target and no `unsafe` code, its `fuzz.yml` caller sets `public-crash-inputs: true`. The
script stages the seeds in `fuzz/corpus/<target>/`, which the scaffold's `.gitignore` ignores
(nifeos/nife#5366). Move them to `fuzz/seeds/<target>/`, change each path that names them in the
crate's tests and under `fuzz/` to match, and commit, or the weekly run starts with no seeds.

A crate that is refused is fuzzed only by hand (`cargo +nightly fuzz run <target>`); keep its
inputs private.

The run files nothing: no issue, advisory or comment. A crash, timeout, out-of-memory or leak turns
it red, and it uploads `fuzz/artifacts` for 14 days. Daily,
`fuzz-watch.yml` keeps one `fuzz-red` issue here (provisional names) that links each repository's red
or disabled fuzz run, is found by its marker line anywhere in its body, keeps any triage text above
the marker, and closes when none is.

The job never runs on a pull request, a fork or a self-hosted runner; `script/lint` holds those
rules.
