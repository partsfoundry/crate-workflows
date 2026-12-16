- The template's own `docs/` is read by the prose gates now. `helpers/prose_caps.py` takes
  `--baseline`, a file of `<path> <cap> <measured> <reason>` rows that holds a finding the tree
  cannot pay yet. A row holds exactly the number it records, so a document that grows fails, and a
  row whose finding is gone fails until it is dropped. `check / standalone` reads `README*`,
  `CHANGELOG.md` and `docs/*.md` against the caller's `.github/prose-caps-baseline`.
  `script/lint` reads this repository's own `docs/` with the same baseline, and its acronym and
  figure gates read `docs/` too. The seven caps this tree cannot pay today are recorded there with
  their reasons. `docs/reusable-workflows.md`'s 58-word sentence is split into three, and
  `docs/ratified-names.md` writes the rustdoc placeholder as `<dir>` rather than `DIR`, which the
  acronym gate read as an unexpanded acronym (#321).
