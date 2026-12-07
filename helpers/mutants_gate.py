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
The exempt file carries one entry per line, with the reason in words on the same line after a `#`:

    src/lib.rs: replace | with ^ in ControlLines::to_bits # bit 0 and bit 1 never overlap
    src/lib.rs: replace | with ^ in ControlLines::flags (2 mutants) # the flags never overlap

An entry names the file and the mutation as cargo-mutants prints it, past its `file:line:column: `
prefix, and holds no `#`. It is matched on the file and that text, so a line added above the mutant
leaves it in force. cargo-mutants' text ends with the function, so one entry can only cover the same
operator in the same function. Without a count it must match exactly one survivor; with
`(N mutants)` it must match exactly N, and one reason covers the N. A count, not an index naming
which occurrence: an index is an order, and a reason tied to the first occurrence would pass to
another mutant without a word when an edit to the function reorders them, where a count only ever
fails loudly. An entry that matches more survivors than its count is refused, since it would exempt
one nobody gave a reason for, and one that matches fewer is refused as stale, in part or whole.

The old form, `src/lib.rs:571 # <reason>`, is still read: it is matched on the mutant's
`file:line` and covers every mutant on that source line, so a line added above moves the mutant
away from it. Each such entry prints a warning in the job log, and helpers/mutants_exempts_convert.py
rewrites them. A pasted `file:line:column: mutation` is refused with the reason.

An exempt line without a reason is refused, and an entry that matches no survivor is refused too, so
the list can only shrink by a diff that says why.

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
nothing tested: an entry on a line that holds no mutant fails, as does a mutation entry that names
fewer listed mutants than its count, and a malformed one. More listed than its count passes there: the
caught ones are listed too, and the full run counts the survivors. A line entry that has shifted onto another
mutant's line is not seen here; helpers/mutants_exempts_moved.py refuses the pull request that
shifts it.

`--findings FILE` also writes what the gate refused as JSON, for helpers/mutation_issue.py to
list in the crate's issue: `refused` ([{verdict, where, mutant}]), `stale`, `ambiguous` and
`malformed` (the exemption entries refused, each a string), and `error` (why no mutant could be
judged, or null).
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


def mutation_text(file, name):
    """A mutant's name without the `file:line:column: ` that cargo-mutants puts before it."""
    m = re.match(re.escape(file) + r':\d+:\d+: (.+)$', name)
    return m.group(1) if m else name


def mutation_key(file, text):
    """How a mutation entry is named in a message and in the findings file."""
    return f'{file}: {text}'


COUNT = re.compile(r'^(.*?)\s+\((\d+) mutants\)$')


def parse_exempts(text):
    """({file:line: reason}, {(file, mutation): (reason, count)}, problems); every entry needs a reason."""
    lines, mutations, problems = {}, {}, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        m = re.match(r'^(\S+?):\s*(\d+)\s*#\s*(.+)$', line)
        if m:
            lines[f'{m.group(1)}:{m.group(2)}'] = m.group(3).strip()
            continue
        if re.match(r'^\S+?:\d+:\d+:\s', line):
            problems.append(f'{n}: drop the `:line:column` cargo-mutants prints after the file; the entry '
                            f'is `<file>: <mutation> # <reason>`, got {line!r}')
            continue
        # The mutation never starts with a digit (it is `replace ...` or `delete ...`), so a line
        # entry missing its reason is refused above and not read as a mutation here.
        m = re.match(r'^(\S+?):\s+(\D[^#]*?)\s*#\s*(.+)$', line)
        if m:
            mutation, count = m.group(2), 1
            c = COUNT.match(mutation)
            if c:
                mutation, count = c.group(1), int(c.group(2))
                if count < 2:
                    problems.append(f'{n}: a count is 2 or more; drop `({c.group(2)} mutants)`, got {line!r}')
                    continue
            key = (m.group(1), mutation)
            if key in mutations:
                problems.append(f'{n}: {mutation_key(*key)} is listed twice; one entry with '
                                f'`(N mutants)` covers them, got {line!r}')
                continue
            mutations[key] = (m.group(3).strip(), count)
            continue
        problems.append(f'{n}: want `<file>: <mutation> # <reason>`, got {line!r}')
    return lines, mutations, problems


