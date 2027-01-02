- `helpers/own-crates.txt` is gone: the labeler approves an own crate only from the run-time check
  of its repository's `.github/repository-settings.toml` and crates.io owners, and holds on a
  failed or missing answer. The release gate judges a dependency of ours the same way, the scaffold
  carries `.github/repository-settings.toml`, and the readers in nifeos/agent_workflow follow in
  nifeos/agent_workflow#1227.
