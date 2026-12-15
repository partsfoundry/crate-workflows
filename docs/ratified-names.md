# The record of a name, and the reader that checks it

*Provisional title, and provisional command names. `name_block`, `name-block:` and `public names`
were minted by the lane that added the reader (`#300`, part one), and naming is an architect's. The
names a crate publishes are the other half of this file, and they land with the parts below.*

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

The crate's own block and every item's block take the same grammar. A `package` block in a
`Cargo.toml`, a `module` block in a file that is not a crate root, and the blocks of documentation
directories and documents are the grammar's other four kinds, and none of them is a name a crate
publishes, so this reader does not read them.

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
python3 helpers/name_block.py list  --manifest Cargo.toml --census NAMES
python3 helpers/name_block.py --selftest
```

`check` reads the crate's own block from the manifest's root docs and every `Name:` block in the
files it was passed, prints each finding as two lines (the finding, then its fix), and ends with
`name-block: 12 blocks read, every one well formed.` when there is nothing to report. It exits 0 on
every finding, because it is a report and the only refusing mode is the publish's. It exits 2 when
the call cannot be read: no `.rs` file was passed, a file named does not exist, or the manifest
names no crate.

`--summary FILE` appends the same report to that file as Markdown, for `$GITHUB_STEP_SUMMARY`.

`list` prints one line per name, `<file>:<line> <kind> <path> <state>`, the crate's own name first.
A name with no block shows `-`. A block the parse cannot read also shows `-`, with its finding on
standard error, because a state the record does not hold is not a state to print. `list` never
fails on a finding; it exits 2 only when the census cannot be read, holds no name, or belongs to
another crate.

`NAMES` is one line per name, `<file>:<line>` then a tab, `<kind>` then a tab, and `<path>`, the
name a client writes (`universal_serial_bus_host::report_values::MAXIMUM_VALUE_BITS`). Part one
takes a hand-written file; the reader that writes it from rustdoc JSON is part three.

## What this reader does not do yet

- No workflow calls it. The merge-time report in `check / standalone` lands with part two, because
  part two is also what lets a crate carry a block at all: `helpers/standalone.py` refuses one
  today, and `AGENTS.md` says a crate carries none, so the tree may not carry a step that reads
  what the repository's rule refuses. The publish refusal is part four.
- It reads no census and runs no build. The public surface comes from rustdoc JSON, in part three.
- It never refuses a name, for any state. A release refuses an unratified name, and that is part
  four.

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
