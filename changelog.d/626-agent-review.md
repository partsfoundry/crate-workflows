- The new shared `agent-review.yml` workflow posts the `agent review` commit status. It succeeds
  only when the reviewer App approved the exact head commit after the last base change, whether a
  person or GitHub made that change. It reads every pull request of a merge group again and reports
  on the queue's commit. Its caller is `scaffold/caller-workflows/agent-review.yml`.
