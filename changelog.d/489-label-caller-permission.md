- `helpers/caller_permissions.py` refuses a `label.yml` caller that does not grant
  `pull-requests: write`, which the `label` job needs to add and remove `needs-architect` (#489).
