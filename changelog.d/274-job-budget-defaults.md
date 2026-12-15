- Every heavy job now takes its minutes from `BUDGET_DEFAULTS` in `helpers/job_budget.py`: falsify,
  drift, msrv, semver, fuzz, publish and mutation-diff at 30, miri and mutation at 60, and gate at
  90. A job the table does not name falls back to 20 minutes. The caller's
  `.github/ci-job-budgets` holds only a raise above its job's default, and the template's file and
  the scaffold's are gone. A crate adopts the release and deletes the raises that now equal their
  defaults in one commit (#274).
