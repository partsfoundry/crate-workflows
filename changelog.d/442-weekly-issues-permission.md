- `scaffold-workspace/weekly.yml` grants `issues: write` on each crate's job, so a red weekly run of a
  repository of several crates can file its issue. A repository made from it adds the job's
  `permissions` block by hand; `helpers/caller_permissions.py` now checks the
  weekly, mutation, hold and label callers (#442).
