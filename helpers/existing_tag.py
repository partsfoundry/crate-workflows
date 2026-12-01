#!/usr/bin/env python3
"""Decide what `release / tag` does with the release's tag: `create` it, or `resume` a publish.

    python3 helpers/existing_tag.py decide REPOSITORY TAG HEAD_SHA CRATE VERSION DRY_RUN PUBLISH
    python3 helpers/existing_tag.py --selftest

`decide` prints the action and writes `action=<action>` to $GITHUB_OUTPUT. GH_TOKEN reads the tag.

- No tag: `create`.
- The tag exists: `resume` only when all three hold, and a failure naming the first that does not:
  - the tag points at HEAD_SHA, the commit being released (an annotated tag is peeled to its commit);
  - the run is a real publish (DRY_RUN false and PUBLISH true);
  - crates.io does not have VERSION of the package CRATE.

A tag at any other commit is refused, and a tag is never moved or deleted. The tags ruleset lets
only the release app create a release tag, and only this workflow's `tag` job holds the app's
credentials, so a tag at the commit being released was made by an earlier run of this workflow
whose publish did not finish. `resume` skips creating the tag and lets `publish` run, which still
waits for a person's approval in the crates-io environment.

Any lookup that answers neither yes nor no (network, 5xx, 429, a malformed reply) is a failure,
because guessing would either move past a tag that should stop the release or refuse one that
should not.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from publish_mode import AGENT  # noqa: E402 (the path above makes the sibling importable)

CRATES = 'https://crates.io/api/v1/crates/'


def github(path):
    """The decoded reply for an API path, or None on 404; anything else raises."""
    api = os.environ.get('GITHUB_API_URL', 'https://api.github.com')
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': AGENT}
    token = os.environ.get('GH_TOKEN', '')
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(f'{api}/{path}', headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def tag_commit(repository, tag, fetch=github):
    """The commit the tag names, peeling annotated tags, or None when there is no such tag."""
    ref = fetch(f'repos/{repository}/git/ref/tags/{urllib.parse.quote(tag, safe="")}')
    if ref is None:
        return None
    target = ref['object']
    # A chain of annotated tags is legal git; ten links is far past anything a release makes.
    for _ in range(10):
        if target['type'] == 'commit':
            return target['sha']
        if target['type'] != 'tag':
            raise ValueError(f'the tag {tag} names a {target["type"]}, not a commit')
        found = fetch(f'repos/{repository}/git/tags/{target["sha"]}')
        if found is None:
            raise ValueError(f'the tag {tag} names a tag object {target["sha"]} that does not exist')
        target = found['object']
    raise ValueError(f'the tag {tag} does not reach a commit within ten annotated tags')


def version_on_crates_io(name, version):
    """True on 200, False on 404; anything else raises, because it answers nothing."""
    url = CRATES + urllib.parse.quote(name, safe='') + '/' + urllib.parse.quote(version, safe='')
    req = urllib.request.Request(url, headers={'User-Agent': AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def decide(tag, tagged, head, dry_run, publish, published):
    """(action, problem); problem is a sentence when the release must not go on.

    `tagged` is the tag's commit or None; `published` is a callable that answers whether the version
    is on crates.io, asked only when everything else already allows a resume.
    """
    if tagged is None:
        return 'create', None
    if tagged != head:
        return None, (f'the tag {tag} already exists at {tagged}, not at {head}, the commit being '
                      f'released; a tag is never moved or deleted')
    if dry_run or not publish:
        return None, (f'the tag {tag} already exists at this commit; only a real publish (dry-run '
                      f'false, publish true) may finish a release whose tag an earlier run made')
    if published():
        return None, (f'the tag {tag} already exists at this commit and this version is already on '
                      f'crates.io; there is nothing left to publish')
    return 'resume', None


def plan(repository, tag, head, name, version, dry_run, publish,
         fetch=github, lookup=version_on_crates_io):
    try:
        tagged = tag_commit(repository, tag, fetch)
    except Exception as e:  # noqa: BLE001 (any failure to look is one failure to report)
        return None, f'could not tell whether the tag {tag} exists ({e}); not guessing'
    if tagged is not None and not name:
        return None, 'no package name to look up on crates.io'

    def published():
        return lookup(name, version)
    try:
        return decide(tag, tagged, head, dry_run, publish, published)
    except Exception as e:  # noqa: BLE001
        return None, f'could not tell whether {name} {version} is on crates.io ({e}); not guessing'


def flag(text):
    if text not in ('true', 'false'):
        raise SystemExit(f'existing_tag: expected true or false, got {text!r}')
    return text == 'true'


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want}, got {got}')

    head, other = 'a' * 40, 'b' * 40
    asked = []

    def absent():
        asked.append(1)
        return False

    check('no tag: create', decide('v1', None, head, False, True, absent), ('create', None))
    check('no tag: crates.io is not asked', asked, [])
    check('tag at this commit, real publish, version absent: resume',
          decide('v1', head, head, False, True, absent), ('resume', None))
    mode, problem = decide('v1', other, head, False, True, absent)
    check('tag at another commit: refused', mode, None)
    check('and the refusal names both commits', other in problem and head in problem, True)
    check('tag-only run over an existing tag: refused',
          decide('v1', head, head, False, False, absent)[0], None)
    check('dry run over an existing tag: refused',
          decide('v1', head, head, True, True, absent)[0], None)
    mode, problem = decide('v1', head, head, False, True, lambda: True)
    check('version already on crates.io: refused', mode, None)
    check('and says so', 'already on crates.io' in (problem or ''), True)

    refs = {
        'repos/o/r/git/ref/tags/v1': {'object': {'type': 'commit', 'sha': head}},
        'repos/o/r/git/ref/tags/v2': {'object': {'type': 'tag', 'sha': 't1'}},
        'repos/o/r/git/tags/t1': {'object': {'type': 'tag', 'sha': 't2'}},
        'repos/o/r/git/tags/t2': {'object': {'type': 'commit', 'sha': other}},
        'repos/o/r/git/ref/tags/v3': {'object': {'type': 'tree', 'sha': 'x'}},
        'repos/o/r/git/ref/tags/v4': {'object': {'type': 'tag', 'sha': 'gone'}},
        'repos/o/r/git/ref/tags/loop': {'object': {'type': 'tag', 'sha': 'self'}},
        'repos/o/r/git/tags/self': {'object': {'type': 'tag', 'sha': 'self'}},
    }

    def fetch(path):
        return refs.get(path)
    check('a lightweight tag is its commit', tag_commit('o/r', 'v1', fetch), head)
    check('annotated tags are peeled', tag_commit('o/r', 'v2', fetch), other)
    check('no such tag is None', tag_commit('o/r', 'v9', fetch), None)
    for bad in ('v3', 'v4', 'loop'):
        try:
            tag_commit('o/r', bad, fetch)
            check(f'{bad} raises', False, True)
        except ValueError:
            pass

    seen = []

    def lookup(name, version):
        seen.append((name, version))
        return False
    check('plan resumes at the tagged commit',
          plan('o/r', 'v1', head, 'demo', '0.1.0', False, True, fetch, lookup), ('resume', None))
    check('plan asked crates.io for the package and the version', seen, [('demo', '0.1.0')])
    check('plan creates a missing tag',
          plan('o/r', 'v9', head, 'demo', '0.1.0', False, True, fetch, lookup), ('create', None))
    check('an existing tag with no package name is a failure',
          plan('o/r', 'v1', head, '', '0.1.0', False, True, fetch, lookup)[0], None)

    def broken(*_):
        raise OSError('timed out')
    mode, problem = plan('o/r', 'v1', head, 'demo', '0.1.0', False, True, broken, lookup)
    check('a failed tag lookup is a failure', mode, None)
    check('and says it is not guessing', 'not guessing' in (problem or ''), True)
    mode, problem = plan('o/r', 'v1', head, 'demo', '0.1.0', False, True, fetch, broken)
    check('a failed crates.io lookup is a failure', mode, None)
    check('and says it is not guessing (crates.io)', 'not guessing' in (problem or ''), True)
    mode, _ = plan('o/r', 'v3', head, 'demo', '0.1.0', False, True, fetch, lookup)
    check('a tag naming a tree is a failure', mode, None)
    check('flag true', flag('true'), True)
    check('flag false', flag('false'), False)
    print('existing_tag selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 9 or argv[1] != 'decide':
        print(__doc__, file=sys.stderr)
        return 2
    repository, tag, head, name, version = argv[2:7]
    action, problem = plan(repository, tag, head, name, version, flag(argv[7]), flag(argv[8]))
    if problem:
        print(f'existing_tag: {problem}', file=sys.stderr)
        return 1
    print(f'==> tag {tag}: {action}')
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a') as f:
            f.write(f'action={action}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
