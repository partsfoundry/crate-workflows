- A caller grants every permission the workflow it calls names. `helpers/caller_permissions.py`
  reads each job's `permissions:` from the reusable workflow and fails a caller that grants less,
  naming the file and the permission. The release gate dispatches `mutation.yml` and waits for it,
  so a release caller without `actions: write` fails at the first release it cuts, in every caller
  at once; `script/lint` now refuses that caller here instead (#340).
