- A refold dispatch of `release-weekly.yml` may name a commit on `main` with `fragments-commit`,
  and the fold takes corrected `changelog.d/` text from that commit for the shipped fragments.
  Names the commit lacks keep the tag's text, and fragments main added after the tag stay for a
  later release (#469).