def warn_line_form(exempt_path, lines, prefix=''):
    """A GitHub warning for each entry under `prefix` keyed by its line, which a line added above moves."""
    keys = sorted(k for k in lines if k.startswith(prefix))
    for key in keys:
        print(f'::warning title=mutation exemption keyed by line::{exempt_path}: {key} is keyed by its '
              'line and goes stale when a line is added above it; rewrite it as `<file>: <mutation> '
              '# <reason>`, which `python3 <template checkout>/helpers/mutants_exempts_convert.py '
              '--mutate Cargo.toml .github/mutants-exempts` does')
    return len(keys)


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
        named = {}
        for m in mutants:
            key = (m['file'], mutation_text(m['file'], m['name']))
            named[key] = named.get(key, 0) + 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f'mutants_gate: {list_path} is not a list of mutants: {e!r}', file=sys.stderr)
        return 1
    try:
        exempts, mutations, problems = parse_exempts(Path(exempt_path).read_text())
    except FileNotFoundError:
        exempts, mutations, problems = {}, {}, []
    for p in problems:
        print(f'mutants_gate: {exempt_path}:{p}', file=sys.stderr)
    warn_line_form(exempt_path, exempts, prefix)
    shifted = sorted(k for k in exempts if k.startswith(prefix) and k not in listed)
    for key in shifted:
        print(f'mutants_gate: {exempt_path}: {key} is exempted but no mutant is on that line',
              file=sys.stderr)
    # The list holds every mutant, caught or not, so it can only say an entry names too few: the
    # full run judges how many of them survive.
    unnamed = sorted(k for k, (_, want) in mutations.items()
                     if k[0].startswith(prefix) and named.get(k, 0) < want)
    for key in unnamed:
        count, want = named.get(key, 0), mutations[key][1]
        print(f'mutants_gate: {exempt_path}: {mutation_key(*key)} is exempted but '
              + ('no mutant has that name' if count == 0 else
                 f'{count} mutant(s) have that name and the entry counts {want}'),
              file=sys.stderr)
    if problems or shifted or unnamed:
        return 1
    print(f'==> mutation exemptions: {len(exempts) + len(mutations)} in {exempt_path}, each on a '
          'mutant\'s line or naming its mutants')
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
    exempts, mutations, problems = {}, {}, []
    if exempt_path:
        try:
            exempts, mutations, problems = parse_exempts(open(exempt_path).read())
        except FileNotFoundError:
            problems = []
    findings = {'refused': [], 'stale': [], 'ambiguous': [],
                'malformed': [f'{exempt_path}:{p}' for p in problems], 'error': None}
    for p in problems:
        print(f'mutants_gate: {exempt_path}:{p}', file=sys.stderr)
    warn_line_form(exempt_path, exempts, prefix)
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
    matched = {}
    refused = []
    for f, line, desc, verdict in live:
        key = f'{f}:{line}'
        by_name = (f, mutation_text(f, desc))
        if by_name in mutations:
            print(f'==> mutant exempted: {key}: {desc} ({mutations[by_name][0]})')
            matched[by_name] = matched.get(by_name, 0) + 1
            if key in exempts:
                used.add(key)
        elif key in exempts:
            print(f'==> mutant exempted: {key}: {desc} ({exempts[key]})')
            used.add(key)
        else:
            print(f'mutants_gate: {verdict} {key}: {desc}', file=sys.stderr)
            refused.append((verdict, key, desc))
            bad = True
    write_summary(refused)
    findings['refused'] = [{'verdict': v, 'where': k, 'mutant': d} for v, k, d in refused]
    for by_name in sorted(k for k, n in matched.items() if n > mutations[k][1]):
        key = mutation_key(*by_name)
        print(f'mutants_gate: {exempt_path}: {key} matches {matched[by_name]} survivors and counts '
              f'{mutations[by_name][1]}; a test that catches the rest, or a count that says how many',
              file=sys.stderr)
        findings['ambiguous'].append(key)
        bad = True
    # The changed-lines run reaches only some mutants, so it cannot say an entry names too few.
    short = [] if diff_only else sorted(
        k for k, (_, want) in mutations.items() if 0 < matched.get(k, 0) < want and k[0].startswith(prefix))
    for by_name in short:
        key = mutation_key(*by_name)
        print(f'mutants_gate: {exempt_path}: {key} counts {mutations[by_name][1]} but matches '
              f'{matched[by_name]} survivor(s) now; lower its count', file=sys.stderr)
        findings['stale'].append(key)
        bad = True
    stale = [] if diff_only else sorted(
        [k for k in set(exempts) - used if k.startswith(prefix)]
        + [mutation_key(*k) for k in mutations if k not in matched and k[0].startswith(prefix)])
    for key in stale:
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
        lines, mutations, problems = parse_exempts(
            '# c\n\nsrc/lib.rs:9 # equivalent arithmetic\nbad line\n'
            'src/lib.rs: replace | with ^ in Lines::to_bits # bits never overlap\n'
            'src/lib.rs:12\nsrc/lib.rs: replace | with ^ in f\n')
        expect('exempt parsed', list(lines), ['src/lib.rs:9'])
        expect('mutation parsed', mutations,
               {('src/lib.rs', 'replace | with ^ in Lines::to_bits'): ('bits never overlap', 1)})
        _, counted, problems = parse_exempts(
            'src/a.rs: replace + with - in <impl Add for P>::add (3 mutants) # commutative\n'
            'src/a.rs: replace + with - in f (1 mutants) # one is no count\n'
            'src/a.rs: replace * with / in g # twice\nsrc/a.rs: replace * with / in g (2 mutants) # twice\n'
            'src/a.rs:16:12: replace > with >= in f # pasted with its place\n')
        expect('a count parsed', counted,
               {('src/a.rs', 'replace + with - in <impl Add for P>::add'): ('commutative', 3),
                ('src/a.rs', 'replace * with / in g'): ('twice', 1)})
        expect('a count of one, a second entry for one mutation and a pasted place refused',
               [p.split(':')[0] for p in problems], ['2', '4', '5'])
        expect('bad lines refused, a reason wanted in both forms', len(problems), 3)
        expect('the name loses its place', mutation_text('src/a.rs', 'src/a.rs:571:43: replace | with ^ in f'),
               'replace | with ^ in f')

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

        # A mutation entry is matched on the file and the mutation, so a line added above the mutant
        # (the survivor moving from line 570 to 571) leaves it in force where a line entry goes stale
        # and lets the survivor through. It must match one survivor; two are refused, and none is
        # stale, as for a line entry.
        named = Path(tmp) / 'named'
        named.mkdir()
        by_name = 'src/cdc.rs: replace | with ^ in ControlLines::to_bits # bits 0 and 1 never overlap\n'

        def survive(*mutants_at):
            (named / 'outcomes.json').write_text(json.dumps({'outcomes': [
                mutant('src/cdc.rs', n, f'src/cdc.rs:{n}:43: {what}', 'MissedMutant')
                for n, what in mutants_at] + [
                mutant('src/cdc.rs', 571, 'src/cdc.rs:571:76: replace << with >> in ControlLines::to_bits',
                       'CaughtMutant')]}))

        survive((570, 'replace | with ^ in ControlLines::to_bits'))
        exempt.write_text(by_name)
        expect('by mutation: passes', run(['gate', str(named), str(exempt)]), 0)
        survive((571, 'replace | with ^ in ControlLines::to_bits'))
        expect('by mutation: passes after a line is added above', run(['gate', str(named), str(exempt)]), 0)
        exempt.write_text('src/cdc.rs:570 # bits 0 and 1 never overlap\n')
        expect('by line: fails after a line is added above', run(['gate', str(named), str(exempt)]), 1)
        exempt.write_text(by_name.replace('src/cdc.rs', 'src/other.rs'))
        expect('by mutation: the file counts too', run(['gate', str(named), str(exempt)]), 1)
        exempt.write_text(by_name + 'src/cdc.rs: replace | with & in ControlLines::to_bits # gone\n')
        expect('by mutation: a stale entry fails', run(['gate', str(named), str(exempt)]), 1)
        expect('by mutation: --diff does not call it stale', run(['gate', '--diff', str(named), str(exempt)]), 0)
        exempt.write_text(by_name)
        survive((571, 'replace | with ^ in ControlLines::to_bits'),
                (572, 'replace | with ^ in ControlLines::to_bits'))
        expect('by mutation: two survivors fail', run(['gate', str(named), str(exempt)]), 1)
        expect('by mutation: two survivors fail under --diff', run(['gate', '--diff', str(named), str(exempt)]), 1)
        exempt.write_text('src/cdc.rs:571 # bits 0 and 1 never overlap\nsrc/cdc.rs:572 # and here\n')
        expect('by line: each of the two passes', run(['gate', str(named), str(exempt)]), 0)
        exempt.write_text(by_name)
        expect('findings: ambiguous', run(['gate', '--findings', str(Path(tmp) / 'f.json'), str(named), str(exempt)]), 1)
        expect('findings: ambiguous named', json.loads((Path(tmp) / 'f.json').read_text())['ambiguous'],
               ['src/cdc.rs: replace | with ^ in ControlLines::to_bits'])
        # A count covers that many identical survivors in one function, wherever they move; more
        # survivors than the count fail, and fewer are stale in the full run only.
        counted = 'src/cdc.rs: replace | with ^ in ControlLines::to_bits (2 mutants) # never overlap\n'
        exempt.write_text(counted)
        expect('count: two survivors pass', run(['gate', str(named), str(exempt)]), 0)
        survive((580, 'replace | with ^ in ControlLines::to_bits'),
                (590, 'replace | with ^ in ControlLines::to_bits'))
        expect('count: both moved, still passes', run(['gate', str(named), str(exempt)]), 0)
        survive((580, 'replace | with ^ in ControlLines::to_bits'),
                (590, 'replace | with ^ in ControlLines::to_bits'),
                (600, 'replace | with ^ in ControlLines::to_bits'))
        expect('count: a third survivor fails', run(['gate', str(named), str(exempt)]), 1)
        expect('count: a third survivor fails under --diff', run(['gate', '--diff', str(named), str(exempt)]), 1)
        survive((580, 'replace | with ^ in ControlLines::to_bits'))
        expect('count: one survivor of two is stale', run(['gate', '--findings', str(Path(tmp) / 'f.json'),
                                                           str(named), str(exempt)]), 1)
        expect('count: named stale', json.loads((Path(tmp) / 'f.json').read_text())['stale'],
               ['src/cdc.rs: replace | with ^ in ControlLines::to_bits'])
        expect('count: one survivor of two passes under --diff', run(['gate', '--diff', str(named), str(exempt)]), 0)

        # The line form is still read, with a warning in the log for each entry.
        import contextlib
        import io
        exempt.write_text('src/cdc.rs:580 # never overlap\n')
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(io.StringIO()):
            expect('line form: still passes', main(['gate', str(named), str(exempt)]), 0)
        expect('line form: warned', log.getvalue().count('::warning title=mutation exemption keyed by line::'), 1)
        exempt.write_text(counted)
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(io.StringIO()):
            main(['gate', '--diff', str(named), str(exempt)])
        expect('mutation form: no warning', '::warning' in log.getvalue(), False)

        exempt.write_text(by_name.replace('src/', 'a/src/') + 'b/src/x.rs: replace + with - in g # that crate\n')
        (named / 'outcomes.json').write_text(json.dumps({'outcomes': [
            mutant('a/src/cdc.rs', 9, 'a/src/cdc.rs:9:43: replace | with ^ in ControlLines::to_bits', 'MissedMutant')]}))
        expect('by mutation: another crate is out of reach', run(['gate', '--prefix', 'a/', str(named), str(exempt)]), 0)
        expect('by mutation: without a prefix it is stale', run(['gate', str(named), str(exempt)]), 1)

        # --listed: a mutation entry names exactly one listed mutant.
        listed.write_text(json.dumps([
            {'file': 'a/src/cdc.rs', 'name': f'a/src/cdc.rs:{n}:{c}: {what}', 'span': {'start': {'line': n, 'column': c}}}
            for n, c, what in ((571, 43, 'replace | with ^ in ControlLines::to_bits'),
                               (571, 43, 'replace | with & in ControlLines::to_bits'),
                               (580, 9, 'replace + with - in f'), (581, 9, 'replace + with - in f'))]))
        exempt.write_text('a/src/cdc.rs: replace | with ^ in ControlLines::to_bits # never overlap\n')
        expect('--listed: a mutation entry on one mutant passes', run(['gate', '--listed', str(listed), str(exempt)]), 0)
        exempt.write_text('a/src/cdc.rs: replace | with - in ControlLines::to_bits # no such mutant\n')
        expect('--listed: a mutation entry on no mutant fails', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        exempt.write_text('a/src/cdc.rs: replace + with - in f # two mutants have this name\n')
        expect('--listed: a mutation entry on two mutants passes; the full run counts survivors',
               run(['gate', '--listed', str(listed), str(exempt)]), 0)
        exempt.write_text('a/src/cdc.rs: replace + with - in f (2 mutants) # both listed\n')
        expect('--listed: a count of the listed passes', run(['gate', '--listed', str(listed), str(exempt)]), 0)
        exempt.write_text('a/src/cdc.rs: replace + with - in f (3 mutants) # one too many\n')
        expect('--listed: a count past the listed fails', run(['gate', '--listed', str(listed), str(exempt)]), 1)
        exempt.write_text('b/src/x.rs: replace + with - in g # another crate\n')
        expect('--listed: a mutation entry of another crate is out of reach',
               run(['gate', '--prefix', 'a/', '--listed', str(listed), str(exempt)]), 0)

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
               {'refused': [], 'stale': [], 'ambiguous': [], 'malformed': [], 'error': None})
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
