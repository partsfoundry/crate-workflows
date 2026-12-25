#!/usr/bin/env python3
"""Derive the tag a run of `canary adopt` re-cuts: the one the run was given, or the canary's open
`adopt-v<N>` pull request that sits behind the canary's main.

    python3 helpers/canary_recut.py decide
    python3 helpers/canary_recut.py --selftest

`decide` prints what it found and writes `tag=<tag>` to $GITHUB_OUTPUT, empty when there is nothing
to re-cut. A tag already in TAG (a release, or a dispatch naming one) passes through untouched.
GITHUB_REPOSITORY_OWNER and CANARY name the canary; GH_TOKEN reads it, and needs contents and pull
requests read.

The state that says a re-cut is needed lives in another repository, and no event of this repository
describes it, so a scheduled run asks the canary for its open pull requests, and for each
`adopt-v<N>` one asks `compare/main...<head>` how many commits of main the head lacks, which answers
the same to every reader.

- A head branch `adopt-v<N>` whose `behind_by` is above 0 is one to re-cut, and its tag is `v<N>`.
- A re-cut reads only the canary's own branches: a pull request from another repository is neither
  compared nor selected.

The re-cut itself is the workflow's: a dispatch naming the tag already copies the canary's main into
`adopt-<tag>` and force-pushes it, and a force-push of an open pull request cannot be a no-op, since
a pull request that is still open cannot have its pins on the canary's main.

A reply that is neither a list of pull requests nor a refusal, or a comparison that cannot be read,
is a failure, because treating it as "nothing to re-cut" would leave a behind pull request behind
with a green run.

Provisional name, for calef's naming pass, like the rest of this repository.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request

GRAPHQL = 'https://api.github.com/graphql'
REST = 'https://api.github.com'
AGENT = 'crate-workflows-canary-recut'
ADOPT = re.compile(r'^adopt-v([0-9]+)$')

# First 100 open pull requests: the canary holds one per unmerged release, so far fewer.
QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 100) {
      nodes { number headRefName headRefOid isCrossRepository }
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


def behind_by(owner, name, head, token):
    """How many commits of main the head lacks: `compare/main...<head>`'s `behind_by`."""
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json', 'User-Agent': AGENT}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = urllib.request.Request(f'{REST}/repos/{owner}/{name}/compare/main...{head}',
                                     headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        answer = json.load(reply)
    return int(answer['behind_by'])


def adoption(node):
    """The `ADOPT` match of a node on one of the canary's own branches, or None."""
    if node.get('isCrossRepository') is not False:
        return None
    return ADOPT.match(node.get('headRefName') or '')


def select(nodes):
    """The tags to re-cut, one per `adopt-v<N>` pull request that is behind, in pull request order."""
    found = []
    for node in nodes:
        match = adoption(node)
        if match and node.get('behind_by', 0) > 0:
            found.append((node.get('number') or 0, 'v' + match.group(1)))
    return [tag for _, tag in sorted(found)]


def plan(given, nodes):
    """(tag to write, lines to print); the tag is empty when there is nothing to re-cut."""
    if given:
        return given, [f'==> tag {given}: given by this run']
    tags = select(nodes)
    if not tags:
        return '', ['canary_recut: nothing to re-cut: no open adopt-v<N> pull request is behind']
    lines = [f'==> tag {tags[0]}: re-cutting adopt-{tags[0]}, which is behind']
    if len(tags) > 1:
        lines.append(f'canary_recut: {len(tags)} adopt branches are behind ({", ".join(tags)}); '
                     f'this run re-cuts {tags[0]} and the next run re-cuts {", ".join(tags[1:])}')
    return tags[0], lines


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want}, got {got}')

    def node(number, branch, behind, cross=False):
        return {'number': number, 'headRefName': branch, 'headRefOid': f'head{number}',
                'isCrossRepository': cross, 'behind_by': behind}

    behind = [node(7, 'adopt-v7', 3)]
    clean = [node(7, 'adopt-v7', 0)]
    other = [node(7, 'recut-v7', 3)]
    two = [node(6, 'adopt-v6', 3), node(7, 'adopt-v7', 3)]
    mixed = two + [node(8, 'adopt-v8', 0)]

    check('an adopt-v7 pull request that is behind yields v7', select(behind), ['v7'])
    check('one behind by a single commit yields it', select([node(7, 'adopt-v7', 1)]), ['v7'])
    check('a clean one yields nothing', select(clean), [])
    check('a behind one from another repository yields nothing',
          select([node(7, 'adopt-v7', 3, cross=True)]), [])
    check('a branch that is not adopt-v<N> yields nothing', select(other), [])
    check('two behind pull requests yield both', select(two), ['v6', 'v7'])
    check('a behind pull request beside a clean one yields only the behind ones',
          select(mixed), ['v6', 'v7'])

    check('a given tag passes through without a lookup', plan('v9', []), ('v9', ['==> tag v9: given by this run']))
    check('the run re-cuts the first behind pull request', plan('', behind)[0], 'v7')
    check('and says which branch it is', plan('', behind)[1][0],
          '==> tag v7: re-cutting adopt-v7, which is behind')
    check('two behind: the tag is the first, in pull request order', plan('', two)[0], 'v6')
    check('two behind: and the next run is named',
          any('next run re-cuts v7' in line for line in plan('', two)[1]), True)
    tag, lines = plan('', clean)
    check('nothing to re-cut: an empty tag', tag, '')
    check('nothing to re-cut: and says so', lines[0],
          'canary_recut: nothing to re-cut: no open adopt-v<N> pull request is behind')

    def decide(listed, compare):
        """`decide` with stubs: (exit code, what it wrote to $GITHUB_OUTPUT)."""
        saved = dict(os.environ)
        try:
            with tempfile.TemporaryDirectory() as scratch:
                out = os.path.join(scratch, 'output')
                open(out, 'w').close()
                os.environ.update(TAG='', GITHUB_REPOSITORY_OWNER='o', CANARY='c',
                                  GITHUB_OUTPUT=out)
                said = io.StringIO()
                with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                    code = main(['', 'decide'], graphql=lambda *_: listed, behind_by=compare)
                with open(out) as f:
                    return code, f.read()
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def unread(number, branch, cross=False):
        fresh = node(number, branch, 0, cross)
        del fresh['behind_by']
        return fresh

    compared = []

    def three(owner, name, head, token):
        compared.append(head)
        return 3

    check('decide writes tag=v7 for a behind adopt-v7',
          decide([unread(7, 'adopt-v7')], three), (0, 'tag=v7\n'))
    compared.clear()
    decide([unread(5, 'recut-v5'), unread(6, 'adopt-v6', cross=True), unread(7, 'adopt-v7')], three)
    check('decide compares only the adopt-v<N> branches of the canary itself', compared, ['head7'])

    def refuses(owner, name, head, token):
        raise ValueError('refused')

    check('a comparison that raises exits 1 and writes no tag',
          decide([unread(7, 'adopt-v7')], refuses), (1, ''))

    print('canary_recut selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv, graphql=graphql, behind_by=behind_by):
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
            token = os.environ.get('GH_TOKEN') or ''
            nodes = graphql(QUERY, {'owner': owner, 'name': canary}, token)
            for node in nodes:
                if adoption(node):
                    node['behind_by'] = behind_by(owner, canary, node['headRefOid'], token)
        except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
            print(f'canary_recut: could not list or compare the open pull requests of '
                  f'{owner}/{canary} ({e}); not guessing', file=sys.stderr)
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
