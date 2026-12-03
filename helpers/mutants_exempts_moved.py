#!/usr/bin/env python3
"""A mutation exemption follows its line through a pull request's diff.

    python3 mutants_exempts_moved.py <manifest-path> <base-rev> [<exempts-file>]
    python3 mutants_exempts_moved.py --selftest

Run from the repository root. An entry of `.github/mutants-exempts` is keyed by `file:line`, the file
named from the workspace root, so a line added above moves the code and leaves the entry behind, where
it may sit on another mutant and exempt that one instead. An entry present at both revisions is refused
when git's diff carries its line to another number, unless the line now at that number came from a line
the base exempted too.
An entry the base does not have, or whose own line the diff rewrote, is not judged here:
`mutants_gate.py --listed` and the full run judge those.

Exit 0 when every entry followed its line, 1 otherwise.
"""

import os
import re
import subprocess
import sys

import crate_info
from mutants_gate import parse_exempts

HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def git(*args):
    return subprocess.run(['git', *args], check=True, capture_output=True,
                          encoding='utf-8', errors='replace').stdout


def line_map(diff):
    """Two functions from a `git diff -U0`: base line to head line and back; None for a line the diff touches."""
    hunks = []
    for line in diff.splitlines():
        m = HUNK.match(line)
        if m:
            b, bn, h, hn = (1 if g is None else int(g) for g in m.groups())
            # A count of zero names the line before the gap.
            hunks.append((b + (bn == 0), bn, h + (hn == 0), hn))

    def walk(line, at, count, other, other_count):
        shift = 0
        for hunk in hunks:
            if line < hunk[at]:
                break
            if line < hunk[at] + hunk[count]:
                return None
            shift = hunk[other] + hunk[other_count] - hunk[at] - hunk[count]
        return line + shift

    return (lambda n: walk(n, 0, 1, 2, 3)), (lambda n: walk(n, 2, 3, 0, 1))


def moved(base_keys, head_keys, diff_of):
    """[(key, head line its code is on now)] for every entry left behind."""
    out = []
    for key in sorted(base_keys & head_keys):
        file, line = key.rsplit(':', 1)
        forward, back = line_map(diff_of(file))
        now = forward(int(line))
        if now is None or now == int(line):
            continue
        if f'{file}:{back(int(line))}' in base_keys:
            continue
        out.append((key, now))
    return out


