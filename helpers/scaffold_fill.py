#!/usr/bin/env python3
"""Fill the placeholders of a copied scaffold, and refuse to leave one behind.

    python3 scaffold_fill.py --name <repository name> --pins <40-hex commit SHA> --tag <release tag> DIR
    python3 scaffold_fill.py --selftest

DIR is a tree copied from `scaffold/` or `scaffold-workspace/` into a crate repository. Every workflow
file (`*.yml`, `*.yaml`) under it (`.git` excluded; prose that names a placeholder is left alone) has `@PINS@` replaced by `@<SHA> # <tag>` (the call's `uses: ...yml@PINS@` becomes
`...yml@<SHA> # v22`) and `@MUTATION_CRON@`
by the line `mutation_plan.py schedule <name>` prints: the repository's own weekday (chosen by its name, so
repositories do not all start together), tried at 08, 10 and 12 UTC, so repositories do not all start at once. Then the
whole tree is read again, and a file that still holds a token of the form `@NAME@` fails the run,
naming each file and line. A placeholder this script does not know is therefore loud, never a
workflow file GitHub rejects after the push. The tag is the release the SHA is (`v22`), so
Dependabot can bump both together; the SHA is checked against the tag when this checkout has it. The
comment closes the line, so a line where `@PINS@` is not the last thing is refused, and nothing is
written. Exit 0 filled, 1 a placeholder left, 2 bad usage.
"""

import contextlib
import io
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mutation_plan  # noqa: E402

TOKEN = re.compile(r'@[A-Z][A-Z0-9_]*@')
SHA = re.compile(r'[0-9a-f]{40}')
TAG = re.compile(r'v[0-9]+')


def text_files(root):
    for path in sorted(Path(root).rglob('*')):
        if ('.git' in path.relative_to(root).parts or not path.is_file()
                or path.suffix not in ('.yml', '.yaml')):
            continue
        try:
            yield path, path.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue


def tag_commit(tag, repository):
    """The commit SHA of tag in the repository folder, or None when git cannot say."""
    try:
        done = subprocess.run(
            ['git', '-C', str(repository), 'rev-parse', '--verify', '--quiet', tag + '^{commit}'],
            capture_output=True, text=True)
    except OSError:
        return None
    sha = done.stdout.strip()
    if done.returncode != 0 or not sha:
        return None
    return sha


def fill(root, name, pins, tag):
    """Replace the known placeholders under root; return the lines still holding one."""
    trailing = []
    for path, text in text_files(root):
        for number, line in enumerate(text.splitlines(), 1):
            if re.search(r'@PINS@\s*\S', line):
                trailing.append('%s:%d: %s' % (path, number, line.strip()))
    if trailing:
        return trailing
    values = {'@PINS@': '@' + pins + ' # ' + tag, '@MUTATION_CRON@': mutation_plan.cron_line(name)}
    for path, text in text_files(root):
        new = text
        for token, value in values.items():
            new = new.replace(token, value)
        if new != text:
            path.write_text(new, encoding='utf-8')
    left = []
    for path, text in text_files(root):
        for number, line in enumerate(text.splitlines(), 1):
            if TOKEN.search(line):
                left.append('%s:%d: %s' % (path, number, line.strip()))
    return left


def main(argv, repository=None):
    """Run the command line; repository is where tags are read (this script's own checkout if None)."""
    if '--selftest' in argv:
        return selftest()
    args = list(argv)
    opts = {}
    while args and args[0] in ('--name', '--pins', '--tag') and len(args) > 1:
        opts[args[0]] = args[1]
        args = args[2:]
    if len(args) != 1 or set(opts) != {'--name', '--pins', '--tag'} or not Path(args[0]).is_dir():
        print('usage: scaffold_fill.py --name NAME --pins SHA --tag vN DIR', file=sys.stderr)
        return 2
    if not SHA.fullmatch(opts['--pins']):
        print('scaffold_fill: --pins is not a full 40-hex commit SHA', file=sys.stderr)
        return 2
    if not TAG.fullmatch(opts['--tag']):
        print('scaffold_fill: --tag is not a release tag of the form v<N>', file=sys.stderr)
        return 2
    if repository is None:
        repository = os.path.dirname(os.path.abspath(__file__))
    commit = tag_commit(opts['--tag'], repository)
    if commit is None:
        print('scaffold_fill: %s is not in this checkout, so --pins is not checked against it'
              % opts['--tag'], file=sys.stderr)
    elif commit != opts['--pins']:
        print('scaffold_fill: --pins is not the commit of %s (%s)' % (opts['--tag'], commit),
              file=sys.stderr)
        return 2
    left = fill(args[0], opts['--name'], opts['--pins'], opts['--tag'])
    if left:
        print('scaffold_fill: a placeholder is still unfilled:', file=sys.stderr)
        print('\n'.join(left), file=sys.stderr)
        return 1
    print('scaffold_fill: filled; schedule %s' % mutation_plan.cron_line(opts['--name']))
    return 0


