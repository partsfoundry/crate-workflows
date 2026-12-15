## Comparisons with other crates

| part | does |
|---|---|
| a README's `## How it differs from` section | names each crate it compares at the version read (`fatfs 0.3.6`), and links the file below |
| `docs/compared-crates.toml` (provisional) | one `[[crate]]` per compared crate: `name`, `version`, `read` (the UTC date); `helpers/compared_crates.py` states the format, its gaps and the designs rejected |
| `[[project]]` in the same file | a compared project that is not on crates.io (a driver inside an operating system, a manual page): `name`, `repository`, `revision` (a release tag for a large repository, a full commit for a small one, with an optional `path`), `read`; the section names it and cites the revision, and the weekly run asks the repository by git whether a newer tag of the same shape exists or the path has changed |
| `check / standalone` | fails, offline, when the section and the file disagree: a crate named without its entry, an entry the section never names at its version, a version changed in one place only, a section or file without the other |
| `weekly / compared crates` | asks crates.io (User-Agent `crate-demand-check`) whether a crate has released past the version read, pre-releases included; on the caller's scheduled or dispatched default-branch run it keeps one `compared-crates` issue (provisional): opened when one is behind, rewritten with one comment when the list changes, left alone when it does not, closed when none is behind; a network failure is a notice and leaves the issue alone; filing never fails the run, and needs the caller's `issues: write` |
