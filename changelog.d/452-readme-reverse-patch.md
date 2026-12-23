- `scaffold/README-crate.md` reverses a falsification patch with `patch -R`, which leaves other
  uncommitted changes under `src` in place, where `git checkout -- src` discarded them (#452).
