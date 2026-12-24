#!/usr/bin/env python3
"""Fold the released entries of a CHANGELOG's `## Unreleased` section under a release heading.

    python3 helpers/changelog_fold.py notes  <released-changelog> [--released-fragments <dir>]
    python3 helpers/changelog_fold.py fold   <current-changelog> <released-changelog> <tag> <date>
                                             [--fragments <dir>] [--released-fragments <dir>]
                                             [--corrected-fragments <dir>] [--trim-to <n>]
    python3 helpers/changelog_fold.py apply  <current-changelog> <released-changelog> <tag> <date>
                                             [--fragments <dir>] [--released-fragments <dir>]
                                             [--corrected-fragments <dir>] [--trim-to <n>]
    python3 helpers/changelog_fold.py --selftest

`notes` prints the entries a release publishes: the `changelog.d/` fragments first, then the
Unreleased entries of the changelog as it stood at the released commit. `fold` prints the changelog
as it stands now: each entry (a `- ` bullet and its two-space continuations, or a `### ` title with
its bullets) that was already in the released commit's Unreleased section moves under a new
`## <tag> (<date>)` heading; an entry added after that commit stays under Unreleased, which reads
`Nothing yet.` when nothing is left. Nothing in the released entries changes. `apply` writes what
`fold` prints and deletes the fragments it shipped.

`--fragments` is the fragment directory as it stands, `changelog.d` beside the current changelog by
default; an absent directory is no fragment and not an error. `--released-fragments` is the
fragment directory the released commit held, read by the caller at the tag; it defaults to absent,
which states that the released commit had no `changelog.d/`. `--corrected-fragments` is the
fragment directory a named commit on main held: a corrected fragment's text replaces the tag's in
`fold` and `apply`, while `notes` still prints the tag's text, and a shipped name it lacks keeps the
tag's text. `--trim-to` is the number of released sections kept, 2 by default, the count
`changelog_sections.py` judges at.
"""

import sys
from pathlib import Path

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


def notes(released, fragments=()):
    """The entries a release publishes: the fragments first, then the Unreleased bullets.

    A fragment entry is separated from the next by a blank line and the bullets stay adjacent,
    which is the layout `changelog_fragments.fold` gives the section, so the notes read as the
    section they become.
    """
    body = '\n\n'.join(entry for _, entry in fragments)
    bullets = split(released)[1]
    if bullets:
        body = (body + '\n\n' if body else '') + '\n'.join(bullets)
    return body + '\n' if body else EMPTY + '\n'


def read_fragments(directory):
    """The `(name, text)` pairs at `directory`, in the section order; absent is no fragment.

    The import is inside the call, not at the module's top: `changelog_fragments` imports `split`
    from this file, and the two modules must never import each other while their bodies run.
    """
    if directory is None:
        return []
    from changelog_fragments import read
    return read(directory)


def fold(current, released, tag, date, released_fragments=(), current_fragments=(), trim_to=2,
         corrected_fragments=()):
    """(text, names) from `changelog_fragments.fold`, which owns the fold from the fragment on.

    A caller with no fragment directory passes the defaults, and the text is the one this command
    printed before the fragments existed, byte for byte. `corrected_fragments` is the named
    commit's pairs: its text replaces the tag's in the fold, and `notes` still prints the tag's.
    """
    from changelog_fragments import fold as fragments_fold
    return fragments_fold(current, released, released_fragments, current_fragments, tag, date,
                          trim_to, corrected_fragments)


def apply(changelog, released_changelog, tag, date, released_fragments, current_fragments,
          trim_to=2, corrected_fragments=()):
    """0 with the changelog written, from `changelog_fragments.apply`, which owns the steps.

    `corrected_fragments` is the named commit's pairs: its text replaces the tag's in the fold, and
    `notes` still prints the tag's text.
    """
    from changelog_fragments import apply as fragments_apply
    return fragments_apply(changelog, released_changelog, released_fragments, current_fragments,
                           tag, date, trim_to, corrected_fragments=corrected_fragments)


