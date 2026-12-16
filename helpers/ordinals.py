#!/usr/bin/env python3
"""A name names no position or instance by ordinal: `header`, not `first_word`; `remounted`, not
`second_boot`.

    python3 ordinals.py [--manifest Cargo.toml] [--exempts FILE] [--report] FILE...
    python3 ordinals.py --selftest

Two rules, judged on the names the crate defines (helpers/rust_names.py says which), plus the
package name with `--manifest`:

1. **`first` and `last` are boundaries, not positions.** `first` or `last` immediately before a
   position noun is refused. The position nouns are `[position_nouns]` in
   helpers/naming_words.toml: `word`, `register`, `argument`, `parameter`, `result`, `field`,
   `operand`, and the width compounds `dword`, `double_word` and `double word` (the splitter reads
   the last two as the same two components). A position noun anywhere later in the name is not
   read: `first` before a word that is no position noun is a boundary, so
   `the_first_cell_decodes_each_field` passes.
2. **No ordinal past `first`.** Any component in `[ordinals]` (`second`, `third`, ...) is refused,
   except `second` immediately after `per`, which is a unit (`NANOSECONDS_PER_SECOND`).

No ordinal tells instances of one kind apart, tests and locals included: not `second_region` or
`second_boot`. The replacement names the role (`remounted`, `after_reboot`, `parent`); where no
role exists, `_0` and `_1`. Tests and locals are judged here where `[spelled_out_not_in_tests]`
exempts a test from some spelled-out words: the ordinal ruling includes them, and the sentence
above says so.

Comments, strings and `#[doc(alias)]` strings are never judged. A crate lists a name whose sense
adjacency cannot read in `.github/name-exemptions`, one `<module path>::<NAME> <reason>` per line;
`#` starts a comment line and a blank line is skipped. An entry matches a name whose path (the
file's modules, then the inline modules, then the name) ends with the entry, so `block::first_word`
covers `src/block.rs` and `mod block`; a package or program name has no module path, so its entry
is its bare name (`second_crate`). A name matched by an entry is exempt from this check and no
other, so an entry for a name the rules already allow records the reviewed residue. A reason is
required. An entry that matches no name judged in the run is reported and does not fail. `--exempts
PATH` reads another file, and a missing file exempts nothing.

There is no baseline: the ceiling is 0, and every finding fails. The rules are the naming rules'
ordinal ruling in the operating system project this template serves (design/naming.md there). The
file's name is provisional.
"""

import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rust_names  # noqa: E402

RULE = 'a name names no position or instance by ordinal'
ADVICE = 'name the role or use `_0` and `_1`'
ENTRY = re.compile(r'[A-Za-z0-9_]+(?:::[A-Za-z0-9_]+)*')


def file_modules(path):
    """The module names a file's path gives its definitions: the path below the last `src`
    directory, without `lib`, `main` or `mod` (`src/registers.rs` -> registers,
    `src/registers/control.rs` -> registers, control). A path with no `src` gives its stem."""
    parts = Path(path).with_suffix('').parts
    if 'src' in parts:
        parts = parts[len(parts) - parts[::-1].index('src'):]
    else:
        parts = parts[-1:]
    return tuple(p for p in parts if p not in ('lib', 'main', 'mod'))


def qualified(definition, path):
    """The module path then the name, lower-cased: `('block', 'first_word')` for `block::FIRST_WORD`.
    A manifest is no source module, so a package or program name has no module path."""
    if definition.kind in ('package', 'program') or not path:
        modules = tuple(definition.module)
    else:
        modules = file_modules(path) + tuple(definition.module)
    return tuple(c.lower() for c in modules) + (definition.name.lower(),)


def load_exempts(path):
    """`({entry path: reason}, [errors])` from the name-exemptions file; a missing file is empty."""
    entries, errors = {}, []
    if not path or not os.path.exists(path):
        return entries, errors
    for number, line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or not ENTRY.fullmatch(parts[0]) or not parts[1].strip():
            errors.append(f'{path}:{number}: write `<module path>::<NAME> <reason>`; the reason '
                          f'says why the name is allowed')
            continue
        entries[tuple(c.lower() for c in parts[0].split('::'))] = parts[1].strip()
    return entries, errors


def exempt(definition, path, entries, used):
    """Whether an entry matches `definition`; every matching entry is marked used."""
    where = qualified(definition, path)
    hit = False
    for entry in entries:
        if len(entry) <= len(where) and where[-len(entry):] == entry:
            used.add(entry)
            hit = True
    return hit


def judge(path, found, hits, entries=None, used=None):
    """Failure lines for the definitions in `found` that `hits` refuses and no entry exempts."""
    bad = []
    for d in found:
        if entries and exempt(d, path, entries, used):
            continue
        bad += rust_names.judge(path, [d], hits, phrase)
    return bad


