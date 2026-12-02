#!/usr/bin/env python3
"""The Kani harnesses split across several jobs, so a crate with slow proofs keeps each job short.

    python3 kani_shards.py --manifest-path Cargo.toml --shards N   # the matrix, as JSON
    python3 kani_shards.py --selftest

With `--shards 1` the matrix is one shard with no harness list: the job runs `cargo kani` over the
whole crate, as it did before shards existed, and nothing is read from the sources.

With more, the harnesses are the `#[kani::proof]` functions under `src/` that `falsify.py` reads,
each named the way Kani names it (`<module path>::<inline modules>::<fn>`). Each shard runs its own
with `--exact --harness <name>` once per harness, and Kani fails a run whose name matches nothing,
so a misread name is red rather than skipped. A harness written in a form that reader does not
see (`kani::proof_for_contract`, a `cfg_attr`) would be run by no shard, so the plan counts every
`kani::proof` token in the code and refuses to shard when the count and the harnesses disagree.

Shards are balanced by the measured seconds in the caller's `.github/kani-harness-seconds`, one
line per harness, `<harness> <seconds>`, from a Kani run's own timing (`#` starts a comment). The
longest harness goes first, each to the shard with the fewest seconds so far, then the fewest
harnesses, then the lowest number. A harness without a line counts as 0 seconds, so a file-less
crate gets round-robin in file order. A line naming no harness, a malformed line, or a second line
for one harness fails: a stale timing is a record that lies. More shards than harnesses fails,
since some shard would run nothing.

The output is a JSON list for a matrix `include`: `{"shard": K, "harnesses": "<args>"}`, where
`<args>` is empty for one shard and otherwise the `--exact --harness ...` arguments.

Name: provisional, like every name here.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import falsify  # noqa: E402

SECONDS_FILE = '.github/kani-harness-seconds'
PROOF_TOKEN = re.compile(r'kani\s*::\s*proof')


def harnesses(root):
    """[qualified name] of every `#[kani::proof]` under root/src, in file order."""
    return [falsify.module_prefix(f, root) + name
            for f, _line, name, *_ in falsify.records(root) if name is not None]


def proof_tokens(root):
    """How many `kani::proof` tokens the code under root/src holds, comments and strings blanked."""
    return sum(len(PROOF_TOKEN.findall(falsify.blank_non_code(f.read_text())))
               for f in sorted((root / 'src').rglob('*.rs')))


def read_seconds(text, names):
    """({harness: seconds}, [finding]) from a seconds file's text, judged against names."""
    seconds, findings = {}, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2 or not parts[1].isdigit():
            findings.append(f'{SECONDS_FILE}:{n}: want `<harness> <seconds>`, got {raw.strip()!r}')
            continue
        name, value = parts[0], int(parts[1])
        if name not in names:
            findings.append(f'{SECONDS_FILE}:{n}: {name} is no harness under src/; '
                            f'remove the line or fix the name')
        elif name in seconds:
            findings.append(f'{SECONDS_FILE}:{n}: {name} has a line already')
        else:
            seconds[name] = value
    return seconds, findings


def assign(names, seconds, n):
    """[[name]] for n shards: longest first, each to the lightest shard, file order kept inside."""
    order = sorted(range(len(names)), key=lambda i: (-seconds.get(names[i], 0), i))
    load = [(0, 0)] * n
    picked = [[] for _ in range(n)]
    for i in order:
        k = min(range(n), key=lambda s: (load[s], s))
        picked[k].append(i)
        load[k] = (load[k][0] + seconds.get(names[i], 0), load[k][1] + 1)
    return [[names[i] for i in sorted(p)] for p in picked]


def matrix(shards):
    return [{'shard': k, 'harnesses': ' '.join(['--exact'] + [a for h in names for a in ('--harness', h)])}
            for k, names in enumerate(shards)]


