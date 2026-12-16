- `helpers/name_block.py` (provisional name) resolves a renamed re-export at its `use` line and a
  macro invocation at the line that emits the name, gives both the exact missing-block findings and
  fixes, and expands its `--selftest` to cover every ratified-mode case the #300 specification
  promised (#352).
