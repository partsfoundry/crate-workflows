- The tooling is written for a Linux host, and says so. `helpers/requires_linux.sh` exits non-zero
  when `uname -s` is not `Linux`, names the container to run instead, and is called first by
  `script/lint`, `script/apply-settings` and `script/check-settings`. The `falsify-macos` selftest
  job is gone: nothing here is proved on a Darwin host, and `AGENTS.md` no longer says a change to
  `helpers/falsify.py` must pass there. `helpers/falsify.py`'s header and its process and `patch`
  comments say Linux rather than POSIX tested against manual pages. A `Dockerfile` at the repository
  root carries the same gates for a host that is not one; it is not part of the standard, no
  workflow builds it, and it is maintained only as far as it is used (#309).
