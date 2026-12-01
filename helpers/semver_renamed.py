#!/usr/bin/env python3
"""Follow a renamed package to its baseline release.

    python3 helpers/semver_renamed.py MANIFEST TAG OUTDIR   # prints the baseline crate's directory
    python3 helpers/semver_renamed.py --selftest

A repository of one crate tags every release `v<version>`, so the baseline that
helpers/semver_baseline.py names is the crate's previous release whatever the package was called
then. When the package has been renamed since that tag, `cargo semver-checks --baseline-rev TAG`
looks for the new name in the tag's tree, does not find it, and stops. This script finds that case
and gives the tool a baseline it can read: the tag's files, written under OUTDIR, with the package
name (and a `[lib] name` that matched it) changed to today's. The tool then compares the same items
under one crate name, which is what a rename asks of it: a renamed package that keeps its items has
no break, and one that also drops an item has that break.

Exit 0 prints the directory of the rewritten baseline crate, for `--baseline-root`. Exit 1 prints
nothing: the package at TAG has today's name (or the tag has no manifest at that path), and the
caller passes `--baseline-rev TAG` as before. Exit 2 means the tag could not be read or rewritten,
which the caller routes to a person.

A repository of several crates tags `<crate>-v<version>`, so a member renamed there finds no tag
under its new name and has no baseline; that case does not reach this script.
"""

import os
import re
import subprocess
import sys
import tempfile
import tomllib

HEADER = re.compile(r'^\s*\[([^\[\]]+)\]\s*(?:#.*)?$')
NAME = re.compile(r'^(\s*name\s*=\s*)(["\'])([^"\']*)\2(.*)$')


def git(repo, *args, binary=False):
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=not binary,
                          check=False)


def library(name):
    """The crate name cargo derives from a package name."""
    return name.replace('-', '_')


def rename(text, old, new):
    """The manifest text with the package named `new`, and a `[lib] name` of `old` following it."""
    out = []
    table = None
    for line in text.splitlines(keepends=True):
        head = HEADER.match(line)
        if head:
            table = head.group(1).strip()
        else:
            m = NAME.match(line.rstrip('\n'))
            if m and ((table == 'package' and m.group(3) == old)
                      or (table == 'lib' and m.group(3) == library(old))):
                value = new if table == 'package' else library(new)
                ending = '\n' if line.endswith('\n') else ''
                line = f'{m.group(1)}{m.group(2)}{value}{m.group(2)}{m.group(4)}{ending}'
        out.append(line)
    return ''.join(out)


def package_name(text):
    return tomllib.loads(text).get('package', {}).get('name')


def follow(manifest, tag, outdir):
    """(code, directory): 0 with the rewritten baseline crate, 1 with no rename, 2 on failure."""
    manifest = os.path.abspath(manifest)
    crate = os.path.dirname(manifest)
    with open(manifest, 'rb') as f:
        new = tomllib.load(f).get('package', {}).get('name')
    if not new:
        return 2, 'the manifest names no package'
    top = git(crate, 'rev-parse', '--show-toplevel')
    if top.returncode:
        return 2, top.stderr.strip()
    top = top.stdout.strip()
    rel = os.path.relpath(manifest, top)
    shown = git(top, 'show', f'{tag}:{rel}')
    if shown.returncode:
        return 1, ''
    old = package_name(shown.stdout)
    if not old or old == new:
        return 1, ''
    archive = git(top, 'archive', tag, binary=True)
    if archive.returncode:
        return 2, archive.stderr.decode(errors='replace').strip()
    os.makedirs(outdir, exist_ok=True)
    tar = subprocess.run(['tar', '-x', '-C', outdir], input=archive.stdout, capture_output=True,
                         check=False)
    if tar.returncode:
        return 2, tar.stderr.decode(errors='replace').strip()
    target = os.path.join(outdir, rel)
    rewritten = rename(shown.stdout, old, new)
    if package_name(rewritten) != new:
        return 2, f'could not rename {old} to {new} in the manifest at {tag}'
    with open(target, 'w') as f:
        f.write(rewritten)
    print(f'semver_renamed: {old} at {tag} is {new} now; the baseline follows the rename',
          file=sys.stderr)
    return 0, os.path.dirname(target)


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want!r}, got {got!r}')

    before = ('[package]\nname = "old-name"  # kept\nversion = "0.1.0"\n\n'
              '[lib]\nname = "old_name"\n\n[dependencies]\nname = { path = "x" }\n'
              '[features]\nname = []\n')
    after = rename(before, 'old-name', 'new_name')
    check('the package is renamed', package_name(after), 'new_name')
    check('a trailing comment stays', '"new_name"  # kept' in after, True)
    check('the matching lib name follows', tomllib.loads(after)['lib']['name'], 'new_name')
    check('other tables keep their name keys', tomllib.loads(after)['features'], {'name': []})
    check('a lib name of its own stays',
          tomllib.loads(rename('[package]\nname = "a"\n[lib]\nname = "own"\n', 'a', 'b'))['lib'],
          {'name': 'own'})
    with tempfile.TemporaryDirectory() as d:
        repo = os.path.join(d, 'repo')
        os.makedirs(os.path.join(repo, 'src'))

        def run(*a):
            subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t',
                            '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *a],
                           check=True, capture_output=True)

        def write(name):
            with open(os.path.join(repo, 'Cargo.toml'), 'w') as f:
                f.write(f'[package]\nname = "{name}"\nversion = "0.1.0"\n')
        run('init', '-q')
        write('fixture')
        with open(os.path.join(repo, 'src', 'lib.rs'), 'w') as f:
            f.write('pub fn kept() {}\n')
        run('add', '-A')
        run('commit', '-q', '-m', 'release')
        run('tag', 'v0.1.0')
        manifest = os.path.join(repo, 'Cargo.toml')
        check('an unrenamed package has nothing to follow',
              follow(manifest, 'v0.1.0', os.path.join(d, 'a')), (1, ''))
        write('renamed_fixture')
        run('commit', '-q', '-am', 'rename')
        code, where = follow(manifest, 'v0.1.0', os.path.join(d, 'b'))
        check('a renamed package is followed', (code, where), (0, os.path.join(d, 'b')))
        if code == 0:
            with open(os.path.join(where, 'Cargo.toml'), 'rb') as f:
                check('the baseline carries the new name', tomllib.load(f)['package']['name'],
                      'renamed_fixture')
            check('the baseline carries the tag\'s source',
                  os.path.isfile(os.path.join(where, 'src', 'lib.rs')), True)
        check('a tag without the manifest leaves the tool to say so',
              follow(manifest, 'v9.9.9', os.path.join(d, 'c'))[0], 1)
    print('semver_renamed selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    code, out = follow(argv[1], argv[2], argv[3])
    if code == 2:
        print(f'semver_renamed: {out}', file=sys.stderr)
    elif code == 0:
        print(out)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv))
