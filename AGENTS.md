# Working on crate-workflows

This repository holds the CI that every nifeos crate repository shares: four reusable workflows
(`check`, `proofs`, `weekly`, `release`) plus the label and hold workflows, one settings file, and
the scripts that apply and re-check it. It exists because milestone 857's forks ruled one
repository per crate, and milestone 887 ruled that they share one template adapted gate by gate
from nife's own CI.

## Rules

- nife's `AGENTS.md` governs style and conduct here by adoption: UTC dates, no em-dashes, one
  purpose per commit with a `Co-Authored-By:` trailer. This file is the local summary, not a replacement.
- Names here are provisional until calef's naming pass rules on them. The repository's own name is
  provisional. Say so beside anything you mint.
- A crate repository that calls these workflows must never carry nife's vocabulary: no roadmap
  citations, no `design/` paths, and no `Name:` provenance block beyond a crate's own record, which
  is the one nife form a crate carries (see "Comments and names"). The login of the owner of the
  crate's own repository (from its `Cargo.toml` `repository` URL or `GITHUB_REPOSITORY`) is not
  nife's vocabulary.
  `sample/` is the template's own fixture and may name nife; `scaffold/`
  is copied into every crate repository and may not (`helpers/scaffold_alone.sh` refuses it, and
  `script/lint` runs the typos gate over `scaffold/`).
  A stranger run's report under `docs/stranger-test-runs/` is quoted text: commit it unchanged. The
  vocabulary, spelling and prose checks do not read it.
- Every third-party action is pinned to a full commit SHA, with the tag in a trailing comment.
  `script/lint` refuses anything else.
- A workflow that swallows a failure says where the failure goes.

## Releases

