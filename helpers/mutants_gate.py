#!/usr/bin/env python3
"""A mutation survivor fails the run unless the caller exempted it with a reason.

    python3 mutants_gate.py [--diff] [--shards N] [--prefix DIR/] [--findings FILE] <mutants.out-dir> [<exempts-file>]
    python3 mutants_gate.py [--prefix DIR/] --listed LIST.json <exempts-file>

cargo-mutants writes `outcomes.json` in its `mutants.out` directory. The directory given here is
either one such directory, or a directory whose subdirectories each hold one: the shards of one
run (`cargo mutants --shard k/n`), judged together, since an exemption that names no survivor can
only be called stale once every shard has reported. A run of one shard downloads as the first
form (actions/download-artifact extracts a lone artifact into the download directory itself) and
a run of several as the second; both are read here.

`--shards N` refuses the run unless exactly N `outcomes.json` files are found, so a shard that
left nothing cannot pass as a smaller run, and zero files is always an error.

A mutant whose tests did not catch it is a survivor: either the tests do not cover the mutation,
or the mutation is genuinely equivalent behavior, and only the second is worth keeping. A mutant
whose tests ran past cargo-mutants' timeout is judged the same way, since a hang is not a catch.
The exempt file carries one mutant per line, matched on its `file:line` prefix, with the reason in
words on the same line after a `#`. One line covers every mutant on that source line. An exempt
line without a reason is refused, and a mutant listed in the file that no longer exists is refused
too, so the list can only shrink by a diff that says why.

`--prefix DIR/` is for a repository of several crates, whose one exempts file holds every crate's
entries, each named from the workspace root (`DIR/src/lib.rs:16`, which is how cargo-mutants names
a file). A run of one crate can only reach its own survivors, so only the entries under its
prefix can be called stale; the rest are judged by their own crate's run.

`--diff` judges a run over a pull request's changed lines (`cargo mutants --in-diff`). Such a run
generates the mutants of the changed lines only, so an exemption that names no survivor in it is
not stale, only out of reach, and the stale-exemption check is skipped. A survivor or a timeout
that is not exempted fails the same way. The full mutation run, without `--diff`, is the one that
calls an exemption stale.

`--listed LIST.json` judges the exempts file alone, against `cargo mutants --list --json`, with
nothing tested: an entry on a line that holds no mutant fails, as does a malformed one. An entry
that has shifted onto another mutant's line is not seen here; helpers/mutants_exempts_moved.py
refuses the pull request that shifts it.

`--findings FILE` also writes what the gate refused as JSON, for helpers/mutation_issue.py to
list in the crate's issue: `refused` ([{verdict, where, mutant}]), `stale` and `malformed` (the
exemption entries refused, each a string), and `error` (why no mutant could be judged, or null).
The file is written on every path, green or red, so its absence means the gate never ran.

There is no triage ledger or census here: survive, exempt with a reason, or fail.
"""

import json
import os
import re
import sys
from pathlib import Path


# The outcome summaries that fail the gate unless exempted, and the word the failure prints.
JUDGED = {'MissedMutant': 'SURVIVOR', 'Timeout': 'TIMEOUT'}


def outcome_files(out_dir):
    """The `outcomes.json` of one run, or of every shard under `out_dir`, in a stable order."""
    out_dir = Path(out_dir)
    if (out_dir / 'outcomes.json').is_file():
        return [out_dir / 'outcomes.json']
    return sorted(out_dir.glob('*/outcomes.json'))


def survivors(out_dir):
    """[(file, line, name, verdict)] for every mutant the tests did not catch, over every shard.

    cargo-mutants (27.x) writes `outcomes.json`: one entry per run, `summary` naming the verdict,
    `scenario.Mutant` carrying the mutant's file, span and name. A mutant the tests did not catch
    is summary `MissedMutant`; one whose tests hung is `Timeout`.
    """
    files = outcome_files(out_dir)
    if not files:
        raise FileNotFoundError(f'no outcomes.json in {out_dir} or in any directory under it')
    out = []
    for path in files:
        for entry in json.loads(path.read_text()).get('outcomes', []):
            verdict = JUDGED.get(entry.get('summary'))
            if verdict is None:
                continue
            mutant = (entry.get('scenario') or {}).get('Mutant') or {}
            line = ((mutant.get('span') or {}).get('start') or {}).get('line', '?')
            out.append((mutant.get('file', '?'), line, mutant.get('name', ''), verdict))
    return out


