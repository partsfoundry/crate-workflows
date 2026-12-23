- `scaffold/docs/stranger-test.md` step 4 files a finding as its own issue only when it gives a
  wrong result, is a security matter or blocks other work, and puts any other finding on the
  repository's cleanup issue. It sends a vulnerability to private reporting, never to a public
  issue, and when the report describes one, records the date now and commits and links the report
  only after the release that fixes it (#446).
