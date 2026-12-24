#!/usr/bin/env python3
"""One shard of a crate's Kani harnesses, so a crate with slow proofs keeps each job short.

    python3 kani_shards.py matrix --shards N                            # [1,...,N], for a job matrix
    python3 kani_shards.py run --shard K --shards N --manifest-path Cargo.toml --kani-args "..."
    python3 kani_shards.py --selftest

`run` asks Kani for the harnesses (`cargo kani list --format json`, in the manifest's directory), so
an imported attribute, a contract harness or one behind a `cfg` is counted as Kani counts it. Every
shard computes the same assignment from that list and runs its own part with `--exact --harness
<name>` once per harness. The run is green only when Kani exits 0 and its closing line says it
verified exactly as many harnesses as the shard asked for, with no failure.

A `.github/kani-harness-apart` file beside the manifest names harnesses to prove apart, one per
line: each such harness leaves its shard's batch command and runs in its own command, whose closing
line must say it verified exactly 1. A listed name Kani does not list fails the run, so the list
cannot outlive its harness. An absent or empty file changes nothing. A row that names a module is
not supported: the shard already sends every harness of its set in one command, so a module prefix
saves no compile, and it would trade an exact set for a substring match that only the closing-line
count guards. The riscv64 run with a patched Kani is not carried here; it reopens on a second crate
with architecture-gated harnesses, or on model-checking/kani#4913 shipping in a release, which
removes the pin and the build.

Kani 0.68.0 reads the manifest's `[package.metadata.kani] unstable` table for a run but not for
`list`, so `run` passes `-Z <feature>` to `list` for each feature the table sets to true, in the
table's order. Without it a crate that uses `#[kani::stub]` fails to compile while listing.

Kani 0.69.0 writes the list under `<target-dir>/kani/` rather than beside the manifest, so `run`
reads the path it wrote from the `Wrote list results to` line Kani prints, and both 0.68.0 and
0.69.0 work.

`cargo kani list` takes none of the arguments that choose harnesses, so with more than one shard
`--kani-args` may hold only `--jobs`, `-j` and `--output-format`. Anything else (`--tests`,
`--workspace`, a feature) could make the run and the list disagree, and is refused. A crate that
needs one keeps `kani-shards: 1`, where a run with no apart list is plain `cargo kani`; an apart
list there narrows the run to Kani's list and takes the same limited arguments.

Shards are balanced by the measured seconds in `.github/kani-harness-seconds` beside the manifest,
one line per harness, `<harness> <seconds>` (`#` starts a comment). The longest harness goes first,
each to the shard with the fewest seconds so far, then the fewest harnesses, then the lowest number.
A harness without a line counts as 0 seconds, so no file means round-robin. A line naming no
harness, a malformed line or a second line for one harness fails: a stale timing is a record that
lies. More shards than harnesses fails, since some shard would run nothing, and so do two harnesses
of one name, since `--exact` cannot tell them apart.

Name: provisional, like every name here.
"""

import argparse
import json
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from falsify import VERDICT  # noqa: E402

SECONDS_FILE = '.github/kani-harness-seconds'
APART_FILE = '.github/kani-harness-apart'


def listed(text):
    """[harness] in a `cargo kani list` JSON document, sorted, contract harnesses included."""
    doc = json.loads(text)
    names = [h for kind in ('standard-harnesses', 'contract-harnesses')
             for hs in doc[kind].values() for h in hs]
    total = doc.get('totals', {})
    said = total.get('standard-harnesses', 0) + total.get('contract-harnesses', 0)
    if said != len(names):
        raise ValueError(f'cargo kani list names {len(names)} harness(es) but totals {said}')
    return sorted(names)


def written_path(output):
    """The path `cargo kani list --format json` printed it wrote, or None."""
    found = None
    for line in output.splitlines():
        if line.startswith('Wrote list results to '):
            found = line[len('Wrote list results to '):].strip()
    return Path(found) if found else None