def parse_exempts(text):
    """{(file:line)} and problems. A line is `<file>:<line> <reason>`; a raise needs a reason."""
    lines, problems = {}, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        m = re.match(r'^(\S+?):\s*(\d+)\s*#\s*(.+)$', line)
        if not m:
            problems.append(f'{n}: want `<file>:<line> # <reason>`, got {line!r}')
            continue
        lines[f'{m.group(1)}:{m.group(2)}'] = m.group(3).strip()
    return lines, problems


SUMMARY_LIMIT = 800_000  # bytes; GitHub refuses a step summary over 1 MiB


def summary_text(refused, limit=SUMMARY_LIMIT):
    """Markdown naming every refused mutant, or as many as fit under `limit` bytes with the count
    left out stated. The job log always holds the whole list."""
    if not refused:
        return ''
    lines = [f'### Mutation: {len(refused)} mutant(s) the tests did not catch and no exemption '
             'covers\n', '| verdict | where | mutant |', '| --- | --- | --- |']
    size = sum(len(x) + 1 for x in lines)
    shown = 0
    for verdict, key, desc in refused:
        row = f'| {verdict} | `{key}` | {desc.replace("|", chr(92) + "|")} |'
        if size + len(row) + 1 > limit:
            break
        lines.append(row)
        size += len(row) + 1
        shown += 1
    if shown < len(refused):
        lines.append(f'\n{len(refused) - shown} more not listed here for size; the job log '
                     'names every one.')
    return '\n'.join(lines) + '\n'


def write_summary(refused):
    """Append the refused mutants to `GITHUB_STEP_SUMMARY`, if the runner gave one."""
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    text = summary_text(refused)
    if path and text:
        with open(path, 'a') as f:
            f.write(text + '\n')


def judge_listed(list_path, exempt_path, prefix):
    """`--listed`: 1 if an entry under `prefix` sits on no listed mutant's line, else 0."""
    try:
        mutants = json.loads(Path(list_path).read_text())
        if not isinstance(mutants, list):
            raise TypeError('not a list')
        listed = {f"{m['file']}:{m['span']['start']['line']}" for m in mutants}
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f'mutants_gate: {list_path} is not a list of mutants: {e!r}', file=sys.stderr)
        return 1
    try:
        exempts, problems = parse_exempts(Path(exempt_path).read_text())
    except FileNotFoundError:
        exempts, problems = {}, []
    for p in problems:
        print(f'mutants_gate: {exempt_path}:{p}', file=sys.stderr)
    shifted = sorted(k for k in exempts if k.startswith(prefix) and k not in listed)
    for key in shifted:
        print(f'mutants_gate: {exempt_path}: {key} is exempted but no mutant is on that line',
              file=sys.stderr)
    if problems or shifted:
        return 1
    print(f'==> mutation exemptions: {len(exempts)} in {exempt_path}, none on a line without a mutant')
    return 0


def write_findings(path, findings):
    """The `--findings` file: what the gate refused, for helpers/mutation_issue.py."""
    if path:
        Path(path).write_text(json.dumps(findings, indent=1) + '\n')


