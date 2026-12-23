- `check / standalone`'s vocabulary check and spelling step skip `docs/stranger-test-runs/`, so a
  stranger run's report committed unchanged passes both. Every other text file is still read, and
  `helpers/typos_gate.sh` with a file list checks exactly the files it is given (#451).
