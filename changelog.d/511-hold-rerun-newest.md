- `helpers/hold-rerun.sh` reruns only the newest hold run on the head when it failed or was
  cancelled, so its reruns of older runs no longer cancel each other where the hold workflow has a
  per-ref concurrency group (#511).
