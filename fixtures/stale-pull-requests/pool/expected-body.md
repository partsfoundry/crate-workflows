<!-- starved-pool -->

The runner pool is starved: 3 runs are queued and none is in progress, and the oldest has waited 31 minutes (run 9001).
A queued run holds no runner, so nothing in this repository moves until one is free, and every pull request waiting on a check is waiting on this rather than on its own code.

### Recovery

1. Keep the change that unblocks the rest, and nothing else.
2. Cancel every other queued run by id: `gh run cancel <id>`. A cancelled run holds no slot.
3. Once the unblocker has landed, re-run each cancelled id: `gh run rerun <id>`. It rebuilds against the new base.

| run | queued since | waited |
| --- | --- | --- |
| 9001 | 2026-12-15T02:39:00Z | 31 minutes |
| 9002 | 2026-12-15T02:45:00Z | 25 minutes |
| 9003 | 2026-12-15T02:58:00Z | 12 minutes |
