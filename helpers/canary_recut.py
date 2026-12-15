#!/usr/bin/env python3
"""Derive the tag a run of `canary adopt` re-cuts: the one the run was given, or the canary's open
`adopt-v<N>` pull request that sits behind the canary's main.

    python3 helpers/canary_recut.py decide
    python3 helpers/canary_recut.py --selftest

`decide` prints what it found and writes `tag=<tag>` to $GITHUB_OUTPUT, empty when there is nothing
to re-cut. A tag already in TAG (a release, or a dispatch naming one) passes through untouched.
GITHUB_REPOSITORY_OWNER and CANARY name the canary; GH_TOKEN reads it, and needs pull requests read.

The state that says a re-cut is needed lives in another repository, and no event of this repository
describes it, so a scheduled run asks the canary for its open pull requests and reads three fields:
the number, the head branch and the merge state.

- A head branch `adopt-v<N>` whose merge state is `BEHIND` is one to re-cut, and its tag is `v<N>`.
- `UNKNOWN` means GitHub has not computed mergeability yet, which it answers after a push. This run
  leaves it alone and the next run asks again; it is never taken as clean.
- Every other state (`CLEAN`, `BLOCKED`, `DIRTY`, `UNSTABLE`) is nothing to re-cut.

The re-cut itself is the workflow's: a dispatch naming the tag already copies the canary's main into
`adopt-<tag>` and force-pushes it, and a force-push of an open pull request cannot be a no-op, since
a pull request that is still open cannot have its pins on the canary's main.

A reply that is neither a list of pull requests nor a refusal is a failure, because treating it as
"nothing to re-cut" would leave a behind pull request behind with a green run.

Provisional name, for calef's naming pass, like the rest of this repository.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

GRAPHQL = 'https://api.github.com/graphql'
AGENT = 'crate-workflows-canary-recut'
ADOPT = re.compile(r'^adopt-v([0-9]+)$')
BEHIND = 'BEHIND'
UNKNOWN = 'UNKNOWN'

# First 100 open pull requests: the canary holds one per unmerged release, so far fewer.
QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 100) {
      nodes { number headRefName mergeStateStatus }
    }
  }
}"""


def graphql(query, variables, token, url=GRAPHQL):
    """The pull request nodes the query answers, or a raise naming why it answered nothing."""
    body = json.dumps({'query': query, 'variables': variables}).encode()
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json', 'User-Agent': AGENT}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        answer = json.load(reply)
    if answer.get('errors'):
        raise ValueError('; '.join(e.get('message', '') for e in answer['errors']))
    return answer['data']['repository']['pullRequests']['nodes']


def select(nodes):
    """The tags to re-cut, one per `adopt-v<N>` pull request that is BEHIND, in pull request order."""
    found = []
    for node in nodes:
        match = ADOPT.match(node.get('headRefName') or '')
        if match and node.get('mergeStateStatus') == BEHIND:
            found.append((node.get('number') or 0, 'v' + match.group(1)))
    return [tag for _, tag in sorted(found)]


