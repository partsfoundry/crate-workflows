"""The topics a crate repository carries: the shared ones plus the crate's own.

    python3 settings_topics.py --selftest

settings/repository-settings.json holds the topics every crate repository shares under
`metadata.topics`, and each crate's own under `extra_topics`, keyed by the repository's name (the
name without the owner, so an entry survives a transfer, as in `descriptions`). script/apply-settings
sets the shared and the own topics together, because setting topics replaces the whole list;
script/check-settings reads the live list back and reports any difference. The order of topics does
not matter. The key name `extra_topics` is provisional until calef's naming pass.
"""

import json
import re
import sys
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / 'settings' / 'repository-settings.json'
# GitHub's rule for one topic: lower case letters, digits and hyphens, at most 50 characters,
# starting with a letter or digit.
TOPIC = re.compile(r'^[a-z0-9][a-z0-9-]{0,49}$')
GITHUB_LIMIT = 20


def own(settings, repo):
    """The crate's own topics for `repo` (owner/name or name)."""
    return list((settings.get('extra_topics') or {}).get(repo.split('/')[-1], []))


def wanted(settings, repo, extra=()):
    """The topics `repo` carries: shared, then its own entry, then `extra` (apply-settings --topic),
    without repeats, in that order."""
    out = []
    for topic in [*settings['metadata']['topics'], *own(settings, repo), *extra]:
        if topic not in out:
            out.append(topic)
    return out


def differences(settings, repo, live):
    """Findings for a live topic list (None when the read carried none) against the file."""
    if live is None:
        return ['metadata.topics: the repository read carries no topics']
    want, got = set(wanted(settings, repo)), set(live)
    if want == got:
        return []
    return [f'metadata.topics: missing {sorted(want - got)}, extra {sorted(got - want)}; '
            'a crate\'s own topics belong in `extra_topics`']


def file_findings(settings):
    """Every refused entry in the settings file: a malformed topic, a repeat of a shared topic, or
    a list over GitHub's limit of 20."""
    out = []
    shared = settings['metadata']['topics']
    for name, topics in (settings.get('extra_topics') or {}).items():
        if name.startswith('_'):
            continue
        if not isinstance(topics, list):
            out.append(f'extra_topics.{name} is not a list')
            continue
        if name != name.split('/')[-1]:
            out.append(f'extra_topics.{name} names an owner; the key is the repository name alone')
        for t in topics:
            if not isinstance(t, str) or not TOPIC.fullmatch(t):
                out.append(f'extra_topics.{name} holds {t!r}, which GitHub refuses as a topic')
            elif t in shared:
                out.append(f'extra_topics.{name} repeats the shared topic {t!r}')
        strings = [t for t in topics if isinstance(t, str)]
        if len(set(strings)) != len(strings):
            out.append(f'extra_topics.{name} lists a topic twice')
        if len(set(shared) | set(strings)) > GITHUB_LIMIT:
            out.append(f'extra_topics.{name} makes more than {GITHUB_LIMIT} topics')
    return out


def selftest():
    s = {'metadata': {'topics': ['rust', 'kani']}, 'extra_topics': {'own': ['usb', 'kani']}}
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    expect('shared only', wanted(s, 'o/plain'), ['rust', 'kani'])
    expect('shared then own, no repeat', wanted(s, 'o/own'), ['rust', 'kani', 'usb'])
    expect('the command line adds', wanted(s, 'o/own', ['x', 'usb']), ['rust', 'kani', 'usb', 'x'])
    expect('the owner is ignored', own(s, 'other/own'), ['usb', 'kani'])
    expect('order does not matter', differences(s, 'o/own', ['usb', 'kani', 'rust']), [])
    expect('a lost own topic', len(differences(s, 'o/own', ['rust', 'kani'])), 1)
    expect('an unlisted live topic', len(differences(s, 'o/plain', ['rust', 'kani', 'usb'])), 1)
    expect('an unreadable list', len(differences(s, 'o/plain', None)), 1)
    expect('a good file', file_findings(s | {'extra_topics': {'_readme': 'x', 'own': ['usb']}}), [])
    expect('a bad topic', len(file_findings(s | {'extra_topics': {'own': ['Bad Topic']}})), 1)
    expect('a repeat of a shared topic', len(file_findings(s | {'extra_topics': {'own': ['rust']}})), 1)
    expect('a key with an owner', len(file_findings(s | {'extra_topics': {'o/own': ['usb']}})), 1)
    expect('a repeat in one list', len(file_findings(s | {'extra_topics': {'own': ['usb', 'usb']}})), 1)
    expect('a trailing newline', len(file_findings(s | {'extra_topics': {'own': ['usb\n']}})), 1)
    expect('a non-string topic', len(file_findings(s | {'extra_topics': {'own': [['x']]}})), 1)
    expect('over the limit',
           len(file_findings(s | {'extra_topics': {'own': [f't{i}' for i in range(19)]}})), 1)
    expect('the real settings file', file_findings(json.loads(SETTINGS.read_text())), [])
    print('settings_topics selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