def refused_args(args):
    """The first of args that could change which harnesses a run covers, or None."""
    rest = list(args)
    while rest:
        a = rest.pop(0)
        if a in ('--jobs', '-j'):
            # Kani takes `-j` with no number, so only a number is its value.
            if rest and rest[0].isdecimal():
                rest.pop(0)
        elif a == '--output-format':
            if not rest or rest.pop(0).startswith('-'):
                return a
        elif not a.startswith(('--jobs=', '--output-format=')):
            return a
    return None


def unstable_flags(manifest_text):
    """['-Z', feature, ...] for each feature `[package.metadata.kani] unstable` sets to true."""
    table = tomllib.loads(manifest_text)
    table = table.get('package', {}).get('metadata', {}).get('kani', {}).get('unstable', {})
    return [a for feature, on in table.items() if on is True for a in ('-Z', feature)]


def read_seconds(text, names):
    """({harness: seconds}, [finding]) from a seconds file's text, judged against names."""
    seconds, findings = {}, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2 or not parts[1].isdecimal():
            findings.append(f'{SECONDS_FILE}:{n}: want `<harness> <seconds>`, got {raw.strip()!r}')
        elif parts[0] not in names:
            findings.append(f'{SECONDS_FILE}:{n}: {parts[0]} is no harness Kani lists; '
                            f'remove the line or fix the name')
        elif parts[0] in seconds:
            findings.append(f'{SECONDS_FILE}:{n}: {parts[0]} has a line already')
        else:
            seconds[parts[0]] = int(parts[1])
    return seconds, findings


def read_apart(text, names):
    """([harness], [finding]) from an apart file's text, judged against names."""
    apart, findings = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        if line not in names:
            findings.append(f'{APART_FILE}:{n}: {line} is no harness Kani lists; '
                            f'remove the line or fix the name')
        else:
            apart.append(line)
    return apart, findings


def assign(names, seconds, n):
    """[[name]] for n shards: longest first, each to the lightest shard."""
    load = [(0, 0)] * n
    shards = [[] for _ in range(n)]
    for name in sorted(names, key=lambda h: (-seconds.get(h, 0), h)):
        k = min(range(n), key=lambda s: (load[s], s))
        shards[k].append(name)
        load[k] = (load[k][0] + seconds.get(name, 0), load[k][1] + 1)
    return [sorted(s) for s in shards]


def plan(names, n, seconds_text):
    """(shards, [finding])."""
    if len(set(names)) != len(names):
        twice = sorted({h for h in names if names.count(h) > 1})
        return None, [f'kani_shards: {", ".join(twice)} names more than one harness']
    if n > len(names):
        return None, [f'kani_shards: {n} shards for {len(names)} harness(es); a shard would run none']
    seconds, findings = read_seconds(seconds_text, set(names))
    if findings:
        return None, findings
    return assign(names, seconds, n), []


def verified_all(output, want):
    """The reason the run's output does not show exactly want harnesses verified, or None."""
    m = VERDICT.search(output)
    if m is None:
        return 'Kani printed no closing line'
    if tuple(map(int, m.groups())) != (want, 0, want):
        return f'Kani closed with {m.group(0)!r}; the shard asked for {want}'
    return None


def kani(command, root):
    """(returncode, output) of a Kani command run in root, printed as it goes."""
    seen = []
    with subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace') as p:
        for line in p.stdout:
            print(line, end='', flush=True)
            seen.append(line)
    return p.returncode, ''.join(seen)


