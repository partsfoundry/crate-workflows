- `check / standalone`'s naming step refuses a register accessor whose name gives its width as a
  numeral or a width word: a trait method's `read_dword`, `read_double_word`, `read_word` and
  `read_byte`, and any function's `read32`, `write16` or `read8`, take the type they move
  (`read_u32`, `write_u16`, `read_u8`). A field keeps the specification's word, so `dword` is
  spelled `double_word` and the new `helpers/access_widths.py` judges the accessor instead; its
  name is provisional. The template's own `sample/` passes both checks unchanged
  (partsfoundry/crate-workflows#341).