def selftest():
    import tempfile
    pins = 'a' * 40
    failures = []

    def expect(label, got, want):
        if got != want:
            failures.append('%s: got %r, want %r' % (label, got, want))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'mutation.yml').write_text("- cron: '@MUTATION_CRON@'\nuses: x@PINS@\n")
        (root / 'sub').mkdir()
        (root / 'sub' / 'ci.yml').write_text('uses: y@PINS@\n')
        expect('known placeholders leave nothing', fill(root, 'byte_glob', pins, 'v22'), [])
        body = (root / 'mutation.yml').read_text()
        expect('cron line is the planner line',
               body, "- cron: '%s'\nuses: x@%s # v22\n" % (mutation_plan.cron_line('byte_glob'), pins))
        expect('line is the weekday form at 08, 10 and 12',
               bool(re.fullmatch(r"\d+ 8,10,12 \* \* \d", mutation_plan.cron_line('byte_glob'))), True)
        (root / 'x.yml').write_text('a: @NEW_THING@\n')
        left = fill(root, 'byte_glob', pins, 'v22')
        expect('an unknown placeholder is reported', len(left), 1)
        expect('and it names the file', 'x.yml:1' in left[0], True)
        (root / 'x.yml').unlink()
        (root / 'z.yml').write_text('uses: z@PINS@ trailing\n')
        left = fill(root, 'byte_glob', pins, 'v22')
        expect('a pin that does not end its line is reported', len(left), 1)
        expect('and it names the file and line', 'z.yml:1' in left[0], True)
        expect('and the file is unchanged', (root / 'z.yml').read_text(),
               'uses: z@PINS@ trailing\n')
    with (tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as scaffold,
          tempfile.TemporaryDirectory() as scaffold2):
        repo = Path(tmp) / 'repo'
        repo.mkdir()
        for command in (['git', 'init', '-q'],
                        ['git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@invalid',
                         '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false',
                         'commit', '-q', '--allow-empty', '-m', 'x'],
                        ['git', '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false',
                         'tag', 'v5']):
            subprocess.run(command, cwd=repo, check=True, capture_output=True)
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, check=True,
                              capture_output=True, text=True).stdout.strip()
        expect('a tag in the repository gives its commit', tag_commit('v5', repo), head)
        expect('a tag the repository lacks gives None', tag_commit('v6', repo), None)
        expect('a folder that is not a repository gives None', tag_commit('v5', tmp), None)
        copy = Path(scaffold) / 'ci.yml'
        copy.write_text('uses: x@PINS@\n')
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            refused = main(['--name', 'byte_glob', '--pins', 'c' * 40, '--tag', 'v5', scaffold],
                           repository=repo)
        expect('a pin that is not the tag commit is refused', refused, 2)
        expect('and the refusal says so', '--pins is not the commit of v5' in errors.getvalue(), True)
        expect('and the scaffold copy is unchanged', copy.read_text(), 'uses: x@PINS@\n')
        second = Path(scaffold2) / 'ci.yml'
        second.write_text('uses: x@PINS@\n')
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            accepted = main(['--name', 'byte_glob', '--pins', head, '--tag', 'v5', scaffold2],
                            repository=repo)
        expect('the pin that is the tag commit is accepted', accepted, 0)
        expect('and it writes the pin and its tag', second.read_text(),
               'uses: x@%s # v5\n' % head)
        expect('and says nothing on standard error', errors.getvalue(), '')
    for line in failures:
        print('FAIL ' + line, file=sys.stderr)
    if failures:
        return 1
    print('scaffold_fill selftest ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
