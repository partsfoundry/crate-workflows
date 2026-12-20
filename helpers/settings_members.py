#!/usr/bin/env python3
"""Fit the shared settings to a repository of several crates.

    python3 settings_members.py --selftest

script/apply-settings and script/check-settings call `expand(settings, members)` after reading
settings/repository-settings.json, so a repository of several crates is applied and read back by
one rule. With no members (a repository of one crate) the settings are returned as they are.

A repository of several crates calls `check` and `proofs` once for each crate, and a required
status is named for the caller's job, so each crate has its own: the caller's job ids are
`check-<crate>` and `proofs-<crate>`, and the one `check / fmt` becomes `check-<crate> / fmt` for
each. The release workflow tags `<crate>-v<version>` there, so the tags ruleset also covers
`refs/tags/*-v*`; a tag that the ruleset does not name is a tag anybody may make.

The module also reads a root manifest's `[workspace] members` for the refusal.
`workspace_refusal(repo, cargo_toml, members)` returns a sentence naming every member and asking
for `--member` when a Cargo workspace declares several members or a glob entry and the caller
passed none, and None for a single crate, a one-member workspace or a caller that passed a member.
The names are the members' directory names, which the template's callers keep equal to their
package names; a glob entry is named as written and backquoted in the refusal, which then asks for
each package.
"""

import copy
import sys
import tomllib

PER_CRATE = ('check', 'proofs')
CRATE_TAGS = 'refs/tags/*-v*'


def expand(settings, members):
    if not members:
        return settings
    out = copy.deepcopy(settings)
    for rs in out['rulesets']:
        checks = rs['rules'].get('required_status_checks')
        if checks:
            wanted = []
            for entry in checks['required_status_checks']:
                job, _, rest = entry['context'].partition(' / ')
                if job in PER_CRATE:
                    wanted += [{**entry, 'context': f'{job}-{m} / {rest}'} for m in sorted(members)]
                else:
                    wanted.append(entry)
            checks['required_status_checks'] = wanted
        include = rs['conditions'].get('ref_name', {}).get('include', [])
        if rs['target'] == 'tag' and 'refs/tags/v*' in include and CRATE_TAGS not in include:
            include.append(CRATE_TAGS)
    return out


def workspace_members(cargo_toml):
    """The member names a root Cargo.toml declares under `[workspace] members`, in manifest order.
    A manifest with no workspace table, no members key, an empty list or unreadable TOML returns
    []."""
    try:
        doc = tomllib.loads(cargo_toml)
    except (tomllib.TOMLDecodeError, TypeError):
        return []
    workspace = doc.get('workspace')
    if not isinstance(workspace, dict):
        return []
    entries = workspace.get('members')
    if not isinstance(entries, list):
        return []
    names = []
    for entry in entries:
        if not isinstance(entry, str):
            continue
        name = entry[:-1] if entry.endswith('/') else entry
        if any(mark in name for mark in '*?['):
            names.append(name)
        elif name == '.':
            root = (doc.get('package') or {}).get('name')
            if isinstance(root, str):
                names.append(root)
        else:
            names.append(name.rsplit('/', 1)[-1])
    return names


def workspace_refusal(repo, cargo_toml, members):
    """The refusal naming every member of a Cargo workspace when the caller passed no `--member`,
    or None when a member was passed, the manifest is empty or unreadable, it declares no
    members, or it declares one member and that member is not a glob entry. A glob entry is shown
    as written in backquotes, and the refusal asks for each package."""
    if members or not cargo_toml:
        return None
    names = workspace_members(cargo_toml)
    if not names:
        return None
    globs = [name for name in names if any(mark in name for mark in '*?[')]
    if len(names) < 2 and not globs:
        return None
    shown = ', '.join(f'`{name}`' if any(mark in name for mark in '*?[') else name
                      for name in names)
    asks = ('pass each package with --member' if globs else 'pass each with --member')
    return f'{repo} is a workspace of {shown}; {asks}'


