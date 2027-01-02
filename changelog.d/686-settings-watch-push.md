- A push run of `settings watch` runs the `settings_watch.py` and `check-settings` selftests without
  secrets. The live watch runs on the schedule and on `workflow_dispatch`, where a missing secret
  still fails red and names it.