def selftest():
    released = '# C\n\nintro\n\n## Unreleased\n\n- one\n  more of one\n- two\n\n## v1 (2026-01-01)\n\n- old\n'
    assert notes(released) == '- one\n  more of one\n- two\n'
    assert notes('## Unreleased\n\nNothing yet.\n\n## v1\n') == EMPTY + '\n'
    # The release body is the section the fold writes: a fragment entry, a blank line, the next
    # fragment, a blank line, then the migration bullets adjacent as they were.
    fragments = [('297-queue-armed.md', '- queued'), ('271-starved-pool.md', '- starved')]
    assert notes(released, fragments) == '- queued\n\n- starved\n\n- one\n  more of one\n- two\n', \
        notes(released, fragments)
    folded = fold(released, released, 'v2', '2026-02-02', fragments, fragments)[0]
    section = folded.split('## v2 (2026-02-02)\n\n', 1)[1].split('\n\n## v1', 1)[0]
    assert notes(released, fragments) == section + '\n', (notes(released, fragments), section)
    got, names = fold(released, released, 'v2', '2026-02-02')
    assert got == ('# C\n\nintro\n\n## Unreleased\n\nNothing yet.\n\n## v2 (2026-02-02)\n\n'
                   '- one\n  more of one\n- two\n\n## v1 (2026-01-01)\n\n- old\n'), got
    assert names == [], names
    later = released.replace('## Unreleased\n\n', '## Unreleased\n\n- three\n')
    got = fold(later, released, 'v2', '2026-02-02')[0]
    assert '## Unreleased\n\n- three\n\n## v2 (2026-02-02)\n\n- one\n  more of one\n- two\n\n## v1' in got, got
    assert fold('## Unreleased\n\nNothing yet.\n\n## v1\n', '## Unreleased\n\nNothing yet.\n\n## v1\n', 'v2', 'd')[0] \
        == '## Unreleased\n\nNothing yet.\n\n## v1\n'
    for label, shape, want in SPLIT_SHAPES:
        got = split(shape)[1]
        assert got == want, (label, got, want)
        assert all('Nothing yet.' not in entry for entry in got), (label, got)
    # A corrected fragment's text replaces the tag's in the fold, and the released names stand.
    corrected = [('271-starved-pool.md', '- corrected starved')]
    got, names = fold(released, released, 'v2', '2026-02-02', fragments, fragments,
                      corrected_fragments=corrected)
    assert names == ['297-queue-armed.md', '271-starved-pool.md'], names
    assert '- corrected starved' in got and '- starved' not in got, got
    print('changelog_fold: selftest ok')


OPTIONS = ('--fragments', '--released-fragments', '--corrected-fragments', '--trim-to')


def parse(argv):
    """(positional, options), or None for an option with no value or a count that is no count."""
    positional, options, index = [], {}, 0
    while index < len(argv):
        if argv[index] in OPTIONS:
            if index + 1 == len(argv):
                return None
            options[argv[index]] = argv[index + 1]
            index += 2
            continue
        positional.append(argv[index])
        index += 1
    value = options.get('--trim-to')
    if value is not None and not (value.isascii() and value.isdigit() and int(value) >= 1):
        return None
    return positional, options


def main(argv):
    if argv == ['--selftest']:
        selftest()
        return 0
    parsed = parse(argv)
    if parsed is None or not parsed[0]:
        print(__doc__, file=sys.stderr)
        return 2
    positional, options = parsed
    from changelog_fragments import FragmentsError
    trim_to = int(options.get('--trim-to', '2'))
    try:
        if positional[0] == 'notes' and len(positional) == 2:
            released_fragments = read_fragments(options.get('--released-fragments'))
            sys.stdout.write(notes(open(positional[1]).read(), released_fragments))
            return 0
        if positional[0] in ('fold', 'apply') and len(positional) == 5:
            current, released, tag, date = positional[1:]
            directory = options.get('--fragments', str(Path(current).parent / 'changelog.d'))
            released_fragments = read_fragments(options.get('--released-fragments'))
            current_fragments = read_fragments(directory)
            corrected_fragments = read_fragments(options.get('--corrected-fragments'))
            if positional[0] == 'fold':
                sys.stdout.write(fold(open(current).read(), open(released).read(), tag, date,
                                      released_fragments, current_fragments, trim_to,
                                      corrected_fragments)[0])
                return 0
            return apply(current, released, tag, date, released_fragments, current_fragments,
                         trim_to, corrected_fragments)
    except FragmentsError as error:
        print(f'changelog_fold: {error}', file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