def plan(given, nodes):
    """(tag to write, lines to print); the tag is empty when there is nothing to re-cut."""
    if given:
        return given, [f'==> tag {given}: given by this run']
    unknown = sum(1 for node in nodes if node.get('mergeStateStatus') == UNKNOWN)
    tags = select(nodes)
    if not tags:
        lines = ['canary_recut: nothing to re-cut: no open adopt-v<N> pull request is BEHIND']
        if unknown:
            lines.append(f'canary_recut: {unknown} open pull request(s) read UNKNOWN, which GitHub '
                         f'answers until it has computed mergeability; the next run asks again')
        return '', lines
    lines = [f'==> tag {tags[0]}: re-cutting adopt-{tags[0]}, which is behind']
    if len(tags) > 1:
        lines.append(f'canary_recut: {len(tags)} adopt branches are BEHIND ({", ".join(tags)}); '
                     f'this run re-cuts {tags[0]} and the next run re-cuts {", ".join(tags[1:])}')
    if unknown:
        lines.append(f'canary_recut: {unknown} open pull request(s) read UNKNOWN and are left for '
                     f'the next run')
    return tags[0], lines


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want}, got {got}')

    def nodes(text):
        return json.loads(text)

    behind = '[{"number": 7, "headRefName": "adopt-v7", "mergeStateStatus": "BEHIND"}]'
    clean = '[{"number": 7, "headRefName": "adopt-v7", "mergeStateStatus": "CLEAN"}]'
    unknown = '[{"number": 7, "headRefName": "adopt-v7", "mergeStateStatus": "UNKNOWN"}]'
    other = '[{"number": 7, "headRefName": "recut-v7", "mergeStateStatus": "BEHIND"}]'
    two = ('[{"number": 6, "headRefName": "adopt-v6", "mergeStateStatus": "BEHIND"},'
           '{"number": 7, "headRefName": "adopt-v7", "mergeStateStatus": "BEHIND"}]')
    mixed = ('[{"number": 6, "headRefName": "adopt-v6", "mergeStateStatus": "BEHIND"},'
             '{"number": 7, "headRefName": "adopt-v7", "mergeStateStatus": "BEHIND"},'
             '{"number": 8, "headRefName": "adopt-v8", "mergeStateStatus": "CLEAN"}]')

    check('an adopt-v7 pull request that is BEHIND yields v7', select(nodes(behind)), ['v7'])
    check('a clean one yields nothing', select(nodes(clean)), [])
    check('an UNKNOWN one yields nothing', select(nodes(unknown)), [])
    check('a branch that is not adopt-v<N> yields nothing', select(nodes(other)), [])
    check('two BEHIND pull requests yield both', select(nodes(two)), ['v6', 'v7'])
    check('a BEHIND pull request beside a clean one yields only the BEHIND ones',
          select(nodes(mixed)), ['v6', 'v7'])

    check('a given tag passes through without a lookup', plan('v9', []), ('v9', ['==> tag v9: given by this run']))
    check('the run re-cuts the first BEHIND pull request',
          plan('', nodes(behind))[0], 'v7')
    check('and says which branch it is', plan('', nodes(behind))[1][0],
          '==> tag v7: re-cutting adopt-v7, which is behind')
    check('two BEHIND: the tag is the first, in pull request order',
          plan('', nodes(two))[0], 'v6')
    check('two BEHIND: and the next run is named',
          any('next run re-cuts v7' in line for line in plan('', nodes(two))[1]), True)
    tag, lines = plan('', nodes(clean))
    check('nothing to re-cut: an empty tag', tag, '')
    check('nothing to re-cut: and says so', lines[0],
          'canary_recut: nothing to re-cut: no open adopt-v<N> pull request is BEHIND')
    tag, lines = plan('', nodes(unknown))
    check('UNKNOWN: an empty tag', tag, '')
    check('UNKNOWN: and says the next run asks again',
          any('UNKNOWN' in line and 'next run asks again' in line for line in lines), True)

    print('canary_recut selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if argv[1:] != ['decide']:
        print(__doc__, file=sys.stderr)
        return 2
    given = (os.environ.get('TAG') or '').strip()
    owner = os.environ.get('GITHUB_REPOSITORY_OWNER') or ''
    canary = os.environ.get('CANARY') or ''
    nodes = []
    if not given:
        if not owner or not canary:
            print('canary_recut: GITHUB_REPOSITORY_OWNER and CANARY name the canary; not guessing',
                  file=sys.stderr)
            return 1
        try:
            nodes = graphql(QUERY, {'owner': owner, 'name': canary}, os.environ.get('GH_TOKEN') or '')
        except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
            print(f'canary_recut: could not list the open pull requests of {owner}/{canary} ({e}); '
                  f'not guessing', file=sys.stderr)
            return 1
    tag, lines = plan(given, nodes)
    for line in lines:
        print(line)
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a') as f:
            f.write(f'tag={tag}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
