- `scaffold/CONTRIBUTING.md` links the shared workflows and lists the commands that check a change
  locally, and `scaffold/README.md` says the stale sweep labels a pull request quiet for an hour
  (#541).
- The release gate's own-dependency check reports a dropped response from crates.io as an answer it
  could not get, in place of a traceback (#541).
- The blocked sweep's log line for a draft says that no visible `Blocked on:` line names a blocker
  (#541).
