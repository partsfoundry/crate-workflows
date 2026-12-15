#!/usr/bin/env python3
"""Fold the released entries of a CHANGELOG's `## Unreleased` section under a release heading.

    python3 helpers/changelog_fold.py notes  <released-changelog>
    python3 helpers/changelog_fold.py fold   <current-changelog> <released-changelog> <tag> <date>
    python3 helpers/changelog_fold.py --selftest

`notes` prints the Unreleased entries of the changelog as it stood at the released commit: the
release's notes. `fold` rewrites the changelog as it stands now: each entry (a `- ` bullet and its
two-space continuations, or a `### ` title with its bullets) that was already in the released
commit's Unreleased section moves under a new `## <tag> (<date>)` heading; an entry added after that
commit stays under Unreleased, which reads `Nothing yet.` when nothing is left. Nothing in the
released entries changes.
"""

import sys

UNRELEASED = '## Unreleased'
EMPTY = 'Nothing yet.'

# The three unit shapes split() reads: a bullet entry then a heading entry, a heading entry then a
# bullet entry, and the v19 block whose last bullet is followed, with no blank line, by the marker an
# empty block carries. The marker is no entry, so the bullet unit ends before it and drops it.
SPLIT_SHAPES = (
    ('a bullet entry then a heading entry',
     '## Unreleased\n\n- b one\n  b cont\n\n### Fixed\n\n- a one\n- a two\n\n## v1 (2026-01-01)\n\n- old\n',
     ['- b one\n  b cont', '### Fixed\n\n- a one\n- a two']),
    ('a heading entry then a bullet entry',
     '## Unreleased\n\n### Fixed\n\n- a one\n- a two\n\n- b one\n  b cont\n\n## v1 (2026-01-01)\n\n- old\n',
     ['### Fixed\n\n- a one\n- a two', '- b one\n  b cont']),
    ('the v19 marker line',
     '## Unreleased\n\n- The scaffold no longer requires a pull request to say that an agent wrote it. '
     '`CONTRIBUTING.md` says\n  contributors may use any tools and that saying which is up to the author, '
     'and the pull request\n  template drops the disclosure line. A crate repository holds its own copy of '
     'both files, so each\n  one carries the same edit.\nNothing yet.\n\n## v18 (2026-12-12)\n\n- old\n',
     ['- The scaffold no longer requires a pull request to say that an agent wrote it. '
      '`CONTRIBUTING.md` says\n  contributors may use any tools and that saying which is up to the author, '
      'and the pull request\n  template drops the disclosure line. A crate repository holds its own copy of '
      'both files, so each\n  one carries the same edit.']),
)


def split(text):
    """(before, entries, after): the lines above Unreleased, its units, the lines from the next heading.

    A unit is one entry as the released section states it. A bullet unit is a `- ` line and the lines
    after it that begin two spaces; it ends at the first line that does neither, and at a blank line.
    A heading unit opens at a `### ` line, takes the blank line after the title and the adjacent
    bullets with their continuations, and ends at the first blank line after at least one bullet,
    whether a bullet entry or a `## ` heading follows it, or at the section's end.
    """
    lines = text.split('\n')
    start = lines.index(UNRELEASED)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
    entries, i = [], start + 1
    while i < end:
        line = lines[i]
        if line.startswith('- '):
            unit = [line]
            i += 1
            while i < end and lines[i].startswith('  '):
                unit.append(lines[i])
                i += 1
            entries.append(unit)
        elif line.startswith('### '):
            unit = [line]
            i += 1
            if i < end and lines[i] == '':
                unit.append(lines[i])
                i += 1
            bullets = False
            while i < end:
                if lines[i].startswith('- ') or lines[i].startswith('  '):
                    bullets = bullets or lines[i].startswith('- ')
                    unit.append(lines[i])
                    i += 1
                elif lines[i] == '' and bullets:
                    break
                else:
                    break
            entries.append(unit)
        else:
            i += 1
    return lines[:start], ['\n'.join(e) for e in entries], lines[end:]


def notes(released):
    entries = split(released)[1]
    return '\n'.join(entries) + '\n' if entries else EMPTY + '\n'


def fold(current, released, tag, date):
    before, entries, after = split(current)
    shipped = set(split(released)[1])
    out_shipped = [e for e in entries if e in shipped]
    kept = [e for e in entries if e not in shipped]
    if not out_shipped:
        return current
    unreleased = '\n'.join(kept) if kept else EMPTY
    block = [UNRELEASED, '', unreleased, '', f'## {tag} ({date})', '', '\n'.join(out_shipped), '']
    return '\n'.join(before + block + after)


def selftest():
    released = '# C\n\nintro\n\n## Unreleased\n\n- one\n  more of one\n- two\n\n## v1 (2026-01-01)\n\n- old\n'
    assert notes(released) == '- one\n  more of one\n- two\n'
    assert notes('## Unreleased\n\nNothing yet.\n\n## v1\n') == EMPTY + '\n'
    got = fold(released, released, 'v2', '2026-02-02')
    assert got == ('# C\n\nintro\n\n## Unreleased\n\nNothing yet.\n\n## v2 (2026-02-02)\n\n'
                   '- one\n  more of one\n- two\n\n## v1 (2026-01-01)\n\n- old\n'), got
    later = released.replace('## Unreleased\n\n', '## Unreleased\n\n- three\n')
    got = fold(later, released, 'v2', '2026-02-02')
    assert '## Unreleased\n\n- three\n\n## v2 (2026-02-02)\n\n- one\n  more of one\n- two\n\n## v1' in got, got
    assert fold('## Unreleased\n\nNothing yet.\n\n## v1\n', '## Unreleased\n\nNothing yet.\n\n## v1\n', 'v2', 'd') \
        == '## Unreleased\n\nNothing yet.\n\n## v1\n'
    for label, shape, want in SPLIT_SHAPES:
        got = split(shape)[1]
        assert got == want, (label, got, want)
        assert all('Nothing yet.' not in entry for entry in got), (label, got)
    print('changelog_fold: selftest ok')


def main(argv):
    if argv == ['--selftest']:
        selftest()
    elif len(argv) == 2 and argv[0] == 'notes':
        sys.stdout.write(notes(open(argv[1]).read()))
    elif len(argv) == 5 and argv[0] == 'fold':
        sys.stdout.write(fold(open(argv[1]).read(), open(argv[2]).read(), argv[3], argv[4]))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
