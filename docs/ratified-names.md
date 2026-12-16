# The record of a name, and the reader that checks it

*Provisional title, and provisional command names. `name_block`, `name-block:`, `public names`,
`name_census_json` and `name-census:` were minted by the lanes that added the reader and the census
(`#300`), and naming is an architect's. The publish refusal below is the ruling of 2026-12-15: it is
on for every crate at once, with no switch and no default-off.*

## The record is the block at the name

A name's provenance lives at the name, in one `Name:` block in the doc comment of the thing it
names. The tree keeps no table, because a table every lane adding a name must edit is the conflict
shape that produced three section-number collisions in a day. The grammar is
`design/naming/provenance.md` in `nifeos/record`; this file states what this repository reads of it,
and what a reader here does not read.

The block has four states:

| State | Means |
|---|---|
| `provisional` | whoever chose the name expects it to change |
| `unrecorded` | nothing in the tree or its history says why the name is what it is |
| `recorded` | something outside the block argues the name, and no architect ruled |
| `ratified` | an architect ruled, with the date |

And these are the forms:

```
Name: ratified 2026-12-15 (calef, universal_serial_bus_host#95).
Name: ratified 2026-11-20 (UTC).
Name: recorded (milestone 96). <what the tree already argues, and what it does not settle>
Name: unrecorded. <what the history does and does not say>
Name: provisional, minted 2026-11-28 (UTC) by lane/e1000e-rx-latency.
```

A block opens with `Name:` after a comment prefix and at most one space, and runs from that line to
the end of its comment run, across paragraph breaks. The convention puts it in the last paragraph
of the comment, which is where a reader already looks. Exactly one block belongs in a comment run:
a second `Name:` line in the same run is a finding, because nothing reads past the first.

## Where a block sits in a crate this repository serves

| Kind | Where |
|---|---|
| `crate` | a `//!` paragraph in the crate root's header, which is `src/lib.rs` or the manifest's `[lib] path` |
| `program` | the same `//!` paragraph in `src/main.rs`, for a crate whose only target is a `[[bin]]` |
| `item` | a `///` paragraph in the doc run above the function, constant, static, type, trait, module, field or variant |

The crate's own block and every item's block take the same grammar. A module whose body lives in
another file takes its block above the `pub mod` declaration in the parent file; the reader
resolves the module's census span, which is the first line of the module file, to that declaration.
A `package` block in a `Cargo.toml`, a `module` block in a file that is not a crate root, and the
blocks of documentation directories and documents are the grammar's other four kinds, and none of
them is a name a crate publishes, so this reader does not read them.

## What the reader accepts, and what it reports

`helpers/name_block.py` implements the grammar as the tree already reads it. The parenthetical is
never read, so a citation and a timezone are the same text to it. The date is the one field read
beyond the state word, and it is read as form: that it is a day the calendar has, and not a day
after the run.

| Text after `Name:` | State | The reader |
|---|---|---|
| `ratified 2026-12-15 (calef, universal_serial_bus_host#95).` | `ratified` | well formed |
| `ratified 2026-11-20 (UTC).` | `ratified` | well formed |
| `ratified 2026-08-04 (calef, milestone 96). Refused `x` (why).` | `ratified` | well formed |
| `ratified 2026-12-15.` | `ratified` | well formed: no parenthetical is required |
| `ratified (calef, #95).` | none | finding: `ratified` carries no date |
| `ratified <YYYY-MM-DD> (<who>, <where>).` | none | finding: a placeholder date places no ruling |
| `ratified 2026-02-30 (UTC).` | none | finding: the calendar has no such day |
| `recorded (milestone 96). ...` | `recorded` | well formed |
| `recorded. ...` | none | finding: a `recorded` that cites nothing has not made its claim |
| `unrecorded. ...` | `unrecorded` | well formed |
| `provisional. ...` | `provisional` | well formed |
| `shipped. ...` | none | finding: not one of the four states |

Three more shapes are reported, and none of them is a state:

- a line that reads as a header and is not the one read, because markdown sits between the comment
  marker and `Name:`, because it is indented more than the one space the parse allows, because
  another comment marker sits in front of it, or because it is a second block in the same run;
- an ad-hoc opener such as `**Provisional name**`, which reads as a record to a person and is
  invisible to the parse;
- a block whose first sentence claims more than the one name it sits on, as `every constant below`
  does. A block records one name, and each name it claims needs its own block.

A backticked `` `Name:` `` is a mention of the convention and not a block, which is why this file
can show the forms. A name with no block at all is not a finding here: a report that failed every
`pub` item in every crate at once would hold every unrelated merge behind a review nobody can
hurry.

## The commands

```
python3 helpers/name_block.py check --manifest Cargo.toml [--summary FILE] FILE...
python3 helpers/name_block.py check --manifest Cargo.toml --census NAMES --ratified FILE...
python3 helpers/name_block.py list  --manifest Cargo.toml --census NAMES
python3 helpers/name_block.py --selftest
```

