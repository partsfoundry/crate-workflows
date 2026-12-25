### The labeler judges a pull request in read-only jobs

- `label.yml` judges a pull request in two jobs, `dependency` and `semver`, that hold read permissions only, and holds it when a rule was not judged; the job `label`, which writes the label, checks out no pull request code. A caller changes nothing: its grant and the check `label / label` stay.
- `label.yml` holds a pull request that adds one of our own crates by `path` or `git` with a `version` while `helpers/own-crates.txt` does not list it, and one that tracks a submodule.
- `label.yml` holds a pull request that changes a manifest with a table, a key or a dependency entry that the rule does not read, or one that does not parse. The accepted shapes are `SHAPES` in `helpers/architect-label-rules.py`; `[patch]`, `workspace = true` and a git dependency without `rev` are not among them.
- `label.yml` approves a plain crates.io requirement on one of our own crates only when `helpers/own-crates.txt` marks it `published`. `rsext4` leaves the list.
- `label.yml` holds a pull request that moves a package to another source: from one repository to another, between a `path`, a `git` and crates.io, or to a `git` or `path` entry with a `version` where it had none. Our own crates stay approved as above.
