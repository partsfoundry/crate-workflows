- The stale sweep names a starved runner pool: at least one run queued, none in progress, and the
  oldest queued more than twenty minutes. It opens one `starved-pool` issue for the episode, with
  the state and the recovery (keep the change that unblocks, cancel the rest by id, re-run those
  ids once it lands). It leaves the issue alone while the pool stays starved, and comments on and
  closes it once the pool runs again. No pull request label can see this freeze. Each armed pull
  request may be green on an earlier head while the runs they share queue behind the account's
  concurrent-job ceiling. The runs fetch needs no new permission, since `contents: read` already
  reads them (#271).
