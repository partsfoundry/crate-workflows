- `helpers/name_block.py` (provisional name) reads the `Name:` provenance block that the naming
  grammar puts at a name, and reports every block in a crate that is malformed, doubled, ad hoc, or
  claims more than the one name it sits on. `check` is a report that exits 0 on every finding;
  `list` prints each name in a census file with its state, and `-` when the name has no block. It
  reads the date as form: the state, the date on `ratified`, and a day the calendar has rather than
  one after the run. No workflow calls it yet; the merge-time step and the publish refusal are
  later parts of the same work, and no caller changes (#300, part one).
