# Changelog

Dates are UTC. The template's releases are tags on one commit each (`v1`, `v2`, ...); a crate
repository pins a release by its commit SHA and Dependabot opens the bump. The lag check fails a
call that lacks a release older than 7 days. Releases up to `v15` are in
[CHANGELOG-v15-and-earlier.md](CHANGELOG-v15-and-earlier.md).

## Unreleased

- `helpers/orphan_modules.py` judges the crate root's own `.rs` files and every `.rs` file under
  `src/`, `tests/`, `benches/` and `examples/`. A directory under one of those three that carries
  its own `Cargo.toml` is judged as a crate of its own, at any depth, with its own `tests/`,
  `benches` and `examples` as roots the same way. Roots also include `build.rs`, each included file
  and the `path` of every Cargo target. A test helper no test declares and a file nothing includes
  now fail with a file under `src/` that no `mod` declares. A `.rs` file outside those directories,
  such as a fuzz target under `fuzz/` or a tool under `tools/`, is not judged here, so it keeps its
  verdict in nife's `helpers/orphan_rust.py` until #249 judges it. A caller takes the change
  up with its next pin bump; a file the wider judgment reports needs a `mod` declaration or an entry
  in `.github/orphan-modules-exemptions` (#216).

- `helpers/semver_major.py` drops the location a finding carries before it compares the pull
  request's findings with its merge base's, and now drops `, previously at /path:line` too, the
  form `inherent_associated_pub_const_missing` prints (#229). A major break the base already
  carries no longer reads as new and no longer holds the pull request, and a break the base does
  not carry still holds it. No caller changes anything to take it up.

- `scaffold/caller-workflows/stale-pull-requests.yml` (provisional name) calls
  `stale-pull-requests.yml` every hour and on dispatch (#231). A repository takes it by copying
  the file into `.github/workflows/` with the pin filled in; Dependabot moves the pins of the
  callers a repository has and adds no new file. The canary takes it at the next release. No other
  caller changes.

- The last step of `stale-pull-requests.yml`, which removes `stalled` where actions/stale#1378
  leaves it, asks `helpers/stale_pull_requests.py` (provisional name) which pull requests lose
  the label, and `script/lint` tests that helper against fixtures (#233). The job checks this
  repository out at the workflow's own commit, as `ruled.yml` does, and the caller grants nothing
  new. No caller changes.

- `stale-pull-requests.yml` (provisional name), a new reusable workflow, labels an open pull request
  `stalled` after `idle-days` without activity (default 7) and posts `message`, whose default any
  contributor can read (#230). It skips `needs-architect` and the caller's `exempt-labels`, never
  closes anything and never acts on issues. Its last step removes the label after an update
  `actions/stale` misses, a workaround for actions/stale#1378, which is still open. That rule and
  the exempt list are `helpers/stale_pull_requests.py`'s (provisional name), whose selftest
  `script/lint` runs (#233). The workflow checks that helper out, so a caller grants `contents:
  read` beside `issues: write` and `pull-requests: write`. `dry-run` reads and changes nothing. No
  caller changes. `docs/stale-pull-requests.md` says how to call it.

- `check / supply-chain` requires the release in a trailing comment on every pinned `uses:`
  (`@<SHA> # v<N>`), as this repository's own lint does since v23, and a bare SHA fails with the
  form to write (#222). Each caller takes the comment in its pull request for #223; from then on
  Dependabot moves each SHA and its comment together.

## v25 (2026-12-14)

- `helpers/falsify.py --check --exact-patches` run on macOS now reports a shifted hunk, because
  Apple's patch prints the offset line only under `--verbose`, which the helper now passes. Hosted
  callers (ubuntu-latest) see no change (#217).
- `release-weekly.yml` takes `refold: v<N>` (provisional name) on a dispatch: it tags nothing and
  cuts that release's changelog pull request again from `main` as the app, so
  `arm-this-repository.yml` arms it again. This repository's own workflow; no caller changes
  (#239).

## v24 (2026-12-14)

- `helpers/ratchet.py` (provisional name) holds each row as a ceiling: a count below its row
  passes, and `bank` lowers the row in the same change or a later one. An exact match failed a
  merge group in which two changes each lowered one row. A row whose count is 0 still fails until
  `bank` drops it, so two changes that together pay a row to 0 fail their group. Bank a fall in
  the change that makes it: one left unbanked can be undone. The change only removes failures, so
  no caller that passes today fails afterwards.
- `helpers/ratchet.py check --base-counts FILE` (provisional name) adds rule 5: with the file, a
  measured count above its count at the base fails, and an absent count at the base is 0, so an
  unbanked fall cannot be undone. The file holds the counts the caller measures on the base tree,
  since the counter stays the caller's. Without the option nothing changes. No workflow changes, so
  no caller changes; a caller takes it up by measuring its base tree and passing the file (#225).
- `helpers/comment_blocks.py` measures block comments (`/* */`, `/** */`, `/*! */`, nested ones
  included) as it measures `//` runs. A block comment joins an adjacent run of its kind, and `////`
  is a plain comment, as in the Rust reference. The helper carries a selftest. No caller holds a
  block over 40 lines under the new measure at its main branch. Callers take the change with their
  next pin bump (#219).

## v23 (2026-12-14)

- Every `dependabot.yml` the scaffold ships waits 7 days after a release before proposing it, except
  security updates and, in the github-actions ecosystem, our own `partsfoundry/*` and `nifeos/*`
  workflows and actions (#220). `helpers/scaffold_fill.py` takes the release tag (`--tag v<N>`, now
  required), checks the SHA against it when the checkout has the tag, and writes each pin as
  `@<SHA> # v<N>`; the canary's adoption does the same. This repository's own lint now requires the
  version comment on every `uses:`; the callers' `check / supply-chain` will once every caller
  carries it (#222).
- `arm.yml` (provisional name) acts on the helper's verdict at each pull request event (#209). It
  arms our own bots' pull requests and Dependabot bumps of our own code at the commit it judged,
  and marks every other Dependabot pull request with `dependency-review` (provisional name) and
  one comment. A push by anyone but the pull request's own bot, or a reopen of our app's pull
  request, is never armed. A crate repository takes it up through the scaffold's new `arm.yml`
  caller, which passes the release app's two secrets, after `script/apply-settings` creates the
  label. This repository arms its own weekly changelog pull request through
  `arm-this-repository.yml` (provisional name).
- `helpers/falsify.py`'s `run_bounded` kills every process in the replay's session on a timeout,
  not only its process group, so a descendant that moved to another group no longer outlives the
  replay or holds the run open (#213). A descendant that starts its own session and holds the
  output is no longer waited for: the read stops 5 s after the kill and the output says so. A
  replay whose run raises now reverses its patch. No caller changes.
- `decide` (provisional name), a new subcommand of `helpers/bot_pull_request.py`, turns the
  helper's verdict into what the arm workflow will do: arm, review, disarm or nothing (#207). It
  never arms a head that is not the event's, a pull request whose author is not one of the bots,
  or a push that anyone but the author sent. It disarms, and never arms, a pull request that
  carries `dependency-review` (provisional name).
- `helpers/bot_pull_request.py` (provisional name) reads one bot pull request and says whether it is
  ours to arm, needs a dependency review, or is left alone (#205). Our own app's pull request is ours
  when our app wrote and committed every commit, and every changed path is one the repository lets it
  change. A workflow file it changes must also pin only our own commits. A Dependabot pull request is
  ours when GitHub committed and signed every commit for Dependabot, and every dependency it changes
  is ours by provenance. A crates.io version is ours when its owners are ours and our release workflow
  published it through trusted publishing. A git or workflow reference is ours when it names a commit
  on the default branch of a nifeos or partsfoundry repository. The helper needs no secret.
- The scaffold's `.githooks` gain `lane-owner`, `pre-commit`, `pre-merge-commit` and `pre-push`
  (provisional names, the three git ones being git's own). A commit, merge or push in a worktree whose
  open pull request names another lane owner is refused; nothing happens where `lane.owner` is unset.
  `commit-msg` is now executable. No workflow changes, so no caller changes; an existing crate
  repository copies the files to take them up.

## v22 (2026-12-13)

- `helpers/ratchet.py` (provisional name) is an opt-in engine for a caller's large debt. It reads
  `<measure>`, `<key>` and `<count>` lines and holds them to a baseline that only falls: `check`,
  `bank`, `init`, and `--base REF` so no row is added or raised. Three counters print its input:
  `passive_voice.py --counts`, `helpers/typos_counts.py` and `helpers/in_body_comments.py`
  (provisional names). No workflow or template file calls any of it, so no caller changes.
- `helpers/typos_gate.sh DIR [FILE...]` checks only the given files after the same two refusals. With
  no file it is unchanged, so every existing call behaves as before.
- `helpers/prose_caps.py` leaves table rows out of the bold count: a bold cell label is how a table is
  laid out, not emphasis. The word count and the cap are unchanged, and the change only counts less, so
  no caller that passes today fails afterwards.
- `helpers/imperial_units.py` (provisional name) is nife's imperial-quantity check as a fixed check at 0:
  `python3 helpers/imperial_units.py FILE...` exits 1 and names each quantity it finds, with nife's
  patterns, idiom and product-designation exclusions. It is opt-in and `check.yml` does not call it,
  so no caller that passes today fails afterwards.
- `helpers/falsify.py` replays for a named architecture: `--architecture ARCH` (default the host's) and
  `--cargo-kani PATH` (provisional name), the launcher run in place of `cargo kani`. A foreign run
  replays only the records whose patch declares that architecture, passes `--target <triple> -Z
  unstable-options`, and fails a record whose replay wrote no Kani output for the triple. A host run
  is unchanged, and this repository's workflows never pass either option.
- `helpers/orphan_modules.py` takes the `path` of `[lib]` and of every `[[bin]]`, `[[test]]`,
  `[[example]]` and `[[bench]]` in `Cargo.toml` as roots, so their children are no longer reported,
  and `--exemptions FILE` (`<path> <reason>`, wired as `.github/orphan-modules-exemptions`) lists
  orphans in code another project owns. Roots only grow, and a missing file exempts nothing, so no
  caller that passes fails afterwards.
- `helpers/prose_caps.py` ends a sentence at a blank line and at a stop followed by closing markup
  (`**`, `)`, `]`, a quote mark), and counts bold as spans outside fenced blocks and code spans. Each
  change splits a sentence or counts less, so no caller that passes fails afterwards.
- `helpers/mutation_ledger.py` (provisional name) is the triage-ledger survivor model from nife: a
  ledger keyed by crate, function and mutation, with the inflow check, the per-pull-request gate
  and the census check that read it. It is opt-in and called with a settings file; the exempts
  model (`helpers/mutants_gate.py`) is unchanged and no workflow here calls the new one.
- `helpers/falsify.py` widens for nife's Kani records, and every record that held keeps its verdict.
  - A Kani record may follow its harness's doc prose and attributes, as a loom record already could.
  - Each harness replays in its own Cargo target. A package of several uses `--lib` or `--bin <name>`,
    and the module path comes from that target's root.
  - A replay past its limit kills its whole process group, so the C Bounded Model Checker (CBMC)
    does not outlive it.
  - A patch may declare `Architecture: aarch64` in its prose head. A harness the host does not
    compile is then a `hostless` verdict, not a failure.
  - A crate sets any Kani flag in its own `[package.metadata.kani]`. The replay reads it where it runs.
  - `fixtures/falsify-targets` and the selftest job `falsify-targets` exercise all four. The names
    `crate_targets`, `target_of`, `file_mods`, `run_bounded`, `patch_architectures`,
    `host_architecture` and `ARCHITECTURES` are provisional.
- `helpers/naming_words.toml` maps the British double-l spelling of `labeled` to `labeled`; it had
  mapped `labeled` to itself, which refused the American form and let the British one pass.

## v21 (2026-12-13)

- Sharded Kani lists harnesses with the crate's unstable features. Kani 0.68.0 ignores
  `[package.metadata.kani] unstable` for `cargo kani list`, so a crate that uses `#[kani::stub]`
  failed to compile while listing. `helpers/kani_shards.py` now passes `-Z <feature>` for each
  feature the table sets to true. The run is unchanged, since `cargo kani` reads the table.

## v20 (2026-12-13)

- `release` refuses, before it tags a real publish, a dependency `cargo publish` cannot package:
  a normal or build dependency from git or given by a path with no version, and a dev-dependency
  from git with a version. Each finding names the dependency and the manifest, and says to drop
  the git source or publish the dependency first. A rehearsal or a tag-only run prints the same
  findings as warnings and goes on (`helpers/publishable_dependencies.py`, provisional name).
- The Kani lint shim gains `kani::any_where` and the function form `kani::cover(condition,
  message)`, so a harness that uses either compiles under `clippy (--cfg kani)` instead of failing
  with E0425. The shim's selftest fixture calls both.
- `helpers/deny-each-lockfile.sh` (provisional name) runs cargo-deny once over every committed
  `Cargo.lock`, since cargo-deny reads one graph at a time. It takes `--config` (default
  `deny.toml`), `--skip PREFIX`, `--allow CHECK`, `--version-file` (default `.cargo-deny-version`)
  and `--list`, and refuses a lockfile with no `Cargo.toml` beside it. No caller's behavior
  changes: `check.yml` keeps its own single-manifest call.
- A crate's first publish adds the crate's other crates.io owners with the first-publish token,
  which now carries the `change-owners` scope as well as `publish-new`. The owners are listed
  once, in `helpers/crates-io-owners.txt` (provisional name), and `helpers/crates_io_owners.py`
  (provisional name) adds each one the crate lacks. A rehearsal prints which it would add. Only
  the token door adds owners; trusted publishing never does.

## v19 (2026-12-13)

- `check` takes `mutation-diff-most-shards` (default 8, the figure that was fixed before): the most
  jobs `mutation-diff` splits a diff's mutants over. A large diff over 8 shards of
  `mutation-diff-mutants-per-shard` mutants gets shares above that figure and can pass the
  20-minute cap; a caller with slow mutants raises the ceiling (at most 256) and the shard count
  follows the mutant count. Callers that set nothing change nothing.
- `scaffold/.gitignore` ignores `/scratchpad/`, a lane's notes and drafts beside its worktree, and
  `helpers/tracked_litter.sh` refuses a tracked file under a directory named `scratchpad`, whether or
  not the repository ignores it. A crate repository holds its own copy of `.gitignore`, so each one
  adds the `/scratchpad/` rule itself.
- `unit` joins `[address_qualifiers]`, so a unit address (`child_unit_address`, the Devicetree
  Specification's term for an address in the parent bus's address space) passes the address rule.
- The scaffold no longer requires a pull request to say that an agent wrote it. `CONTRIBUTING.md` says
  contributors may use any tools and that saying which is up to the author, and the pull request
  template drops the disclosure line. A crate repository holds its own copy of both files, so each
  one carries the same edit.

## v18 (2026-12-12)

- The weekly fuzz job accepts an opt-in from a crate whose every `unsafe` is an `unsafe fn` or
  lies inside the body of one, while no Rust file under `fuzz/` holds `unsafe`. Safe code enters
  such a body only through an `unsafe` block, so the targets run safe code alone and a crash input
  is a panic or a hang. A raw-pointer constructor beside a slice parser no longer keeps the parser
  from its weekly run. `helpers/unsafe_scan.py` gains `--unsafe-fn-only` (provisional name), which
  `fuzz-weekly.sh` passes; without it the scan is as strict as before.
- `prose_caps.py` skips a line of badges, so the badge row under a README's title no longer joins the
  first sentence below it. Adding the crates.io and docs.rs badges after a first publish could push
  a first sentence at the 40-word cap over it.
- The weekly release closes any older changelog fold pull request that is still open when it opens
  the new fold, and deletes its branch, so a fold the next one supersedes is not left conflicting.
- The falsification form check also refuses, or warns of, a patch that applies only at a shifted
  line number or with fuzz. Such a patch drifted from the source it was cut against. `git apply`
  accepts both, so it passed; one applied 147 lines away. The check runs
  `patch --dry-run --fuzz=0`. It names the patch and the hunk and tells the author to regenerate
  it with `git diff`. `proofs.yml` gains the input `exact-falsification-patches`, false by default:
  a drifted patch prints a warning annotation and the job still passes. Set it true after
  regenerating the patches, and the finding fails the form check and the loom replay. A later
  release flips the default. Most crate repositories carry drifted patches today; regenerate
  first.
- The comparison check accepts the README's link to `docs/compared-crates.toml` in its absolute
  form: `https://github.com/<org>/<repo>/blob/<ref>/docs/compared-crates.toml`, and the scaffold
  README says to use it with `main`. A relative link is dead on docs.rs and crates.io. The relative
  form still passes, and an absolute link to anywhere else is a finding.

## v17 (2026-12-08)

- The architect label no longer holds a dependency on one of our own crates. A git dependency on a
  `partsfoundry` repository or on `nifeos/moho_abi` passes, and so does a plain crates.io
  requirement for a package named in `helpers/own-crates.txt`, the one list of our crates' names.
  A third-party crate, and a name that only resembles ours (`moho_abi2`, `partsfoundry-fork`),
  still holds. A change of source on a package already in the graph was never new and still is not.
- A mutation entry of `.github/mutants-exempts` may end its mutation with `(N mutants)`, N of 2 or
  more: `src/lib.rs: replace | with ^ in Flags::bits (2 mutants) # <reason>`. It covers exactly N
  survivors with that mutation in that function, wherever they move. More survivors than N fail as
  ambiguous; fewer fail the full run as stale (the changed-lines run cannot count them all). A
  count, not an occurrence index, because an index is an order: a reason given for the first
  occurrence would pass to another without a word when an edit to the function reorders them. Under
  `mutants-exempts-listed.sh` an entry now passes when cargo-mutants lists at least as many mutants
  as it counts, since the caught ones are listed too; until now one with two listed was refused.
- Each `<file>:<line>` entry prints a warning in the job log of every run that reads the file, and
  is still judged as before. `helpers/mutants_exempts_convert.py` rewrites them by mutation:
  `python3 <template checkout>/helpers/mutants_exempts_convert.py --mutate Cargo.toml
  .github/mutants-exempts`, from the repository root, runs cargo-mutants over the exempted lines and
  rewrites the file in place; given a full run's downloaded `mutants.out` shards instead of
  `--mutate`, it reads those. An entry it cannot rewrite is kept and named, with exit 1.
- An entry pasted with cargo-mutants' `:line:column` after the file, or naming one mutation twice,
  is refused with the fix, where until now the first read as an entry for a file that does not exist.

## BUGS

- Nothing here is on crates.io yet, so no release row exists.