def hits_of_words(words):
    table = words.get('position_nouns', {})
    nouns = []
    for word in list(table.get('words', ())) + list(table.get('compounds', ())):
        parts = tuple(rust_names.components(word))
        if parts and parts not in nouns:
            nouns.append(parts)
    ordinals = set(words.get('ordinals', {}).get('words', ()))

    def hits(definition):
        parts = rust_names.components(definition.name)
        out = []
        for k, part in enumerate(parts):
            if part in ('first', 'last'):
                for noun in nouns:
                    if tuple(parts[k + 1:k + 1 + len(noun)]) == noun:
                        said = (part, f'names a position before `{" ".join(noun)}`: {ADVICE}')
                        if said not in out:
                            out.append(said)
                        break
            if part in ordinals:
                if part == 'second' and k and parts[k - 1] == 'per':
                    continue
                said = (part, f'is an ordinal past `first`: {ADVICE}')
                if said not in out:
                    out.append(said)
        return out
    return hits


def phrase(word, instead):
    return f'`{word}` {instead}'


def selftest():
    import contextlib
    import io
    import tempfile
    words = rust_names.load_words()
    hits = hits_of_words(words)
    src = '''
pub fn first_word() {}
pub fn last_register() {}
pub fn first_dword() {}
pub fn first_double_word() {}
pub fn second_boot() {}
pub fn third_byte() {}
pub struct FifthSlotOnly;
pub const FIRST_ARGUMENT: u8 = 0;
#[test]
fn second_at() {}
pub const NANOSECONDS_PER_SECOND: u64 = 1;
pub fn split_once() {}
pub fn is_power_of_two() -> bool { true }
pub fn first_in_first_out() {}
pub fn first() {}
pub fn last() {}
#[doc(alias = "first dword")]
pub fn header() {}
// second in a comment
pub fn note() { let s = "second"; }
pub fn the_first_cell_decodes_each_field() {}
pub fn the_last_clock_word_does_not_reach_the_reset_words() {}
pub fn last_word() {}
'''
    found = rust_names.definitions(src)
    bad = judge('x.rs', found, hits, {}, set())
    names = [line.split(': ')[1] for line in bad]
    want = ['fn first_word', 'fn last_register', 'fn first_dword', 'fn first_double_word',
            'fn second_boot', 'fn third_byte', 'struct FifthSlotOnly', 'const FIRST_ARGUMENT',
            'fn second_at', 'fn last_word']
    failed = 0
    if names != want:
        failed += 1
        print(f'ordinals selftest: refused {names}, wanted {want}', file=sys.stderr)
    msg = {line.split(': ')[1]: line for line in bad}
    advice = 'name the role or use `_0` and `_1`'
    for name, needle in (
            ('fn first_word', f'`first` names a position before `word`: {advice}'),
            ('fn last_register', f'`last` names a position before `register`: {advice}'),
            ('fn first_dword', f'`first` names a position before `dword`: {advice}'),
            ('fn first_double_word', f'`first` names a position before `double word`: {advice}'),
            ('const FIRST_ARGUMENT', f'`first` names a position before `argument`: {advice}'),
            ('fn last_word', f'`last` names a position before `word`: {advice}'),
            ('fn second_boot', f'`second` is an ordinal past `first`: {advice}'),
            ('fn second_at', f'`second` is an ordinal past `first`: {advice}')):
        if needle not in msg.get(name, ''):
            failed += 1
            print(f'ordinals selftest: {name} message lacks {needle!r}: {msg.get(name)}',
                  file=sys.stderr)
    # Without `register` in [position_nouns], last_register passes: the table is what reads.
    without = {**words, 'position_nouns': {
        'words': [w for w in words['position_nouns']['words'] if w != 'register'],
        'compounds': words['position_nouns']['compounds']}}
    if rust_names.judge(
            'x.rs', rust_names.definitions('pub fn last_register() {}'),
            hits_of_words(without), phrase):
        failed += 1
        print('ordinals selftest: without `register` in [position_nouns] the name must pass',
              file=sys.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'lib.rs')
        Path(path).write_text(
            'pub mod block {\n'
            '    pub fn second_boot() {}\n'
            '    pub fn first_word() {}\n'
            '    pub fn the_first_cell_decodes_each_field() {}\n'
            '}\n', encoding='utf-8')
        good = os.path.join(tmp, 'name-exemptions')
        Path(good).write_text(
            '# reviewed residue\n'
            'block::second_boot the boot after a reset\n'
            'block::first_word the first word of the block\n'
            'block::the_first_cell_decodes_each_field the cell decodes each field\n'
            'other::third_byte another module\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run([path, '--exempts', good])
        if code != 0:
            failed += 1
            print(f'ordinals selftest: exempted names exited {code}: {err.getvalue()}',
                  file=sys.stderr)
        if 'other::third_byte' not in err.getvalue() or 'matches no name' not in err.getvalue():
            failed += 1
            print(f'ordinals selftest: an entry matching no name must be reported: {err.getvalue()}',
                  file=sys.stderr)
        if 'the_first_cell_decodes_each_field' in err.getvalue():
            failed += 1
            print('ordinals selftest: an entry for an allowed residue name is matched, not unused',
                  file=sys.stderr)
        badpath = os.path.join(tmp, 'refused.rs')
        Path(badpath).write_text('pub fn first_word() {}\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            report_code = run([badpath, '--report'])
        if report_code != 0 or 'fn first_word' not in out.getvalue() or \
                'refused (ceiling 0)' not in out.getvalue():
            failed += 1
            print(f'ordinals selftest: --report exited {report_code}: {out.getvalue()}',
                  file=sys.stderr)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            plain_code = run([badpath, '--exempts', os.path.join(tmp, 'none')])
        if plain_code != 1 or 'fn first_word' not in err.getvalue():
            failed += 1
            print(f'ordinals selftest: a refused name exited {plain_code}: {err.getvalue()}',
                  file=sys.stderr)
        broken = os.path.join(tmp, 'broken-exemptions')
        Path(broken).write_text('block::second_boot\n', encoding='utf-8')
        entries, errors = load_exempts(broken)
        if entries or not errors:
            failed += 1
            print('ordinals selftest: an exemption with no reason must be an error', file=sys.stderr)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            broken_code = run([path, '--exempts', broken])
        if broken_code != 2:
            failed += 1
            print(f'ordinals selftest: a broken exemptions file exited {broken_code}, not 2',
                  file=sys.stderr)
        if load_exempts(os.path.join(tmp, 'none')) != ({}, []):
            failed += 1
            print('ordinals selftest: a missing exemptions file exempts nothing', file=sys.stderr)
        manifest = os.path.join(tmp, 'Cargo.toml')
        Path(manifest).write_text('[package]\nname = "second_crate"\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            manifest_code = run(['--manifest', manifest, '--exempts', os.path.join(tmp, 'none')])
        if manifest_code != 1 or 'package second_crate' not in err.getvalue():
            failed += 1
            print(f'ordinals selftest: --manifest exited {manifest_code}: {err.getvalue()}',
                  file=sys.stderr)
        pkg = os.path.join(tmp, 'package-exemptions')
        Path(pkg).write_text('second_crate the fixture names it\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            pkg_code = run(['--manifest', manifest, '--exempts', pkg])
        if pkg_code != 0 or 'matches no name' in err.getvalue():
            failed += 1
            print(f'ordinals selftest: a bare package exemption exited {pkg_code}: '
                  f'{err.getvalue()}', file=sys.stderr)
        Path(pkg).write_text('cargo::second_crate the fixture names it\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cargo_code = run(['--manifest', manifest, '--exempts', pkg])
        if cargo_code != 1 or 'matches no name' not in err.getvalue():
            failed += 1
            print(f'ordinals selftest: a `cargo::` package exemption exited {cargo_code}: '
                  f'{err.getvalue()}', file=sys.stderr)
        Path(manifest).write_text('[package]\nname = "example_crate"\n', encoding='utf-8')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            good_code = run(['--manifest', manifest, '--exempts', os.path.join(tmp, 'none')])
        if good_code != 0:
            failed += 1
            print(f'ordinals selftest: a clean package name exited {good_code}: {err.getvalue()}',
                  file=sys.stderr)
    if failed:
        return 1
    print('ordinals selftest: ok')
    return 0


def run(argv):
    import argparse
    parser = argparse.ArgumentParser(prog='ordinals.py')
    parser.add_argument('files', nargs='*')
    parser.add_argument('--manifest', help="the crate's Cargo.toml, whose package name is judged too")
    parser.add_argument('--exempts', default='.github/name-exemptions',
                        help='per-name exemptions for this check (default .github/name-exemptions)')
    parser.add_argument('--words', default=str(rust_names.WORDS),
                        help='the word list (default: beside this file)')
    parser.add_argument('--report', action='store_true',
                        help='print the findings and exit 0')
    parser.add_argument('--selftest', action='store_true')
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    words = rust_names.load_words(args.words)
    hits = hits_of_words(words)
    entries, errors = load_exempts(args.exempts)
    for error in errors:
        print('ordinals: ' + error, file=sys.stderr)
    if errors:
        return 2
    used = set()
    bad = []
    judged = 0
    if args.manifest:
        bad += judge(args.manifest, rust_names.manifest_definitions(args.manifest), hits,
                     entries, used)
    for path in args.files:
        if not path.endswith('.rs'):
            continue
        found = rust_names.file_definitions(path, Path(path).read_text(encoding='utf-8',
                                                                       errors='replace'))
        judged += len(found)
        bad += judge(path, found, hits, entries, used)
    for entry in sorted(entries):
        if entry not in used:
            print(f'ordinals: note: {args.exempts} entry `{"::".join(entry)}` matches no name in '
                  f'the files judged here', file=sys.stderr)
    for line in bad:
        print(line, file=sys.stdout if args.report else sys.stderr)
    if args.report or len(bad) <= rust_names.CEILING:
        print(f'ordinals: {judged} names judged, {len(bad)} refused (ceiling {rust_names.CEILING})')
        return 0
    print(f'\nordinals: {len(bad)} names break the rule that {RULE}, over the ceiling of '
          f'{rust_names.CEILING}.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
