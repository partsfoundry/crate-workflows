- The draft check accepts only a visible `Blocked on:` line: a line inside an HTML comment is no
  longer read by `helpers/draft_blocked_on.py`, and the pull request templates, `scaffold/README.md`
  and `docs/draft-pull-requests.md` say so. The stale sweep reads the line through the same helper,
  so a draft whose line is empty or hidden gets the sweep's second label. A crate that copied the pull request
  template earlier takes the new text by hand (#441).
