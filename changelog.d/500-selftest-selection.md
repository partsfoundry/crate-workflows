- This repository's selftest runs on a pull request the jobs that its diff touches and runs every
  job in the merge queue. Its required `release` job fails when any selected job did not succeed
  (#500).
