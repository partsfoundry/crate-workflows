- A Dependabot template bump to a release on main brings the shared copies with it. They arrive in
  one app commit on the bump branch. `shared-copies.toml` names them. That commit is judged by
  content. Each changed shared copy must equal what `sync` produces for the pinned release. A
  changed workflow may move only template pin lines. A difference goes to dependency review. A
  failed `sync` job leaves the pull request unarmed. `weekly / shared copies` now fails on a
  finding. partsfoundry/crate-workflows#642 lists the callers that must run `sync` by hand once.