def main(argv):
    if '--selftest' in argv[1:]:
        return selftest()
    if len(argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    manifest, base, path = argv[1], argv[2], argv[3] if len(argv) == 4 else '.github/mutants-exempts'
    try:
        top = os.path.realpath(git('rev-parse', '--show-toplevel').strip())
        root = os.path.relpath(os.path.realpath(crate_info.workspace_root(manifest)), top)
        git('rev-parse', '--verify', f'{base}^{{commit}}')
        # A file the base does not have holds no entry there.
        old = git('show', f'{base}:{path}') if git('ls-tree', base, '--', path) else ''
        new = git('show', f'HEAD:{path}') if git('ls-tree', 'HEAD', '--', path) else ''
        left = moved(set(parse_exempts(old)[0]), set(parse_exempts(new)[0]),
                     lambda file: git('diff', '-U0', '--text', '--no-ext-diff', '--no-textconv',
                                      '--no-renames', '--no-color', base, 'HEAD', '--', ':(top,literal)' + os.path.normpath(os.path.join(root, file))))
    except subprocess.CalledProcessError as e:
        print(f'mutants_exempts_moved: {e.stderr.strip()}', file=sys.stderr)
        return 1
    for key, now in left:
        print(f'mutants_exempts_moved: {path}: {key} was left behind, its line is now line {now}; move the '
              'entry, or remove it', file=sys.stderr)
    if not left:
        print('==> mutation exemptions: every entry followed its line through the diff')
    return 1 if left else 0


def selftest():
    import contextlib
    import io
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    forward, back = line_map('@@ -3,0 +4,2 @@\n+a\n+b\n@@ -10,2 +12 @@\n-c\n-d\n+e\n@@ -20 +20,0 @@\n-f\n')
    expect('forward', [forward(n) for n in (3, 4, 9, 10, 11, 12, 19, 20, 21)],
           [3, 6, 11, None, None, 13, 20, None, 21])
    expect('back', [back(n) for n in (3, 4, 5, 6, 11, 12, 13, 20, 21)],
           [3, None, None, 4, 9, None, 12, 19, 21])

    here = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            git('init', '-q')

            def commit(source, exempts):
                os.makedirs('crate/src', exist_ok=True)
                for name, text in (('Cargo.toml', '[package]\nname = "x"\nedition = "2024"\n'), ('src/lib.rs', ''),
                                   ('src/a.rs', source)):
                    with open(f'crate/{name}', 'w') as f:
                        f.write(text)
                with open('exempts', 'w') as f:
                    f.write(exempts)
                git('add', '-A')
                git('-c', 'user.name=selftest', '-c', 'user.email=selftest@invalid', '-c', 'commit.gpgsign=false',
                    'commit', '-q', '--allow-empty', '-m', 'x')
                return git('rev-parse', 'HEAD').strip()

            def quiet(rev, path):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    return main(['moved', 'crate/Cargo.toml', rev, path])

            def inserted(text, line):
                parts = text.splitlines(True)
                return ''.join(parts[:line - 1] + ['new\n'] + parts[line - 1:])

            def judge(source, exempts):
                git('checkout', '-q', '--detach', base)
                commit(source, exempts)
                return quiet(base, 'exempts')

            lines = ''.join(f'line {n}\n' for n in range(1, 9))
            one, two = 'src/a.rs:3 # r\n', 'src/a.rs:3 # r\nsrc/a.rs:4 # r\n'
            base = commit(lines, one)
            expect('nothing changed', judge(lines, one), 0)
            expect('a line above leaves it behind', judge('new\n' + lines, one), 1)
            expect('a deletion above leaves it behind', judge(lines[7:], one), 1)
            expect('a line below does not', judge(lines + 'new\n', one), 0)
            expect('the entry moved with its line', judge('new\n' + lines, 'src/a.rs:4 # r\n'), 0)
            expect('the entry was removed', judge('new\n' + lines, ''), 0)
            expect('the line itself was rewritten', judge(lines.replace('line 3', 'other'), one), 0)
            base = commit(lines, two)
            expect('a shifted run, all entries moved', judge('new\n' + lines, 'src/a.rs:4 # r\nsrc/a.rs:5 # r\n'), 0)
            expect('a shifted run, one entry moved', judge('new\n' + lines, 'src/a.rs:3 # r\nsrc/a.rs:5 # r\n'), 1)
            expect('a shifted run, the second removed', judge('new\n' + lines, 'src/a.rs:4 # r\n'), 0)
            expect('a shifted run, none moved', judge('new\n' + lines, two), 1)
            git('checkout', '-q', '--detach', base)
            expect('no such base', quiet('no-such-rev', 'exempts'), 1)
            added = ''.join(f'src/a.rs:{n} # r\n' for n in (3, 4, 5))
            expect('a new exempted line at the old number, all moved', judge(inserted(lines, 3), added), 0)
            expect('a new line at the old number, its entry not moved', judge(inserted(lines, 3), one), 1)
            base = commit(lines, one)
            expect('the line was deleted, the entry kept', judge(lines.replace('line 3\n', ''), one), 1)
            expect('the same, with the reason written anew',
                   judge(lines.replace('line 3\n', ''), 'src/a.rs:3 # now line 4\n'), 0)
            base = commit(lines, 'src/a.rs:3 # a\nsrc/a.rs:4 # b\n')
            expect('another entry\'s reason is left behind', judge('new\n' + lines, 'src/a.rs:4 # b\n'), 1)
            expect('the reason moved with its line', judge('new\n' + lines, 'src/a.rs:4 # a\n'), 0)
            base = commit(lines, '')
            expect('an entry the base lacks', judge('new\n' + lines, one), 0)
            git('checkout', '-q', '--detach', base)
            expect('no exempts file', quiet(base, 'absent'), 0)
        finally:
            os.chdir(here)
    print('mutants_exempts_moved selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