def run(manifest, shard, n, kani_args, cargo='cargo'):
    extra = shlex.split(kani_args)
    root = Path(manifest).resolve().parent
    apart_file = root / APART_FILE
    apart_text = apart_file.read_text() if apart_file.is_file() else ''
    apart_lines = [raw.split('#', 1)[0].strip() for raw in apart_text.splitlines()]
    apart_lines = [line for line in apart_lines if line]
    if n == 1 and not apart_lines:
        # One shard with no apart list is plain `cargo kani`, so a crate that needs an argument
        # `list` cannot follow keeps it.
        return kani([cargo, 'kani', *extra], root)[0]
    bad = refused_args(extra)
    if bad is not None:
        if n > 1:
            print(f'kani_shards: {bad} in kani-args may change which harnesses run, and '
                  f'`cargo kani list` cannot follow it; use kani-shards: 1', file=sys.stderr)
        else:
            print(f'kani_shards: {bad} in kani-args may change which harnesses run, and '
                  f'an apart list cannot follow it; remove it', file=sys.stderr)
        return 1
    manifest_file = Path(manifest).resolve()
    flags = unstable_flags(manifest_file.read_text()) if manifest_file.is_file() else []
    code, output = kani([cargo, 'kani', 'list', *flags, '--format', 'json'], root)
    if code != 0:
        return 1
    out = written_path(output)
    if out is None:
        print('kani_shards: `cargo kani list --format json` printed no '
              '`Wrote list results to <path>` line', file=sys.stderr)
        return 1
    if not out.is_absolute():
        out = root / out
    names = listed(out.read_text())
    out.unlink()
    path = root / SECONDS_FILE
    shards, findings = plan(names, n, path.read_text() if path.is_file() else '')
    apart, apart_findings = read_apart(apart_text, set(names))
    findings += apart_findings
    for f in findings:
        print(f, file=sys.stderr)
    if findings:
        return 1
    mine = shards[shard - 1]
    print(f'==> kani shard {shard} of {n}: {len(mine)} of {len(names)} harness(es): '
          + ', '.join(mine), flush=True)
    mine_set, apart_set = set(mine), set(apart)
    batch = [h for h in mine if h not in apart_set]
    if batch:
        code, output = kani([cargo, 'kani', *extra, '--exact',
                             *(a for h in batch for a in ('--harness', h))], root)
        if code != 0:
            return 1
        why = verified_all(output, len(batch))
        if why is not None:
            print(f'kani_shards: {why}', file=sys.stderr)
            return 1
    for h in (x for x in apart if x in mine_set):
        print(f'==> kani: {h} apart from the rest', flush=True)
        code, output = kani([cargo, 'kani', *extra, '--exact', '--harness', h], root)
        if code != 0:
            return 1
        why = verified_all(output, 1)
        if why is not None:
            print(f'kani_shards: {h} apart: {why}', file=sys.stderr)
            return 1
    return 0


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='action', required=True)
    for name in ('matrix', 'run'):
        p = sub.add_parser(name)
        p.add_argument('--shards', type=int, required=True)
        if name == 'run':
            p.add_argument('--shard', type=int, required=True)
            p.add_argument('--manifest-path', default='Cargo.toml')
            p.add_argument('--kani-args', default='')
    args = ap.parse_args(argv[1:])
    if args.shards < 1 or not 1 <= getattr(args, 'shard', 1) <= args.shards:
        print('kani_shards: want --shards above zero and --shard from 1 to it', file=sys.stderr)
        return 1
    if args.action == 'matrix':
        print(json.dumps(list(range(1, args.shards + 1)), separators=(',', ':')))
        return 0
    return run(args.manifest_path, args.shard, args.shards, args.kani_args)


