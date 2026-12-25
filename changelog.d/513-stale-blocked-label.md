- `stale-pull-requests.yml` labels the shapes it called `blocked` (a conflict, a branch behind or
  failing while armed, or a draft with no `Blocked on:` line) with `stuck` by default, and leaves
  `blocked`, the shared hold label, alone unless a caller passes it as `blocked-label`. A repository
  that adopts the release removes a leftover `blocked` label by hand when no reason remains, as
  `docs/stale-pull-requests.md` states (#513).
