- `check / standalone`'s naming step refuses a name that tells a position or an instance apart by
  ordinal: `first` or `last` immediately before a position noun (`word`, `register`, `argument`,
  `parameter`, `result`, `field`, `operand`, and the width compounds `dword`, `double_word` and
  `double word`), and any ordinal past `first` except `second` immediately after `per`. A name
  whose sense adjacency cannot read takes an exemption line with its reason in the crate's
  `.github/name-exemptions`, and an entry matching no name is reported without failing; the new
  `helpers/ordinals.py` (provisional name) holds ceiling 0 and no baseline
  (partsfoundry/crate-workflows#337).