# Stands in for cargo in the selftest: `list` writes list.json's text to the path in `list-path`, or
# to kani-list.json without that file, prints the path unless `list-unprinted` exists, and exits with
# the number in `list-exit`, or 0 without that file; a run writes its arguments to ran.txt and closes
# with the harness count plus the number in `drift`.
FAKE_CARGO = '''#!/usr/bin/env python3
import os, sys
if sys.argv[2] == 'list':
    open('listed.txt', 'w').write(' '.join(sys.argv[1:]))
    path = open('list-path').read().strip() if os.path.exists('list-path') else 'kani-list.json'
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    open(path, 'w').write(open('list.json').read())
    if not os.path.exists('list-unprinted'):
        print(f'Wrote list results to {os.path.abspath(path)}')
    sys.exit(int(open('list-exit').read()) if os.path.exists('list-exit') else 0)
open('ran.txt', 'a').write(' '.join(sys.argv[1:]) + '\\n')
n = sys.argv.count('--harness') + int(open('drift').read())
print(f'Complete - {n} successfully verified harnesses, 0 failures, {n} total.')
sys.exit(int(open('exit').read()))
'''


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

    def finding(label, names, n, text, fragment):
        shards, findings = plan(names, n, text)
        expect(label, shards is None and len(findings) == 1 and fragment in findings[0], True)

    names = ['a', 'b', 'c', 'd', 'top']
    expect('no timings: round-robin', plan(names, 2, ''), ([['a', 'c', 'top'], ['b', 'd']], []))
    timings = 'a 400  # the slow one\nb 300\nc 250\n\n# note\ntop 10\n'
    expect('timings balance', plan(names, 2, timings), ([['a', 'd', 'top'], ['b', 'c']], []))
    for n in range(1, 6):
        shards, _ = plan(names, n, timings)
        expect(f'{n} shards cover each harness once', sorted(sum(shards, [])), names)
        expect(f'{n} shards: none empty', all(shards), True)
    finding('stale line', names, 2, 'gone 5\n', 'no harness')
    finding('second line', names, 2, 'a 5\na 6\n', 'already')
    finding('malformed line', names, 2, 'a five\n', 'want')
    finding('superscript digit', names, 2, 'a ²\n', 'want')
    finding('more shards than harnesses', names, 6, '', 'would run none')
    finding('one name twice', ['a', 'a', 'b'], 2, '', 'more than one')

    for args, want in (('', None), ('--jobs 2 --output-format=terse', None), ('-j 4', None),
                       ('--jobs=2 --output-format terse', None), ('--tests', '--tests'),
                       ('--jobs 2 --workspace', '--workspace'), ('--harness x', '--harness'),
                       ('--features f', '--features'), ('-p m', '-p'),
                       ('-j --tests', '--tests'), ('--jobs --workspace', '--workspace'),
                       ('-j', None), ('--output-format --tests', '--output-format')):
        expect(f'kani-args {args!r}', refused_args(shlex.split(args)), want)

    good = 'Complete - 3 successfully verified harnesses, 0 failures, 3 total.'
    expect('verdict matches', verified_all(good, 3), None)
    expect('verdict short', verified_all(good, 4) is None, False)
    expect('verdict absent', verified_all('', 3) is None, False)

    doc = {'standard-harnesses': {'src/p.rs': ['p::b', 'p::a']},
           'contract-harnesses': {'src/q.rs': ['q::c']},
           'totals': {'standard-harnesses': 2, 'contract-harnesses': 1}}
    expect('list: contracts included', listed(json.dumps(doc)), ['p::a', 'p::b', 'q::c'])
    doc['totals']['standard-harnesses'] = 3
    try:
        listed(json.dumps(doc))
        expect('list: totals disagree', 'accepted', 'refused')
    except ValueError:
        pass
    doc['totals']['standard-harnesses'] = 2

    expect('written path', written_path('noise\nWrote list results to /tmp/x/kani-list.json\n'),
           Path('/tmp/x/kani-list.json'))
    expect('written path absent',
           written_path('Complete - 0 successfully verified harnesses, 0 failures, 0 total.\n'),
           None)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cargo = root / 'fake-cargo'
        cargo.write_text(FAKE_CARGO)
        cargo.chmod(0o755)
        (root / 'list.json').write_text(json.dumps(doc))

        def go(shard, args='--jobs 2', drift=0, code=0, n=2):
            (root / 'drift').write_text(str(drift))
            (root / 'exit').write_text(str(code))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return run(root / 'Cargo.toml', shard, n, args, str(cargo))

        expect('run: both shards green', (go(1), go(2)), (0, 0))
        expect('run: the commands', (root / 'ran.txt').read_text().splitlines(),
               ['kani --jobs 2 --exact --harness p::a --harness q::c',
                'kani --jobs 2 --exact --harness p::b'])
        expect('run: no manifest, no list flags', (root / 'listed.txt').read_text(),
               'kani list --format json')
        manifest = root / 'Cargo.toml'
        for label, text, want in (
                ('no table', '[package]\nname = "m"\n', 'kani list --format json'),
                ('stubbing', '[package.metadata.kani]\nunstable = { stubbing = true }\n',
                 'kani list -Z stubbing --format json'),
                ('false', '[package.metadata.kani]\nunstable = { stubbing = false }\n',
                 'kani list --format json'),
                ('two features', '[package.metadata.kani.unstable]\nstubbing = true\n'
                 'function-contracts = true\nghost = false\n',
                 'kani list -Z stubbing -Z function-contracts --format json')):
            manifest.write_text(text)
            go(1)
            expect(f'run: list flags, {label}', (root / 'listed.txt').read_text(), want)
        manifest.unlink()
        expect('run: one fewer verified is red', go(1, drift=-1), 1)
        expect('run: a failing Kani is red', go(1, code=1), 1)
        (root / 'list-exit').write_text('1')
        expect('run: a failing list is red', go(1), 1)
        (root / 'list-exit').unlink()
        expect('run: a refused argument is red', go(1, args='--tests'), 1)
        (root / '.github').mkdir()
        (root / SECONDS_FILE).write_text('gone 5\n')
        expect('run: the seconds file beside the manifest is read', go(1), 1)
        (root / SECONDS_FILE).unlink()
        (root / 'ran.txt').unlink(missing_ok=True)
        (root / APART_FILE).write_text('q::c\n')
        expect('run: a listed harness proves alone', go(1), 0)
        expect('run: the batch leaves the listed harness out',
               (root / 'ran.txt').read_text().splitlines(),
               ['kani --jobs 2 --exact --harness p::a',
                'kani --jobs 2 --exact --harness q::c'])
        (root / 'ran.txt').unlink(missing_ok=True)
        (root / APART_FILE).write_text('gone\n')
        expect('run: an apart name Kani does not list is red', go(1), 1)
        (root / APART_FILE).write_text('')
        (root / 'ran.txt').unlink(missing_ok=True)
        expect('run: an empty apart file changes nothing', go(1), 0)
        expect('run: empty file, the whole batch',
               (root / 'ran.txt').read_text().splitlines(),
               ['kani --jobs 2 --exact --harness p::a --harness q::c'])
        (root / APART_FILE).unlink()
        (root / 'ran.txt').unlink(missing_ok=True)
        (root / 'listed.txt').unlink(missing_ok=True)
        expect('run: one shard with no file is plain cargo kani', go(1, args='--tests', n=1), 0)
        expect('run: one shard runs the arguments unread',
               (root / 'ran.txt').read_text().splitlines(), ['kani --tests'])
        expect('run: one shard with no file does not list', (root / 'listed.txt').exists(), False)
        (root / 'ran.txt').unlink(missing_ok=True)
        (root / APART_FILE).write_text('q::c\n')
        expect('run: one shard proves a listed harness apart', go(1, args='', n=1), 0)
        expect('run: one shard, the batch and the apart harness',
               (root / 'ran.txt').read_text().splitlines(),
               ['kani --exact --harness p::a --harness p::b',
                'kani --exact --harness q::c'])
        (root / APART_FILE).unlink()
        (root / 'list-path').write_text('target/kani/kani-list.json\n')
        (root / 'ran.txt').unlink(missing_ok=True)
        expect('run: the list under the target directory is read', (go(1), go(2)), (0, 0))
        expect('run: the target directory list, the commands',
               (root / 'ran.txt').read_text().splitlines(),
               ['kani --jobs 2 --exact --harness p::a --harness q::c',
                'kani --jobs 2 --exact --harness p::b'])
        expect('run: the target directory list is unlinked',
               (root / 'target/kani/kani-list.json').exists(), False)
        (root / 'list-path').unlink()
        (root / 'list-unprinted').write_text('x\n')
        with (contextlib.redirect_stdout(io.StringIO()),
              contextlib.redirect_stderr(io.StringIO()) as err):
            code = run(root / 'Cargo.toml', 1, 2, '--jobs 2', str(cargo))
        expect('run: no printed path is red and says so',
               (code, 'printed no `Wrote list results to <path>` line' in err.getvalue()), (1, True))
        (root / 'list-unprinted').unlink()
        (root / 'kani-list.json').unlink(missing_ok=True)

    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
        expect('matrix', main(['', 'matrix', '--shards', '3']), 0)
        expect('matrix: zero refused', main(['', 'matrix', '--shards', '0']), 1)
        expect('run: shard past the last', main(['', 'run', '--shards', '2', '--shard', '3']), 1)
    expect('matrix text', out.getvalue(), '[1,2,3]\n')

    print('kani_shards selftest: ' + ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