The owner of this repository cuts a release between two Sunday runs, with no approval asked, when an
open issue in another repository waits for a change that has merged here and that no release holds
([the ruling](https://github.com/partsfoundry/crate-workflows/issues/550#issuecomment-8084277191)).
The dispatch, the checks before and after it, and what the rule does not cover are in
[README.md, "The weekly release"](README.md#the-weekly-release).

## What gates this repository itself

`script/lint` runs in `.github/workflows/selftest.yml` beside a live call of every reusable
workflow against `sample/`, a fixture crate. The selftest is the proof that a change here still
runs; a change that only edits YAML and never sees a green selftest is not done. The tooling is written for a Linux host: `helpers/requires_linux.sh` refuses any other and names the container to run, which the `Dockerfile` at the repository root builds. That file is not part of the standard, and is maintained only as far as it is used.

## Comments and names

Crate repositories follow nife's comment standard (ruled 2026-11-01 UTC), which is
[section 267 of nifeos/nife](https://github.com/nifeos/nife/blob/main/design/decisions/0267-a-comment-states-the-constraint-as-it-is-now.md)
(a comment states the constraint as it is now).

Two prose gates run in `check / standalone` beside the passive-voice and history gates, with a
ceiling of 0 and no baseline. `helpers/prose_acronyms.py` wants every acronym expanded at its first
use (per file for documents, once per crate for doc comments), in `Extensible Firmware Interface (EFI)` or `EFI (Extensible Firmware Interface)`
form, unless `helpers/prose_acronyms.toml` allows it; keep that allowlist short.
`helpers/prose_figures.py` refuses the phrases in `helpers/prose_figures.toml`, and every entry
there needs a plain replacement, which the failure prints. Both read doc comments through
`helpers/prose_text.py`. `helpers/readme_test_counts.py` refuses a README sentence that states a count of tests and says to state the test command instead; its exemptions, each with a reason, are in `helpers/readme_test_counts.toml`. A new gate of this kind gets a selftest with a bad and a good fixture.

A crate carries a `Name:` block at its own name in its crate root docs (the `crate` kind, or `program`
in `src/main.rs`) and at every public interface name it publishes, in the grammar of
`design/naming/provenance.md` in `nifeos/record`: a state of `provisional`, `unrecorded`, `recorded`
or `ratified`, and on `ratified` the date, as `Name: ratified 2026-12-15 (UTC).` with no citation
field. A release publishes `ratified` names only; the publish gate refuses any public name whose
block is missing or does not read `ratified`, and `check / standalone` reports such names without
refusing the merge.
`standalone.py` accepts the block form. The naming rules still hold after a crate moves: `check / standalone` runs
`helpers/spelled_out.py`, `unit_symbols.py`, `access_widths.py`, `register_names.py`,
`british_spelling.py`, `service_model.py`, `contract_names.py`, `question_shape.py` and
`ordinals.py` (name provisional) over every name the crate defines, with the words in
`helpers/naming_words.toml`, a ceiling of 0 and no baseline. `ordinals.py` refuses `first` or `last`
immediately before a position noun (`word`, `register`, `argument`, `parameter`, `result`, `field`,
`operand`, and the width compounds `dword`, `double_word` and `double word`), and any ordinal past
`first` except `second` immediately after `per`; a name whose sense adjacency cannot read takes an
exemption with its reason in the crate's `.github/name-exemptions` (`<module path>::<NAME>
<reason>`), and an entry matching no name is reported without failing. A name that mirrors a
datasheet, a specification or the standard library keeps its spelling by saying so at the item: its
doc comment's first paragraph names it and its source as `(<name>, <source>)`, and a
`#[doc(alias)]` carries the plain-English name. A package or program name, which has no item, is kept
by opening the crate root docs with `(<name>, <source>)`. `helpers/rust_names.py` holds the form, and
a kept name that lacks either part fails. An integer constant (a register, bit, field or command) is
never kept: it takes the spelled-out name, and the source spelling goes in `#[doc(alias)]`.
`register_names.py` holds the register rules, which take no kept form: a register offset ends
`_REGISTER` (in an inline `mod registers` or a file such as `src/registers.rs`), a mask ends `_MASK`,
an integer constant that states its own name as its source is renamed with the source spelling in
`#[doc(alias)]`; an address in memory is virtual or physical, and a size, length or limit carries
its unit. The qualifiers an address may take and the words that give a size its unit are the
`[address_qualifiers]` and `[size_units]` tables in `helpers/naming_words.toml`, so the term
`base address register` and a size `exponent` pass. A name the register rules refuse is accepted
only by one exact entry with its reason in the crate's `.github/register-name-exemptions`
(`<path> <name> <reason>`), which fails when it matches no refused name and leaves every other
naming check reading the file.
`helpers/abbreviations.py` runs beside them as a report, never a failure: it lists each component
of a name that is not an English, technical or accepted word. A word joins
`helpers/technical_words.txt` when engineers say it whole, and `[accepted]` when nobody says its
expansion; either change keeps its selftest green.

The README's badge row is held by `helpers/readme_badges.py` in `check / standalone`, where a finding
fails, and by `weekly / crates.io badges`
for the crates.io and docs.rs pair. The row may link the repository the crate's `Cargo.toml` names
as well as the repository running the check. `check` also asks crates.io whether the crate is published, so
the pair is required once it is and refused before it; trouble reaching crates.io prints a notice and
skips that one judgment. A change to the row changes `scaffold/README-crate.md`,
`sample/README.md` and the helper's header together.

A README's `## How it differs from` section names each crate it compares at the version read, and
`docs/compared-crates.toml` records that version and the date; a crate whose comparison lives on
another page names that page in `comparison-section-file` in that file, and absent the key the
README is read. `helpers/compared_crates.py` holds the two together in `check / standalone` (a
finding fails) and asks crates.io weekly in `weekly / compared crates`, which keeps one issue per
crate. A word that trips the check in plain prose joins `PROSE_WORDS` there only when no crate the
README could mean goes by it.

Three README reports run beside it, also never a failure: `helpers/readme_acronyms.py` (an acronym
used before the README or the crate root's doc comment defines it), `helpers/inflated_wording.py`
(the phrases in `helpers/inflated_wording.toml`) and `helpers/readme_sections.py` (the section order
its header states). A change to the order changes
`scaffold/README-crate.md` and `sample/README.md` with it; `script/lint` fails when the sample has a
finding.

The workflow YAML is linted by `actionlint`, required in `script/lint`. Its version and checksum
are pinned in `helpers/install_actionlint.sh`; a bump re-checks the `-ignore` patterns in
`script/lint`, each of which names one property and says why.

Prose and comments are spell-checked by `helpers/typos_gate.sh` (typos, en-us locale), which
`check / standalone` runs over the crate with the crate's own `_typos.toml`. The tool version is
pinned in `check.yml` and `selftest.yml` together; a bump changes both. The template's own
`_typos.toml` excludes the files that list British spellings on purpose.
