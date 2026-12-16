#!/usr/bin/env python3
"""A register accessor names its width as the type it moves: `read_u32`, never `read32` or
`read_dword`.

    python3 access_widths.py [--manifest Cargo.toml] [--report] FILE...
    python3 access_widths.py --selftest

The names judged are the ones the crate defines (helpers/rust_names.py says which). A method in a
trait body whose last component is a numeral (`8`, `16`, `32`, `64`) or a width word (`dword`,
`double_word`, `word`, `byte`) moves a value of that width, so it names the type instead:
`read_dword` is `read_u32`, `read_word` is `read_u16`, `read_byte` is `read_u8`. Any function or
method, trait or not, whose whole name is `read` or `write` and a numeral is refused the same way:
`read32` is `read_u32`, `write16` is `write_u16`. A name that already ends in a type (`read_u32`,
`write_u16`, `read_i32`) is never refused, and neither is a name that is no accessor: `read`,
`write`, `read_bytes`, `write_bytes`, `is_64_bit`, `MSI_64_BIT` and `BAR_DECODE_BITS_32` all pass.

A width as a value keeps the specification's word (`dword` is `double_word`), which is why `dword`
is in `[spelled_out]` as well. That check skips it inside a trait body, where this one judges the
name. The lists are `[access_widths]` in helpers/naming_words.toml. There is no baseline: the
ceiling is 0, and every finding fails.

The rule was ruled 2026-12-16 (UTC) for the PCI configuration space crate
(partsfoundry/pci_configuration_space#41). The file's name is provisional; naming an item is the
architect's call.
"""

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rust_names  # noqa: E402

RULE = 'a register accessor names its width as the type it moves'


def hits_of_words(words):
    table = words.get('access_widths', {})
    numerals = {str(n): f'u{n}' for n in table.get('numerals', ())}
    widths = table.get('width_words', {})
    # The longest first, so `double_word` answers before `word`.
    longest = sorted(widths, key=lambda word: len(rust_names.components(word)), reverse=True)

    def named(parts, taken, type_name):
        """The whole name, its last `taken` components replaced by `type_name`."""
        prefix = '_'.join(parts[:-taken])
        return f'{prefix}_{type_name}' if prefix else type_name

    def hits(definition):
        if definition.kind != 'fn':
            return []
        parts = rust_names.components(definition.name)
        if not parts:
            return []
        if len(parts) == 2 and parts[0] in ('read', 'write') and parts[-1] in numerals:
            return [(definition.name, named(parts, 1, numerals[parts[-1]]))]
        if not definition.in_trait:
            return []
        # A name that already carries its type: `read_u32`, `write_i32`.
        if len(parts) > 1 and parts[-2] in ('u', 'i') and parts[-1] in numerals:
            return []
        for word in longest:
            parts_of_word = rust_names.components(word)
            if parts[-len(parts_of_word):] == parts_of_word:
                return [(definition.name, named(parts, len(parts_of_word), widths[word]))]
        if parts[-1] in numerals:
            return [(definition.name, named(parts, 1, numerals[parts[-1]]))]
        return []
    return hits


def phrase(word, instead):
    return f'`{word}` names an accessor\'s width rather than the type it moves: write `{instead}`'


def selftest():
    hits = hits_of_words(rust_names.load_words())
    src = '''
pub struct Registers { pub dword: u32 }
pub trait Port {
    fn read32(&self) -> u32;
    fn write16(&mut self, value: u16);
    fn read8(&self) -> u8;
    fn read_dword(&self) -> u32;
    fn read_double_word(&self) -> u32;
    fn read_word(&self) -> u16;
    fn read_byte(&self) -> u8;
    fn read_u32(&self) -> u32;
    fn write_u16(&mut self, value: u16);
    fn read_u8(&self) -> u8;
    fn read_i32(&self) -> i32;
    fn read(&self) -> u8;
    fn write(&mut self, value: u8);
    fn read_bytes(&mut self, bytes: &mut [u8]);
    fn write_bytes(&mut self, bytes: &[u8]);
}
impl Port for Registers {
    fn read_dword(&self) -> u32 { self.dword }
    fn read16(&self) -> u16 { 0 }
}
impl Registers {
    /// A byte stream, not one byte of a register.
    fn read_byte(&mut self) -> u8 { 0 }
    fn is_64_bit(&self) -> bool { true }
}
pub fn write8(value: u8) {}
pub fn read16(value: u16) {}
pub const MSI_64_BIT: u32 = 1;
pub const BAR_DECODE_BITS_32: u32 = 1;
#[doc(alias = "dword")]
pub fn alias_holder() {}
'''
    found = rust_names.definitions(src)
    bad = rust_names.judge('x.rs', found, hits, phrase)
    names = [line.split(': ')[1] for line in bad]
    want = ['fn read32', 'fn write16', 'fn read8', 'fn read_dword', 'fn read_double_word',
            'fn read_word', 'fn read_byte', 'fn write8', 'fn read16']
    failed = 0
    if names != want:
        failed += 1
        print(f'access_widths selftest: refused {names}, wanted {want}', file=sys.stderr)
    msg = {line.split(': ')[1]: line for line in bad}
    for name, needle in (('fn read_dword', 'write `read_u32`'),
                         ('fn read_double_word', 'write `read_u32`'),
                         ('fn read_word', 'write `read_u16`'),
                         ('fn read_byte', 'write `read_u8`'),
                         ('fn read32', 'write `read_u32`'),
                         ('fn write16', 'write `write_u16`'),
                         ('fn read8', 'write `read_u8`')):
        if needle not in msg.get(name, ''):
            failed += 1
            print(f'access_widths selftest: {name} message lacks {needle!r}: {msg.get(name)}',
                  file=sys.stderr)
    if 'field dword' in msg:
        failed += 1
        print('access_widths selftest: a field is judged by spelled_out, not here', file=sys.stderr)
    if failed:
        return 1
    print('access_widths selftest: ok')
    return 0


if __name__ == '__main__':
    sys.exit(rust_names.run(sys.argv[1:], 'access_widths', RULE, hits_of_words, selftest, phrase))
