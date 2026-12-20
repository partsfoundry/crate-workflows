- `helpers/falsify.py --loom --record` replays the loom model under `--cfg loom` and writes the
  patch only when the model turns red; it looked the model up among the Kani harnesses and
  refused every loom model unless `--no-replay` was passed (#371).