def plan(root, n, seconds_text):
    """(matrix, [finding])."""
    if n == 1:
        return [{'shard': 0, 'harnesses': ''}], []
    names = harnesses(root)
    tokens = proof_tokens(root)
    if tokens != len(names):
        return None, [f'kani_shards: {tokens} `kani::proof` token(s) under src/ but {len(names)} '
                      f'`#[kani::proof]` harness(es) read; a harness in another form would run in no '
                      f'shard, so shard with kani-shards: 1']
    if n > len(names):
        return None, [f'kani_shards: {n} shards for {len(names)} harness(es); a shard would run none']
    seconds, findings = read_seconds(seconds_text, set(names))
    if findings:
        return None, findings
    shards = assign(names, seconds, n)
    for k, s in enumerate(shards):
        total = sum(seconds.get(h, 0) for h in s)
        print(f'==> kani shard {k} of {n}: {len(s)} harness(es), {total} measured second(s)',
              file=sys.stderr)
    return matrix(shards), []


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--manifest-path', default='Cargo.toml')
    ap.add_argument('--shards', type=int, default=1)
    ap.add_argument('--seconds', help=f'the timing file (default: {SECONDS_FILE} under the cwd)')
    ap.add_argument('--selftest', action='store_true')
    args = ap.parse_args(argv[1:])
    if args.selftest:
        return selftest()
    if args.shards < 1:
        print(f'kani_shards: --shards wants a whole number above zero, got {args.shards}',
              file=sys.stderr)
        return 1
    path = Path(args.seconds or SECONDS_FILE)
    text = path.read_text() if path.is_file() else ''
    result, findings = plan(Path(args.manifest_path).resolve().parent, args.shards, text)
    for f in findings:
        print(f, file=sys.stderr)
    if result is None:
        return 1
    print(json.dumps(result, separators=(',', ':')))
    return 0


def selftest():
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def proof(name):
        return f'/// Falsification: replayable `x`\n#[kani::proof]\nfn {name}() {{}}\n'

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'src').mkdir()
        (root / 'src' / 'lib.rs').write_text('mod proofs;\n' + proof('top'))
        (root / 'src' / 'proofs.rs').write_text(
            ''.join(proof(n) for n in ('a', 'b', 'c', 'd')) + '// kani::proof in a comment\n'
            + 'const S: &str = "kani::proof";\n')
        expect('names, qualified, file order', harnesses(root),
               ['top', 'proofs::a', 'proofs::b', 'proofs::c', 'proofs::d'])
        expect('comments and strings are not tokens', proof_tokens(root), 5)

        got, findings = plan(root, 1, 'garbage')
        expect('one shard runs everything and reads nothing', (got, findings),
               ([{'shard': 0, 'harnesses': ''}], []))

        got, findings = plan(root, 2, '')
        expect('no timings: round-robin', findings, [])
        expect('no timings: shard 0', got[0]['harnesses'],
               '--exact --harness top --harness proofs::b --harness proofs::d')
        expect('no timings: shard 1', got[1]['harnesses'],
               '--exact --harness proofs::a --harness proofs::c')

        timings = 'proofs::a 400  # the slow one\nproofs::b 300\nproofs::c 250\n\n# note\ntop 10\n'
        got, findings = plan(root, 2, timings)
        expect('timed: no findings', findings, [])
        # a=400 -> 0; b=300 -> 1; c=250 -> 1 (550); top=10 -> 0 (410); d=0 -> 0 (410 < 550)
        expect('timed: shard 0', got[0]['harnesses'],
               '--exact --harness top --harness proofs::a --harness proofs::d')
        expect('timed: shard 1', got[1]['harnesses'],
               '--exact --harness proofs::b --harness proofs::c')

        _, findings = plan(root, 2, 'proofs::gone 5\n')
        expect('stale line refused', len(findings) == 1 and 'no harness' in findings[0], True)
        _, findings = plan(root, 2, 'proofs::a 5\nproofs::a 6\n')
        expect('second line refused', len(findings) == 1 and 'already' in findings[0], True)
        _, findings = plan(root, 2, 'proofs::a five\n')
        expect('malformed line refused', len(findings) == 1 and 'want' in findings[0], True)
        _, findings = plan(root, 6, '')
        expect('more shards than harnesses refused', 'would run none' in findings[0], True)

        (root / 'src' / 'contract.rs').write_text('#[kani::proof_for_contract(f)]\nfn g() {}\n')
        _, findings = plan(root, 2, '')
        expect('another harness form refuses to shard', 'another form' in findings[0], True)
        got, findings = plan(root, 1, '')
        expect('another harness form still runs unsharded', findings, [])

    print('kani_shards selftest: ' + ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