def selftest():
    base = {'rulesets': [
        {'target': 'branch', 'conditions': {'ref_name': {'include': ['~DEFAULT_BRANCH']}},
         'rules': {'required_status_checks': {'strict': True, 'required_status_checks': [
             {'context': 'check / fmt'}, {'context': 'proofs / kani'},
             {'context': 'hold / architect hold'}]}}},
        {'target': 'tag', 'conditions': {'ref_name': {'include': ['refs/tags/v*']}}, 'rules': {}}]}
    ok = True
    if expand(base, []) is not base:
        ok = False
        print('FAIL: no members changes nothing')
    got = expand(base, ['b', 'a'])
    contexts = [c['context'] for c in got['rulesets'][0]['rules']['required_status_checks']['required_status_checks']]
    if contexts != ['check-a / fmt', 'check-b / fmt', 'proofs-a / kani', 'proofs-b / kani',
                    'hold / architect hold']:
        ok = False
        print(f'FAIL: contexts {contexts}')
    if got['rulesets'][1]['conditions']['ref_name']['include'] != ['refs/tags/v*', CRATE_TAGS]:
        ok = False
        print('FAIL: tag patterns')
    if base['rulesets'][1]['conditions']['ref_name']['include'] != ['refs/tags/v*']:
        ok = False
        print('FAIL: the input was changed')

    four = ('[package]\nname = "rsext4"\n'
            '[workspace]\nmembers = ["ext4/ext4_server", "ext4/rsext4_volume", '
            '"ext4/ext4_server_program", "ext4-oracle/ext4_oracle"]\n')
    want = ['ext4_server', 'rsext4_volume', 'ext4_server_program', 'ext4_oracle']
    if workspace_members(four) != want:
        ok = False
        print(f'FAIL: the four-member manifest reads {workspace_members(four)}')
    refusal = ('nifeos/ext4 is a workspace of ext4_server, rsext4_volume, ext4_server_program, '
               'ext4_oracle; pass each with --member')
    if workspace_refusal('nifeos/ext4', four, []) != refusal:
        ok = False
        print(f'FAIL: the four-member refusal is {workspace_refusal("nifeos/ext4", four, [])!r}')
    if workspace_refusal('nifeos/ext4', four, ['ext4_server']) is not None:
        ok = False
        print('FAIL: a member passed still refuses')
    for name, text in (
            ('a single package', '[package]\nname = "one"\ndescription = "x"\n'),
            ('an empty members list', '[workspace]\nmembers = []\n'),
            ('malformed TOML', '[workspace\nmembers = [\n'),
            ('no workspace table', '[package]\nname = "one"\n')):
        if workspace_refusal('o/one', text, []) is not None:
            ok = False
            print(f'FAIL: {name} is refused')
    slashed = '[workspace]\nmembers = ["ext4/ext4_server/", "ext4/rsext4_volume/"]\n'
    if workspace_members(slashed) != ['ext4_server', 'rsext4_volume']:
        ok = False
        print(f'FAIL: trailing slashes are not stripped: {workspace_members(slashed)}')
    glob = '[workspace]\nmembers = ["crates/*"]\n'
    glob_refusal = 'o/ws is a workspace of `crates/*`; pass each package with --member'
    if workspace_refusal('o/ws', glob, []) != glob_refusal:
        ok = False
        print(f'FAIL: the glob refusal is {workspace_refusal("o/ws", glob, [])!r}')
    virtual = '[workspace]\nmembers = ["one", "two"]\n'
    if workspace_members(virtual) != ['one', 'two']:
        ok = False
        print(f'FAIL: a virtual root reads {workspace_members(virtual)}')
    root_member = '[package]\nname = "only"\n[workspace]\nmembers = ["."]\n'
    if workspace_members(root_member) != ['only']:
        ok = False
        print(f'FAIL: the root member reads {workspace_members(root_member)}')
    if workspace_refusal('o/only', root_member, []) is not None:
        ok = False
        print('FAIL: a one-member workspace with a root package is refused')
    lone = '[workspace]\nmembers = ["one"]\n'
    if workspace_members(lone) != ['one']:
        ok = False
        print(f'FAIL: the one-member virtual root reads {workspace_members(lone)}')
    if workspace_refusal('o/one', lone, []) is not None:
        ok = False
        print('FAIL: a one-member virtual root is refused')
    print('settings_members selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
