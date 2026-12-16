- `check / standalone`'s prose caps step reads a caller's `README*` and `CHANGELOG.md` again, and
  its step name is `prose caps (README, CHANGELOG)` again. `docs/*.md` is read by `script/lint`
  over this repository's own documents, never by the reusable step: a crate's older documentation
  is a per-crate rollout with its own `.github/prose-caps-baseline` rows on
  crate-workflows#332, not a gate sixteen crates take on one pin bump. `--baseline` stays in
  `helpers/prose_caps.py`, a row for a file the run does not read is still left to the run that
  reads it, and every required status check names a job (`check / standalone`), never a step
  (#323).