def main(argv):
    if '--selftest' in argv[1:]:
        return selftest()
    diff_only = '--diff' in argv[1:]
    args = [a for a in argv[1:] if a != '--diff']
    want_shards = None
    prefix = ''
    findings_path = None
    if '--findings' in args:
        i = args.index('--findings')
        try:
            findings_path = args[i + 1]
        except IndexError:
            print('mutants_gate: --findings wants a file', file=sys.stderr)
            return 2
        del args[i:i + 2]
    if '--prefix' in args:
        i = args.index('--prefix')
        try:
            prefix = args[i + 1]
        except IndexError:
            print('mutants_gate: --prefix wants a directory', file=sys.stderr)
            return 2
        del args[i:i + 2]
    if '--listed' in args:
        i = args.index('--listed')
        rest = args[:i] + args[i + 2:]
        if len(args) < i + 2 or len(rest) != 1 or diff_only or findings_path:
            print('mutants_gate: want [--prefix DIR/] --listed LIST.json <exempts-file>', file=sys.stderr)
            return 2
        return judge_listed(args[i + 1], rest[0], prefix)
    if '--shards' in args:
        i = args.index('--shards')
        try:
            want_shards = int(args[i + 1])
        except (IndexError, ValueError):
            print('mutants_gate: --shards wants a number', file=sys.stderr)
            return 2
        del args[i:i + 2]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    out_dir, exempt_path = args[0], (args[1] if len(args) > 1 else None)
    exempts, problems = {}, []
    if exempt_path:
        try:
            exempts, problems = parse_exempts(open(exempt_path).read())
        except FileNotFoundError:
            problems = []
    findings = {'refused': [], 'stale': [], 'malformed': [f'{exempt_path}:{p}' for p in problems],
                'error': None}
    for p in problems:
        print(f'mutants_gate: {exempt_path}:{p}', file=sys.stderr)
    try:
        live = survivors(out_dir)
    except FileNotFoundError as e:
        print(f'mutants_gate: {e}', file=sys.stderr)
        findings['error'] = str(e)
        write_findings(findings_path, findings)
        return 1
    bad = bool(problems)
    if want_shards is not None:
        found = len(outcome_files(out_dir))
        if found != want_shards:
            message = f'{found} of {want_shards} shards left an outcomes.json'
            print(f'mutants_gate: {message}', file=sys.stderr)
            findings['error'] = message
            write_findings(findings_path, findings)
            return 1
    used = set()
    refused = []
    for f, line, desc, verdict in live:
        key = f'{f}:{line}'
        if key in exempts:
            print(f'==> mutant exempted: {key}: {desc} ({exempts[key]})')
            used.add(key)
        else:
            print(f'mutants_gate: {verdict} {key}: {desc}', file=sys.stderr)
            refused.append((verdict, key, desc))
            bad = True
    write_summary(refused)
    findings['refused'] = [{'verdict': v, 'where': k, 'mutant': d} for v, k, d in refused]
    for key in ([] if diff_only else sorted(k for k in set(exempts) - used if k.startswith(prefix))):
        print(f'mutants_gate: {exempt_path}: {key} is exempted but no such survivor exists now',
              file=sys.stderr)
        findings['stale'].append(key)
        bad = True
    write_findings(findings_path, findings)
    if not bad:
        print(f'==> mutation: {len(live)} survivor(s), all exempted with reasons'
              if live else '==> mutation: no survivors')
    return 1 if bad else 0