`check` reads the crate's own block from the manifest's root docs and every `Name:` block in the
files it was passed, prints each finding as two lines (the finding, then its fix), and ends with
`name-block: 12 blocks read, every one well formed.` when there is nothing to report. Without
`--ratified` it exits 0 on every finding, because it is a report and the only refusing mode is the
publish's. It exits 2 when the call cannot be read: no `.rs` file was passed, a file named does not
exist, or the manifest names no crate.

`--summary FILE` appends the same report to that file as Markdown, for `$GITHUB_STEP_SUMMARY`.

`list` prints one line per name, `<file>:<line> <kind> <path> <state>`, the crate's own name first.
A name with no block shows `-`. A block the parse cannot read also shows `-`, with its finding on
standard error, because a state the record does not hold is not a state to print. `list` never
fails on a finding; it exits 2 only when the census cannot be read, holds no name, or belongs to
another crate.

`NAMES` is one line per name, `<file>:<line>` then a tab, `<kind>` then a tab, and `<path>`, the
name a client writes (`universal_serial_bus_host::report_values::MAXIMUM_VALUE_BITS`).
`helpers/name_census_json.py census` writes it from the crate's rustdoc JSON.

`--ratified` is the refusing mode, and it prints the whole list of unratified names rather than the
first. `check` without it stays a report: `check / standalone` runs that mode in one step after the
naming step and before the abbreviations report, writes the same report to the job summary, and
refuses no merge.

## The census is rustdoc JSON

`cargo +nightly rustdoc --lib --all-features --target-dir <dir> -- -Zunstable-options --output-format
json` writes one document, and `helpers/name_census_json.py` walks it. The artifact is the only
reader of visibility: a private module's item, a `pub(crate)` item and a `#[doc(hidden)]` item are
absent, and the walk adds no second lexer. It lists every client-nameable name, not only top-level
items: a public field, an enum variant and its named fields, a trait's required and provided items,
and an inherent impl's public associated functions, constants and types. A method of `impl Trait for
Type` is skipped because the trait owns the name. The crate's own name is the first line, kind
`crate`, or `program` for a crate whose only target is a `[[bin]]`.

The walk refuses rather than writing an empty or foreign file: a missing or malformed artifact, an
unknown `format_version`, an artifact whose root names another crate, and an artifact holding no
name beyond the crate's own all exit 2. A format change must never turn the census into an empty
set.

## The publish refusal

`release.yml` runs one step, `every public name is ratified`, in `rehearse` and in `publish`, after
the toolchain install and before the first cargo command that could upload. It opens with the
`crate_info.py published` guard the stranger-test step already uses: a crate with `publish = false`
prints one line and stays green, because no release publishes it. Otherwise it installs nightly,
writes `NAMES`, and runs `name_block.py check --census NAMES --ratified` over the crate's `.rs`
files.

For every line of `NAMES` the gate finds the item's doc run, reads its first `Name:` block, and
passes only `ratified` with a date that is a real day on or before the run. No block, `provisional`,
`recorded`, `unrecorded` and a block the parse cannot read all stop the release. Every unratified
name is printed, one finding and its fix per name, and the run ends with:

```
name-block: 55 public names, 55 unratified; this release publishes none of them.
name-block: ratify each block above and dispatch the release again at this commit.
```

Exit 1 is the refusal. Exit 2 is a call that cannot be read: no `.rs` file was passed, the census
is missing, holds no name, holds no name beyond the crate's own, or belongs to another crate. An
empty set is never a pass.

The gate has no per-crate switch and no default-off setting. Ruled 2026-12-15 (UTC): it arrives with
the template and applies at the next pin bump, so a crate's next release is blocked until its record
is complete. The remedy is to ratify the names and re-dispatch at the same commit, not to disable
the step.

A `dry-run: true` release goes to `rehearse`, which runs the same gate and publishes nothing: a
refusal there is red and reports every unratified name, and a clean rehearsal only packages. A real
publish that refuses has already made its tag in `tag`; crates.io has nothing, and a re-dispatch at
the same commit after ratification resumes the publish (`helpers/existing_tag.py`). `tag` is never
moved or deleted.

`fixtures/release-names` is a fully ratified fixture. `selftest.yml` runs the census and the gate
over it, removes one block from one file and requires exit 1 naming that one name, then restores
the block and requires exit 0.

## Limits

- **The parenthetical's content is never read.** `(UTC)` and `(calef, milestone 96)` are the same
  text to this reader, so a block that names a timezone says a ruling is recorded without saying
  who made it. Requiring `<who>, <where>` is a grammar change and not this reader's.
- **The date is form only.** Whether the ruling happened on that date is not a question a script
  can answer, and this one does not ask it.
- **A `recorded` citation is form only.** The reader checks that the citation is there, never that
  it says what the block claims.
- **Refusals are not read here.** A block may record the names it refused, and nothing in this
  reader counts them.

The grammar's own account of the states, the forms and the two limits above is
`design/naming/provenance-limits.md` in `nifeos/record`.
