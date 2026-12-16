- `docs/when-a-shared-engine-grows.md` records the test for growing a shared engine and the verdict
  on the seven counterpart rows nifeos/record#619 left open: `helpers/workflow_shape.py` takes the
  swallow rule and runs it over a caller's workflows, `helpers/crate_release.py` becomes a caller of
  the pinned `helpers/standalone.py`, and five helpers stay in nife with their reasons.
