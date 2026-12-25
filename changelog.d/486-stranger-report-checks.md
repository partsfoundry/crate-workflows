- `check / standalone`'s service-model prose check and Markdown link check skip a stranger run report
  (`docs/stranger-test-runs/YYYY-MM-DD.md` at the repository's root or beside a `Cargo.toml`), so a
  report kept unchanged no longer fails the job (#486).
  A repository that vendors `helpers/service_model.py` or `helpers/check_links.py` vendors
  `helpers/stranger_reports.py` beside it.
