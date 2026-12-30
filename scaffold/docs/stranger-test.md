# The stranger test

The release's whole claim is that a stranger, given this repository and nothing else, can build
the crate and run its proofs from the README alone. A stranger run checks that claim. The run
belongs to a release: run it on the pre-release tag, during the soak. The record at the end of this
page names the date of the run and the tag or commit that it tested. A real publish's release gate
refuses when the record has no run, when the tested commit is no ancestor of the release, or when
the README or the public interface changed since that commit. It allows a change that answers a
finding of the run when the record names the change and its finding on a
`Correction: <path> answers <finding>` line. `<path>` is the repository-relative path of the
changed file. `<finding>` is `finding <number> of YYYY-MM-DD`, with the date of the report, or an
issue such as `owner/repository#<number>`. A `Correction:` line covers its file until a release
ships it. When a release tag (`v<version>` or `<crate>-v<version>`, without a pre-release suffix)
before the release commit has a record that holds the line, the line covers the file only as that
release shipped it. And a later change needs a new line or a new run. A release whose README and
public interface equal those of the last tested version needs no new run.

## The two steps

The calling lane is the piece of work that asked for the run, and its `senior-engineer` is the
maintainer or agent who leads it.

1. **The stranger runs with a purpose and no checklist.** The calling lane starts a fresh agent
   with no memory, instructions or other context about the project, on a clean stock Ubuntu host,
   cloning the repository from GitHub. It gives the stranger a purpose, such as using the crate in
   a small program, and no checklist. The stranger reads only what it finds: this repository, the
   pages it links to, its public issues, crates.io and docs.rs. It keeps a journal as it goes and
   writes a report, noting every place the README lied, omitted or assumed. Those are findings
   against the README, not against the stranger.
2. **The calling lane's `senior-engineer` writes the assessment.** The calling lane's
   `senior-engineer`, on whatever model that lane's senior runs on, reads the journal that the
   stranger run leaves in its logs directory (`journal.md`), the report and this page.

## Points

A point is one thing this page says a run must reach, or one thing it says the README must name;
the steps for setting up and recording the run are not points.

A run must reach:

- a build of the crate;
- the crate's tests;
- the crate's proofs.

The README must name:

- the build and test commands, with any feature a test target needs;
- the bare-metal build with `rustup target add`;
- the Kani install before the first `cargo kani`;
- how long the proofs take;
- how to run one harness;
- what a passing run prints that looks alarming;
- how to run and revert one falsification patch;
- how to check the minimum Rust version.

## The assessment

The `senior-engineer` writes the assessment as a table `| Point | Outcome | Why |`, with one row
for each point. Each row gives one outcome:

- `found alone`: the journal or report shows the stranger found or did it on its own.
- `missed`: the stranger needed the step and did not find or follow it, or the text is not there.
  The Why column begins with `text absent`, `text hard to find` or `text there and not followed`.
- `went wrong`: the stranger tried it and the command failed, the answer was wrong, or the text
  misled it.
- `not tried`: the stranger did not try it, and that is no failure of the run.

For a point about what the README or a document must name, read the clone first. If the text is
not there, the outcome is `missed`, `text absent`, whatever the stranger did, and the Why column
says what the stranger did without it. If the text is there, score what the stranger did. `not
tried` is only for a point whose text is there, or a point about an action, that the stranger's
purpose never led it to.

In a workspace, the assessment scores the page of each package the stranger used and the root
page, and a step counts as named when the root README or a document that it links gives it. The
assessment says whether the journal or report shows the stranger opened this page.

A point that the repository's own checks exercise, and that nobody tried, names the run of those
checks at the same commit by its URL, or says it found no such run.

## Recording the run

Commit the stranger's report unchanged as `docs/stranger-test-runs/YYYY-MM-DD.md`. Record the
assessment in the pull request that records the run, or after the `Result of that run:` paragraph
of this page. After the second step, set the date in the line at the end of this page to the run's
date, put the tag or commit tested on the `Tested:` line, and write each correction of a finding
on a `Correction:` line. When you record a new run, remove the `Correction:` lines of the earlier
run. Add a paragraph after the date line that begins `Result of that run:`, states the outcome in
a sentence and links the report. File each `missed` or `went wrong` point that the report does not
hold as a finding.

Each finding becomes an issue only when it gives a wrong result, is a security matter or blocks
other work, and otherwise goes on the repository's cleanup issue, the one open issue titled
`Cleanup: small findings` (open it if there is none). Report a vulnerability privately, as
`SECURITY.md` says, never in a public issue. When the report describes one, hold back the report,
its link and each assessment row that describes the vulnerability until a release carries the
fix, or until the default branch does when the crate has no release. Set the date without waiting
for the fix. Link each public issue from that paragraph. The report sits in
its own folder because the prose gates read `docs/*.md` only, and the vocabulary, spelling,
service-model and link checks of `check / standalone` skip a report of that name there; a report
kept unchanged is not written to pass them. A record without a tag or commit counts as no run at
the next release.

Last run: none
Tested: none
