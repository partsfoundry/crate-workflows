- `scaffold/deny.toml` states the tag-or-`rev` source rule: a git dependency is pinned by `tag` to a
  release tag when the crate has one, and by `rev` to a commit that has landed on its repository's
  main only while it has no release tag (#564).
