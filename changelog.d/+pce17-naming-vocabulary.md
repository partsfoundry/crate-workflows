- The naming rules learn two words and a per-name exemption: `base` joins `[address_qualifiers]`
  in `helpers/naming_words.toml` so the specification's term `base address register` passes the
  address rule, and `exponent` joins `[size_units]` as the field's own word for a size dimension;
  `helpers/register_names.py` reads the caller's `.github/register-name-exemptions`, one
  `<path> <name> <reason>` per line, to accept one exact item, failing on an entry with no reason or
  one that matches no refused name while every other naming check still reads the file
  (partsfoundry/jh7110_pci_express#22).
