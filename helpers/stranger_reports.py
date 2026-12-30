#!/usr/bin/env python3
"""Which files are a stranger run report, kept unchanged and so not judged as a crate's own text.

    python3 stranger_reports.py --selftest

"Recording the run" in `docs/stranger-test.md` has a maintainer commit the report of a run unchanged as
`docs/stranger-test-runs/YYYY-MM-DD.md`. It quotes terminal output, and a link in it is relative to
where the stranger wrote it, so `service_model.py --prose` and `check_links.py` skip it. They skip
nothing else: the folder sits at the repository's root or beside a `Cargo.toml`, the file sits
directly in it, and its name is a date and `.md`. Any other file there is read like the rest of the
tree, and so is a link from another file to a report.

Name: provisional, like every name here.
"""

import re
import sys
from pathlib import Path

REPORT_NAME = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}[.]md')


def is_report(path):
    """Whether `path`, relative to the repository's root, names a stranger run report."""
    path = Path(path)
    if path.parts[-3:-1] != ('docs', 'stranger-test-runs'):
        return False
    if not REPORT_NAME.fullmatch(path.name):
        return False
    root = path.parents[2]
    return root == Path('.') or (root / 'Cargo.toml').is_file()


def without_reports(paths):
    """`paths` in order, less the reports; a line on standard output counts what was left out."""
    kept = [path for path in paths if not is_report(path)]
    if len(kept) != len(paths):
        print(f'stranger run reports skipped: {len(paths) - len(kept)}')
    return kept


def selftest():
    import tempfile
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        crate = Path(tmp) / 'crate'
        crate.mkdir()
        (crate / 'Cargo.toml').write_text('')
        for path, want in (
                ('docs/stranger-test-runs/2026-12-22.md', True),
                ('./docs/stranger-test-runs/2026-12-22.md', True),
                (f'{crate}/docs/stranger-test-runs/2026-12-22.md', True),
                (f'{crate}/notes/stranger-test-runs/2026-12-22.md', False),
                (f'{tmp}/other/docs/stranger-test-runs/2026-12-22.md', False),
                ('README.md', False),
                ('docs/2026-12-22.md', False),
                ('docs/stranger-test-runs.md', False),
                ('docs/stranger-test-run-2026-12-22.md', False),
                ('docs/stranger-test-runs/README.md', False),
                ('docs/stranger-test-runs/2026-12-22.rs', False),
                ('docs/stranger-test-runs/2026-12-22.md.rs', False),
                ('docs/stranger-test-runs/2026-12-22-notes.md', False),
                ('docs/stranger-test-runs/more/2026-12-22.md', False),
                ('docs/stranger-test-runs/../stranger-test-runs/2026-12-22.md', False),
                ('stranger-test-runs/2026-12-22.md', False)):
            got = is_report(path)
            if got != want:
                failures += 1
                print(f'FAIL {path}: got {got}, want {want}', file=sys.stderr)
    print(f'stranger_reports selftest: {"FAILED" if failures else "ok"}')
    return 1 if failures else 0


if __name__ == '__main__':
    if sys.argv[1:] != ['--selftest']:
        sys.exit(__doc__)
    sys.exit(selftest())
