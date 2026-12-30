# The stranger test

The release's whole claim is that a stranger, given this repository and nothing else, can build
the crate and run its proofs from the README alone. The test belongs to a release: run it on the
pre-release tag, during the soak. The record below names the date of the run and the tag or commit
that it tested. A real publish's release gate refuses when the record has no run, when the tested
commit is no ancestor of the release, or when the README or the public interface changed since that
commit. It allows a change that answers a finding of the run when the record names the change and
its finding on a `Correction: <path> answers <finding>` line. `<path>` is the
repository-relative path of the changed file. `<finding>` is `finding <number> of YYYY-MM-DD`,
with the date of the report, or an issue such as `owner/repository#<number>`. A release whose README and public interface equal
those of the last tested version needs no new run.

What a run is:

1. Start from nothing: a fresh agent with no memory, instructions or other context about the project,
   on a clean stock Ubuntu host, cloning the repository from GitHub. It reads only what a stranger
   finds: this repository, the pages it links to, its public issues, crates.io and docs.rs.
2. Follow the README and nothing else: build, test, and run the proofs.
   The README must name the build and test commands (with any feature a test target needs), the
   bare-metal build with `rustup target add`, the Kani install before the first `cargo kani`, how
   long the proofs take and how to run one harness, what a passing run prints that looks alarming,
   how to run and revert one falsification patch, and how to check the minimum Rust version.
   Each one it lacks is a finding.
3. Note every place the README lied, omitted, or assumed. Those are findings against the README,
   not against the stranger.
4. Commit the agent's report unchanged as `docs/stranger-test-runs/YYYY-MM-DD.md`, record its date
   on the date line below, the tag or commit tested on the `Tested:` line, and each correction of a
   finding on a `Correction:` line, and add a paragraph after the date line that begins
   `Result of that run:`, states the outcome in a sentence and links the report. When you record a
   new run, remove the `Correction:` lines of the earlier run. Each finding becomes an issue only
   when it gives a wrong result, is a security matter or blocks other work, and otherwise goes on
   the repository's cleanup issue, the one open issue titled `Cleanup: small findings` (open it if
   there is none). Report a vulnerability privately, as `SECURITY.md` says, never in a public
   issue; when the report describes one, record the date now, and commit and link the report only
   after a release carries the fix, or after the default branch does when the crate has no release.
   Link each public issue from that paragraph. The report sits in its own folder because the prose
   gates read `docs/*.md` only, and the vocabulary, spelling, service-model and link checks of
   `check / standalone` skip a report of that name there; a report kept unchanged is not written
   to pass them. A record without a tag or commit counts as no run at the next release.

Last run: none
Tested: none
