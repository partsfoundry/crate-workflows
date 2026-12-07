#!/usr/bin/env python3
"""Rewrite the `<file>:<line>` entries of a mutation exempts file as `<file>: <mutation>` entries.

    python3 mutants_exempts_convert.py --mutate <manifest-path> <exempts-file>
    python3 mutants_exempts_convert.py [--prefix DIR/] <exempts-file> <mutants.out-dir>
    python3 mutants_exempts_convert.py --selftest

An entry keyed by its line goes stale when a line is added above its mutant (helpers/mutants_gate.py
says why). This turns each one into an entry keyed by the mutation, with the same reason, from the
survivors of a mutation run at the commit the file describes:

- `--mutate` runs cargo-mutants (through helpers/cargo-mutants.sh, as every gate does) over the
  exempted lines only, which takes about as long as those mutants' tests. Run it from the
  repository root; the file's entries outside the manifest's crate are left for that crate's run.
- a `mutants.out` directory, or a directory of shards (what `gh run download <run> -p 'mutants*'`
  writes from a full mutation run), reads a run already made. Its commit must be the one the exempts
  file describes, or the lines will not match.

A line entry covers every mutant on its line. Each survivor on it becomes one entry, the reason
kept; survivors with the same mutation in one function become one entry ending `(N mutants)`, and
their reasons are joined when they differ. A line entry is kept as it is, and named, when no survivor
is on its line, when one of its survivors has a mutation that other survivors share and no line entry
covers them all, or when the mutation holds a `#` or already has an entry of its own.

The file is rewritten in place, comments and order kept: each new entry sits where its first line
entry was. Exit 0 when every line entry was rewritten, 1 when one was kept, 2 on a usage error.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mutants_gate import mutation_key, mutation_text, parse_exempts, survivors  # noqa: E402


def entry_line(raw):
    """The `file:line` key of a raw exempts line, or None when it is not a line entry."""
    lines, _, _ = parse_exempts(raw)
    return next(iter(lines), None)


def convert(text, live, prefix=''):
    """(new text, [(key, why it was kept)]) for exempts `text` and the run's survivors `live`.

    `live` is [(file, line, name, verdict)], as mutants_gate.survivors returns it.
    """
    lines, mutations, _ = parse_exempts(text)
    at = {}
    total = {}
    for file, line, name, _ in sorted(live, key=lambda s: (s[0], s[1], s[2])):
        mutation = mutation_text(file, name)
        at.setdefault(f'{file}:{line}', []).append(mutation)
        total[(file, mutation)] = total.get((file, mutation), 0) + 1
    covered = {}
    for key in lines:
        if key.startswith(prefix):
            file = key.rsplit(':', 1)[0]
            for mutation in at.get(key, []):
                covered[(file, mutation)] = covered.get((file, mutation), 0) + 1
    kept = []
    plan = {}
    for key in lines:
        if not key.startswith(prefix):
            continue
        file = key.rsplit(':', 1)[0]
        found = at.get(key, [])
        why = None
        if not found:
            why = 'no survivor is on this line in the run'
        for mutation in found:
            name = mutation_key(file, mutation)
            if '#' in mutation:
                why = f'{name} holds a `#`, which an entry cannot'
            elif (file, mutation) in mutations:
                why = f'{name} already has an entry of its own'
            elif covered[(file, mutation)] != total[(file, mutation)]:
                why = (f'{total[(file, mutation)]} survivors have {name} and the line entries cover '
                       f'{covered[(file, mutation)]}; a test or a reason for the rest first')
        if why:
            kept.append((key, why))
        else:
            plan[key] = [(file, mutation) for mutation in found]
    # A mutation is written once, at the first line entry that reaches it, with every reason given.
    reasons = {}
    for key, targets in plan.items():
        for target in targets:
            reasons.setdefault(target, [])
            if lines[key] not in reasons[target]:
                reasons[target].append(lines[key])
    written = set()
    out = []
    for raw in text.splitlines():
        key = entry_line(raw)
        if key not in plan:
            out.append(raw)
            continue
        for target in plan[key]:
            if target in written:
                continue
            written.add(target)
            count = total[target]
            suffix = f' ({count} mutants)' if count > 1 else ''
            out.append(f'{mutation_key(*target)}{suffix} # {"; ".join(reasons[target])}')
    return '\n'.join(out) + ('\n' if text.endswith('\n') or not text else ''), kept


def mutate(manifest, exempts_text, prefix, root):
    """The survivors of a cargo-mutants run over the lines the line entries under `prefix` name."""
    lines, _, _ = parse_exempts(exempts_text)
    by_file = {}
    for key in lines:
        if key.startswith(prefix):
            file, line = key.rsplit(':', 1)
            by_file.setdefault(file, set()).add(int(line))
    if not by_file:
        return []
    helpers = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as work:
        # A diff that rewrites each exempted line with itself: cargo-mutants checks the diff
        # against the tree, then tests the mutants on the lines it names.
        diff = []
        for file in sorted(by_file):
            source = (Path(root) / file).read_text().splitlines()
            diff += [f'diff --git a/{file} b/{file}', f'--- a/{file}', f'+++ b/{file}']
            for n in sorted(by_file[file]):
                if 1 <= n <= len(source):
                    diff += [f'@@ -{n} +{n} @@', f'-{source[n - 1]}', f'+{source[n - 1]}']
        Path(work, 'lines.diff').write_text('\n'.join(diff) + '\n')
        rc = subprocess.run([os.path.join(helpers, 'cargo-mutants.sh'), '--output', work,
                             '--in-diff', os.path.join(work, 'lines.diff')],
                            cwd=os.path.dirname(os.path.abspath(manifest))).returncode
        if rc not in (0, 2, 3):
            raise RuntimeError(f'cargo mutants exited {rc}')
        out = Path(work, 'mutants.out')
        return survivors(out) if (out / 'outcomes.json').is_file() else []


def main(argv):
    args = argv[1:]
    if args == ['--selftest']:
        return selftest()
    prefix = ''
    if '--prefix' in args:
        i = args.index('--prefix')
        if len(args) < i + 2:
            print(__doc__, file=sys.stderr)
            return 2
        prefix = args[i + 1]
        del args[i:i + 2]
    try:
        if args and args[0] == '--mutate' and len(args) == 3:
            import crate_info
            manifest, exempts = args[1], Path(args[2])
            prefix = crate_info.prefix(manifest)
            live = mutate(manifest, exempts.read_text(), prefix, crate_info.workspace_root(manifest))
        elif len(args) == 2 and not args[0].startswith('--'):
            exempts = Path(args[0])
            live = survivors(args[1])
        else:
            print(__doc__, file=sys.stderr)
            return 2
        text = exempts.read_text()
    except (OSError, RuntimeError, ValueError) as e:
        print(f'mutants_exempts_convert: {e}', file=sys.stderr)
        return 2
    new, kept = convert(text, live, prefix)
    if new != text:
        exempts.write_text(new)
    lines = parse_exempts(text)[0]
    done = len([k for k in lines if k.startswith(prefix)]) - len(kept)
    print(f'==> {exempts}: {done} line entr{"y" if done == 1 else "ies"} rewritten by mutation')
    for key, why in kept:
        print(f'mutants_exempts_convert: kept {key}: {why}', file=sys.stderr)
    return 1 if kept else 0


def selftest():
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def s(file, line, mutation):
        return (file, line, f'{file}:{line}:9: {mutation}', 'SURVIVOR')

    text = ('# A comment stays.\n'
            'src/a.rs:16 # at 100 both arms return 100\n'
            'src/a.rs: replace - with + in g # already by mutation\n'
            'src/b.rs:3 # commutative\n'
            'src/b.rs:9 # commutative\n'
            'src/b.rs:30 # gone\n'
            'other/src/c.rs:2 # another crate\n')
    live = [s('src/a.rs', 16, 'replace > with >= in f'),
            s('src/a.rs', 40, 'replace - with + in g'),
            s('src/b.rs', 3, 'replace + with - in <impl Add for P>::add'),
            s('src/b.rs', 9, 'replace + with - in <impl Add for P>::add')]
    new, kept = convert(text, live)
    expect('rewritten', new,
           '# A comment stays.\n'
           'src/a.rs: replace > with >= in f # at 100 both arms return 100\n'
           'src/a.rs: replace - with + in g # already by mutation\n'
           'src/b.rs: replace + with - in <impl Add for P>::add (2 mutants) # commutative\n'
           'src/b.rs:30 # gone\n'
           'other/src/c.rs:2 # another crate\n')
    expect('kept', [k for k, _ in kept], ['src/b.rs:30', 'other/src/c.rs:2'])
    new, kept = convert(text, live, prefix='src/')
    expect('another crate is left alone', [k for k, _ in kept], ['src/b.rs:30'])
    _, kept = convert('src/b.rs:3 # one of two\n', live)
    expect('a mutation half covered is kept', [k for k, _ in kept], ['src/b.rs:3'])
    _, kept = convert('src/a.rs:40 # covered twice\nsrc/a.rs: replace - with + in g # own\n', live)
    expect('a mutation with its own entry is kept', [k for k, _ in kept], ['src/a.rs:40'])
    new, _ = convert('src/b.rs:3 # one\nsrc/b.rs:9 # two\n', live)
    expect('reasons joined', new,
           'src/b.rs: replace + with - in <impl Add for P>::add (2 mutants) # one; two\n')
    two = [s('src/d.rs', 5, 'replace | with ^ in h'), s('src/d.rs', 5, 'replace | with & in h')]
    new, kept = convert('src/d.rs:5 # bits never overlap\n', two)
    expect('one line, two mutations', new, 'src/d.rs: replace | with & in h # bits never overlap\n'
           'src/d.rs: replace | with ^ in h # bits never overlap\n')
    # What is written must pass the gate it is written for.
    g_lines, g_mutations, problems = parse_exempts(new)
    expect('the result parses', (g_lines, len(g_mutations), problems), ({}, 2, []))
    import contextlib
    import io
    with contextlib.redirect_stderr(io.StringIO()):
        expect('main wants arguments', main(['convert']), 2)
    print('mutants_exempts_convert selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
