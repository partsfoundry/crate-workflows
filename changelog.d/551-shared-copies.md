### Shared copies in a release bump

- `shared-copies.toml` lists the whole files and page parts a release bump carries, and `helpers/shared_copies.py` checks or syncs them.
- `.github/shared-copy-exceptions` lets a repository keep a shared copy different with a reason.
- `weekly / shared copies` warns when a shared copy differs from the pinned release.
- `canary adopt` moves the shared copies with its adoption pull request.
