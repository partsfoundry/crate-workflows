- `helpers/orphan_modules.py` judges every `.rs` file the checkout tracks against the nearest
  `Cargo.toml` above it that declares a `[package]`, at any depth, so a fuzz target under `fuzz/`
  and a tool crate under `tools/widget/` get the verdict a `src/` file already had, and a nested
  package keeps being judged on its own manifest. A file under no such manifest is out of scope: the
  run prints one notice for it and states the count in its success line. `--root` names the
  directory judged and read from git, and `--src` is refused with exit 2 and the replacement on the
  line, so no caller keeps a rule that judges whatever is on disk. A caller takes the change up with
  its next pin bump; a file the wider judgment reports needs a `mod` declaration or an entry in
  `.github/orphan-modules-exemptions` (#249).
