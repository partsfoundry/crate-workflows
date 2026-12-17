#!/usr/bin/env python3
"""The newest `v<N>` tag, for the weekly release's previous tag and next number.

    python3 helpers/newest_tag.py REF...
    python3 helpers/newest_tag.py < refs
    python3 helpers/newest_tag.py --selftest

Refs are read from the arguments or, when there are none, from standard input, one per line. A
ref is either a full ref (`refs/tags/v25`) or a tag name (`v25`). Only names that are exactly `v`
followed by digits qualify, and the highest number wins, so `v10` is above `v9`. Anything else is
ignored: a release tag, not a branch or a candidate name. Exit 1 with a message on standard error
when no `v<N>` tag exists.

This is the previous tag for the next weekly release. It comes from the tags, not from GitHub's
latest release, because a tag made without a GitHub release still advances the next number.
"""

import re
import sys

TAG = re.compile(r'^v([0-9]+)$')


def newest(names):
    """The highest `v<N>` tag among refs, a tag name or None."""
    best = None
    for raw in names:
        name = raw.strip()
        if name.startswith('refs/tags/'):
            name = name[len('refs/tags/'):]
        match = TAG.match(name)
        if not match:
            continue
        number = int(match.group(1))
        if best is None or number > best[0]:
            best = (number, name)
    return best[1] if best else None


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want!r}, got {got!r}')

    check('no tags', newest([]), None)
    check('numeric, not lexical, order', newest(['v9', 'v10', 'v2']), 'v10')
    check('a full ref is read as its tag', newest(['refs/tags/v25']), 'v25')
    check('full refs sort together',
          newest(['refs/tags/v9', 'refs/tags/v10', 'refs/tags/v2']), 'v10')
    check('non-v<N> names are ignored',
          newest(['nightly', 'v', 'vx', 'v1-rc', 'v1.0', 'crate-v99', 'refs/tags/v31']), 'v31')
    check('only non-v<N> names', newest(['nightly', 'v', 'crate-v99']), None)
    check('whitespace is ignored', newest(['  v31  ', 'refs/tags/v32 ']), 'v32')
    print('newest_tag selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    raw = argv[1:]
    if raw:
        names = '\n'.join(raw).splitlines()
    else:
        names = sys.stdin.read().splitlines()
    tag = newest(names)
    if tag is None:
        print('newest_tag: no v<N> tag found', file=sys.stderr)
        return 1
    print(tag)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
