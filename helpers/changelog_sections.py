#!/usr/bin/env python3
"""The live CHANGELOG keeps `## Unreleased` and the newest two released sections (name provisional).

    python3 helpers/changelog_sections.py [--released 2] FILE...
    python3 helpers/changelog_sections.py --selftest

Every release is a tag on one commit, so the notes of an older release stay readable at its tag and
the live file holds only what a reader needs: the entries for the next release and the section of
the two releases behind it. A file with more released sections than the limit fails, naming each one
to delete and saying that its text remains at the tag. A released section is a `## v<N>` heading;
`## Unreleased` and a heading that names no release (`## BUGS`) are not counted.

The limit lives here rather than in `prose_caps.py` because `check.yml` runs that helper over every
crate's README and CHANGELOG, and a crate's changelog history is its own.
"""

import re
import sys
from pathlib import Path

RELEASED = re.compile(r'^## (v\d+)\b')
DEFAULTS = {'released': 2}


def released_sections(text):
    """[(tag, heading)] for each `## v<N>` heading, in file order."""
    return [(m.group(1), line) for line in text.splitlines() if (m := RELEASED.match(line))]


def check(path, limits):
    rows = released_sections(Path(path).read_text())
    # "Newest" is the highest `v<N>`, not the first heading, so a file written in either order is
    # judged the same and the message names the genuinely older sections.
    newest = {tag for tag, _ in sorted(rows, key=lambda row: int(row[0][1:]), reverse=True)
              [:limits['released']]}
    found = []
    if len(rows) > limits['released']:
        extra = '; '.join(f'delete `{heading}`, whose text remains at tag `{tag}`'
                          for tag, heading in rows if tag not in newest)
        found.append(f'{len(rows)} released sections over the {limits["released"]} cap, which keeps '
                     f'`## Unreleased` and the newest {limits["released"]}: {extra}')
    return len(rows), found


def selftest():
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    head = '# Changelog\n\nIntro.\n\n## Unreleased\n\n- Next.\n\n'
    newest = ('## v25 (2026-12-14)\n\n- Two.\n\n## v24 (2026-12-14)\n\n- Three.\n\n'
              '## BUGS\n\n- Nothing.\n')
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / 'CHANGELOG.md'
        # A good file: Unreleased, two releases and a heading that is no release.
        p.write_text(head + newest)
        count, found = check(p, DEFAULTS)
        expect('good fixture passes', found, [])
        expect('good fixture counts two releases', count, 2)
        # A bad file: one release too many, which the message names with its tag.
        p.write_text(head + '## v23 (2026-12-13)\n\n- One.\n\n' + newest)
        count, found = check(p, DEFAULTS)
        expect('bad fixture fails', len(found), 1)
        expect('bad fixture counts three releases', count, 3)
        expect('message names the section to delete', '`## v23 (2026-12-13)`' in found[0], True)
        expect('message names the tag', 'tag `v23`' in found[0], True)
        expect('message leaves v25 alone', '`## v25' in found[0], False)
        # Two over the cap: both are named, not just the oldest.
        p.write_text(head + '## v23 (2026-12-13)\n\n- One.\n\n## v22 (2026-12-13)\n\n- Zero.\n\n'
                     + newest)
        _, found = check(p, DEFAULTS)
        expect('both extra sections named', ('tag `v23`' in found[0], 'tag `v22`' in found[0]),
               (True, True))
        # The order the live file keeps: the older section sits below the newest two, and is named
        # while v25 and v24 are left alone.
        p.write_text(head + newest.replace('## BUGS', '## v23 (2026-12-13)\n\n- One.\n\n## BUGS'))
        _, found = check(p, DEFAULTS)
        expect('older section below the newest two',
               ('tag `v23`' in found[0], '`## v25' in found[0], '`## v24' in found[0]),
               (True, False, False))
    expect('a heading that is no release is not counted',
           len(released_sections('## Unreleased\n\n## BUGS\n\n## v1 (2026-01-01)\n')), 1)
    expect('a heading with no version is not a release',
           len(released_sections('## Notes\n\n## v\n')), 0)
    print('changelog_sections selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    limits = dict(DEFAULTS)
    files = []
    i = 0
    while i < len(args):
        if args[i] == '--selftest':
            return selftest()
        if args[i] == '--released':
            limits['released'] = int(args[i + 1]); i += 2
        else:
            files.append(args[i]); i += 1
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    bad = False
    for f in files:
        count, found = check(f, limits)
        print(f'==> {f}: {count} released sections')
        for x in found:
            print(f'changelog_sections: {f}: {x}', file=sys.stderr)
            bad = True
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