def selftest():
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def mutant(file, line, name, summary):
        return {'scenario': {'Mutant': {'name': name, 'file': file,
                                        'span': {'start': {'line': line, 'column': 5}}}},
                'summary': summary}

    def run(argv):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(argv)

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'mutants.out'
        out.mkdir()
        (out / 'outcomes.json').write_text(json.dumps({'outcomes': [
            {'scenario': 'Baseline', 'summary': 'Success'},
            mutant('src/lib.rs', 4, 'src/lib.rs:4:5: replace x with 0', 'CaughtMutant'),
            mutant('src/lib.rs', 9, 'src/lib.rs:9:12: replace > with >=', 'MissedMutant'),
        ]}))
        expect('one survivor', survivors(out),
               [('src/lib.rs', 9, 'src/lib.rs:9:12: replace > with >=', 'SURVIVOR')])
        lines, problems = parse_exempts('# c\n\nsrc/lib.rs:9 # equivalent arithmetic\nbad line\n')
        expect('exempt parsed', list(lines), ['src/lib.rs:9'])
        expect('bad line refused', len(problems), 1)

        # Shards: one directory per shard, judged as one run. A survivor in two shards, a timeout,
        # and two survivors on one line, in different shards, that one exempt line covers.
        shards = Path(tmp) / 'shards'
        for k, outcomes in enumerate([
            [mutant('src/a.rs', 3, 'src/a.rs:3:5: replace + with -', 'MissedMutant'),
             mutant('src/a.rs', 7, 'src/a.rs:7:9: replace | with ^', 'MissedMutant')],
            [mutant('src/a.rs', 7, 'src/a.rs:7:2: replace | with ^', 'MissedMutant'),
             mutant('src/b.rs', 5, 'src/b.rs:5:1: replace += with *=', 'Timeout')],
            [mutant('src/b.rs', 8, 'src/b.rs:8:1: replace f with ()', 'CaughtMutant')],
        ]):
            (shards / f'mutants-shard-{k}').mkdir(parents=True)
            (shards / f'mutants-shard-{k}' / 'outcomes.json').write_text(
                json.dumps({'outcomes': [{'scenario': 'Baseline', 'summary': 'Success'}] + outcomes}))
        expect('shards merged', sorted((f, l, v) for f, l, _, v in survivors(shards)),
               [('src/a.rs', 3, 'SURVIVOR'), ('src/a.rs', 7, 'SURVIVOR'),
                ('src/a.rs', 7, 'SURVIVOR'), ('src/b.rs', 5, 'TIMEOUT')])
        exempt = Path(tmp) / 'exempts'
        every = 'src/a.rs:3 # equivalent\nsrc/a.rs:7 # equivalent\nsrc/b.rs:5 # loops forever\n'
        exempt.write_text(every)
        expect('every shard exempted passes', run(['gate', str(shards), str(exempt)]), 0)
        exempt.write_text('src/a.rs:3 # equivalent\nsrc/a.rs:7 # equivalent\n')
        expect('an unexempted timeout fails', run(['gate', str(shards), str(exempt)]), 1)
        exempt.write_text('src/a.rs:7 # equivalent\nsrc/b.rs:5 # loops forever\n')
        expect('an unexempted survivor in one shard fails', run(['gate', str(shards), str(exempt)]), 1)
        exempt.write_text(every + 'src/c.rs:1 # gone\n')
        expect('a stale exemption fails across shards', run(['gate', str(shards), str(exempt)]), 1)
        expect('no outcomes fails', run(['gate', str(Path(tmp) / 'nothing')]), 1)

        # A one-shard run downloads with outcomes.json at the root of the download directory, and
        # a many-shard run with one subdirectory per shard. --shards counts both the same way, and
        # a count that does not match, or no files at all, is an error.
        lone = Path(tmp) / 'lone'
        lone.mkdir()
        (lone / 'outcomes.json').write_text(json.dumps({'outcomes': [
            mutant('src/a.rs', 3, 'src/a.rs:3:5: replace + with -', 'MissedMutant')]}))
        lone_exempt = Path(tmp) / 'lone-exempts'
        lone_exempt.write_text('')
        expect('lone shard: survivor fails', run(['gate', '--shards', '1', str(lone), str(lone_exempt)]), 1)
        lone_exempt.write_text('src/a.rs:3 # equivalent\n')
        expect('lone shard: exempted passes', run(['gate', '--shards', '1', str(lone), str(lone_exempt)]), 0)
        expect('lone shard: wrong count fails', run(['gate', '--shards', '2', str(lone), str(lone_exempt)]), 1)
        (lone / 'outcomes.json').write_text(json.dumps({'outcomes': [
            mutant('src/a.rs', 3, 'src/a.rs:3:5: replace + with -', 'CaughtMutant')]}))
        expect('lone shard: clean passes', run(['gate', '--shards', '1', str(lone)]), 0)
        every3 = Path(tmp) / 'every3'
        every3.write_text(every)
        expect('many shards: counted', run(['gate', '--shards', '3', str(shards), str(every3)]), 0)
        expect('many shards: a missing shard fails', run(['gate', '--shards', '4', str(shards), str(every3)]), 1)
        empty = Path(tmp) / 'empty'
        empty.mkdir()
        expect('zero files fails', run(['gate', '--shards', '1', str(empty)]), 1)
        expect('zero files fails without a count', run(['gate', str(empty)]), 1)
        expect('bad count refused', run(['gate', '--shards', 'x', str(lone)]), 2)

        # A repository of several crates: one exempts file, every entry named from the workspace
        # root. The run of one crate calls stale only the entries under its own prefix.
        exempt.write_text(every.replace('src/', 'a_crate/src/') + 'b_crate/src/lib.rs:2 # that crate\'s run\n')
        (lone / 'outcomes.json').write_text(json.dumps({'outcomes': [
            mutant('a_crate/src/a.rs', 3, 'a_crate/src/a.rs:3:5: replace + with -', 'MissedMutant'),
            mutant('a_crate/src/a.rs', 7, 'a_crate/src/a.rs:7:9: replace | with ^', 'MissedMutant'),
            mutant('a_crate/src/b.rs', 5, 'a_crate/src/b.rs:5:1: replace += with *=', 'Timeout')]}))
        expect('without a prefix another crate\'s entry is stale', run(['gate', str(lone), str(exempt)]), 1)
        expect('with its prefix it is out of reach',
               run(['gate', '--prefix', 'a_crate/', str(lone), str(exempt)]), 0)
        exempt.write_text(every.replace('src/', 'a_crate/src/') + 'a_crate/src/lib.rs:2 # gone\n')
        expect('an entry under the prefix is still stale',
               run(['gate', '--prefix', 'a_crate/', str(lone), str(exempt)]), 1)

        # --diff: a changed-lines run reaches only some mutants, so an exemption it does not reach
        # is not stale there; an unexempted survivor or timeout still fails, and a bad line is
        # still refused.
        exempt.write_text(every + 'src/c.rs:1 # out of this diff\'s reach\n')
        expect('--diff skips the stale check', run(['gate', '--diff', str(shards), str(exempt)]), 0)
        expect('--diff in any position', run(['gate', str(shards), str(exempt), '--diff']), 0)
        exempt.write_text('src/a.rs:3 # equivalent\nsrc/a.rs:7 # equivalent\n')
        expect('--diff still fails a timeout', run(['gate', '--diff', str(shards), str(exempt)]), 1)
        exempt.write_text(every + 'no reason here\n')
        expect('--diff still refuses a bad line', run(['gate', '--diff', str(shards), str(exempt)]), 1)
        expect('--diff with no outcomes fails', run(['gate', '--diff', str(Path(tmp) / 'nothing')]), 1)

        # --listed: judged against `cargo mutants --list --json`, with nothing tested. An entry on a
        # line that holds no mutant has gone stale, as every entry below an inserted line does.
        listed = Path(tmp) / 'listed.json'
        listed.write_text(json.dumps([{'file': f, 'name': 'x', 'span': {'start': {'line': n, 'column': 5}}}
                                      for f, n in (('a/src/a.rs', 3), ('a/src/a.rs', 3), ('a/src/b.rs', 5))]))
        exempt.write_text('a/src/a.rs:3 # equivalent\na/src/b.rs:5 # loops forever\n')
        expect('--listed: every entry is on a mutant', run(['gate', '--listed', str(listed), str(exempt)]), 0)
        exempt.write_text('a/src/a.rs:4 # equivalent\na/src/b.rs:5 # loops forever\n')
        expect('--listed: a shifted entry fails', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        exempt.write_text('a/src/a.rs:5 # the line is in b.rs\n')
        expect('--listed: the file counts too', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        exempt.write_text('b/src/lib.rs:2 # another crate\n')
        expect('--listed: another crate is out of reach',
               run(['gate', '--prefix', 'a/', '--listed', str(listed), str(exempt)]), 0)
        expect('--listed: without a prefix it is stale', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        exempt.write_text('a/src/a.rs:3\n')
        expect('--listed: an entry without a reason fails', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        expect('--listed: no exempts file passes', run(['gate', '--listed', str(listed), str(Path(tmp) / 'none')]), 0)
        exempt.write_text('')
        for label, text in (('empty', ''), ('not JSON', 'x'), ('not a list', '{}'), ('a list without spans', '[{}]')):
            listed.write_text(text)
            expect(f'--listed: {label} is refused', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        listed.write_text('[]')
        expect('--listed: no mutants and no entries passes', run(['gate', '--listed', str(listed), str(exempt)]), 0)
        expect('--listed wants a file', run(['gate', str(exempt), '--listed']), 2)

        # --findings: written on every path, naming what was refused and nothing that passed.
        found = Path(tmp) / 'findings.json'
        exempt.write_text('src/a.rs:7 # equivalent\nsrc/c.rs:1 # gone\nno reason here\n')
        expect('findings: red', run(['gate', '--findings', str(found), str(shards), str(exempt)]), 1)
        got = json.loads(found.read_text())
        expect('findings: refused', sorted((r['verdict'], r['where']) for r in got['refused']),
               [('SURVIVOR', 'src/a.rs:3'), ('TIMEOUT', 'src/b.rs:5')])
        expect('findings: stale', got['stale'], ['src/c.rs:1'])
        expect('findings: malformed', len(got['malformed']), 1)
        expect('findings: no error', got['error'], None)
        exempt.write_text(every)
        expect('findings: green', run(['gate', '--findings', str(found), str(shards), str(exempt)]), 0)
        expect('findings: green is empty', json.loads(found.read_text()),
               {'refused': [], 'stale': [], 'malformed': [], 'error': None})
        expect('findings: a missing shard', run(['gate', '--findings', str(found), '--shards', '4',
                                                 str(shards), str(exempt)]), 1)
        expect('findings: the error is named', 'shards left' in (json.loads(found.read_text())['error'] or ''), True)
        expect('findings wants a file', run(['gate', str(shards), '--findings']), 2)

    # fixtures/mutation/pass and fail: two shards each, the one survivor in pass exempted, and a
    # second, unexempted survivor in fail's other shard.
    fixtures = Path(__file__).resolve().parent.parent / 'fixtures' / 'mutation'
    for case, want in (('pass', 0), ('fail', 1)):
        expect('fixture %s' % case,
               run(['gate', str(fixtures / case), str(fixtures / case / 'mutants-exempts')]), want)
    rows = [('SURVIVOR', f'src/a.rs:{n}', f'replace x{n}') for n in range(5)]
    whole = summary_text(rows)
    expect('every survivor listed', all(f'src/a.rs:{n}' in whole for n in range(5)), True)
    expect('nothing omitted', 'more not listed' in whole, False)
    cut = summary_text(rows, limit=len(whole) - 40)
    expect('omission counted', 'more not listed' in cut and 'names every one' in cut, True)
    expect('clean run writes nothing', summary_text([]), '')
    print('mutants_gate selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
