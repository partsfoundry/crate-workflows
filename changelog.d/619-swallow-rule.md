- A caller may no longer silence a required check at the call site: `helpers/workflow_shape.py`
  refuses `continue-on-error: true` on a job that calls a reusable workflow and a pipeline into
  `tee` without `shell: bash` or `set -o pipefail`, and `check / supply-chain` runs it over the
  caller's workflows. `script/lint` runs the same rule over the template's workflows and the
  `scaffold/` callers (#619).
