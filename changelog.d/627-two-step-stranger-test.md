- `scaffold/docs/stranger-test.md` now describes a stranger run as two steps: the stranger runs
  with a purpose and no checklist, then the calling lane's `senior-engineer`, on whatever model
  that lane's senior runs on, reads the journal, the report and the page and writes a
  `| Point | Outcome | Why |` assessment table. A point the stranger did not try is no failure of
  the run, and the senior files a `missed` or `went wrong` point that the report does not hold as
  a finding. A crate receives the new text in its own copy of the page with its bump to this
  release, through the shared-copy sync (#627).
