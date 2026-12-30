#!/usr/bin/env python3
"""List every name a client can write, from a crate's rustdoc JSON.

Name: provisional, minted 2026-12-15 (UTC) by lane/300-census.

    python3 name_census_json.py census --manifest Cargo.toml --target-dir DIR --out NAMES
    python3 name_census_json.py census --manifest Cargo.toml --artifact FILE --out NAMES
    python3 name_census_json.py --selftest [--require-live]

**Why this file exists.** A release refuses an unratified public name
(`partsfoundry/crate-workflows#300`), so it must first know which names it would make public. The
census is rustdoc's JSON, `cargo +nightly rustdoc --lib --all-features -- -Zunstable-options
--output-format json`, taken with neither `--document-private-items` nor
`--document-hidden-items`. The artifact is the only reader of visibility in this change: a private
module's item, a `pub(crate)` item and a `#[doc(hidden)]` item are absent from it, and this walk
adds no lexer beside it.

**Granularity.** Every client-nameable name is listed, not only top-level items: a public field,
an enum variant, a trait's required and provided items, and an inherent impl's public associated
functions, constants and types. A method of `impl Trait for Type` is skipped, because the trait owns
that name. The crate's own name is the first row, kind `crate`, or `program` when the only target
is a `[[bin]]`, which is why an empty NAMES file is never legitimate.

**The output shape**, one row a line:

    <repo-relative file>:<line>\\t<kind>\\t<path>

`kind` is `crate`, `program` or `item`. `path` is the name a client writes,
`capability_table::CapabilityTable::get`. A plain `pub use inner::Thing;` takes the definition's
span, a renamed re-export takes the `use` line, and a glob re-export is expanded to the module's
public names. Another crate's re-export is skipped: its names are that crate's contract.

**Refusals, all exit 2.** A missing or malformed artifact, a `format_version` this reader does not
know (`FORMAT_VERSION` below), an artifact whose root names another crate, and an artifact holding
no name beyond the crate's own all stop the run. None of them may pass silently: a rustdoc format
change must never turn the census into an empty set.

**No network.** The one command this module runs is the rustdoc build above; the manifest is read
with `tomllib`, and `--artifact` skips the build entirely, which is how the selftest reads a written
artifact without cargo.

**Provisional names.** `name_census_json` (this module), `name-census:` (the prefix of every
message) and `NAMES` (the output file) are minted here and are not ratified; the report of the pull
request that adds them names all three for the naming pass.
"""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

LABEL = 'name-census'   # provisional: the prefix of every line this module prints

# The rustdoc format this reader was written against (nightly 2026-12-30, rustc
# 1.103.0-nightly 86e1353db 2026-12-29). An unknown version is a stop, not an empty census: the
# walk below would silently drop every item it does not recognize.
FORMAT_VERSION = 62

# What an item's `inner` holds, by the key the artifact uses.
_DATA = ('struct', 'union', 'enum')
_HIDDEN = re.compile(r'doc\s*\(\s*hidden\s*\)')


class Broken(Exception):
    """The census cannot be read: no artifact, a malformed one, or one holding no name."""


# ---- the crate a manifest names ---------------------------------------------------------------

def crate_of(manifest):
    """`{name, file, kind}`: the package name and the file holding its `//!` header."""
    try:
        with open(manifest, 'rb') as handle:
            data = tomllib.load(handle)
    except OSError as error:
        raise Broken(f'`{manifest}` cannot be read, so nothing was judged; {error.strerror}.')
    except tomllib.TOMLDecodeError as error:
        raise Broken(f'`{manifest}` is not TOML, so nothing was judged; {error}.')
    package = data.get('package')
    if not package or 'name' not in package:
        raise Broken(f'`{manifest}` names no package, so nothing was judged.')
    directory = os.path.dirname(manifest)
    lib = data.get('lib', {}).get('path', 'src/lib.rs')
    for relative, kind in ((lib, 'crate'), ('src/main.rs', 'program')):
        path = os.path.join(directory, relative) if directory else relative
        if os.path.isfile(path):
            return {'name': package['name'], 'file': relative, 'kind': kind}
    raise Broken(f'`{manifest}` has neither `{lib}` nor `src/main.rs`, so nothing was judged.')


def prefix_of(manifest):
    """The crate's directory under its workspace's, from `crate_info.py prefix`, or ''."""
    try:
        import crate_info
        return crate_info.prefix(manifest)
    except Exception:
        return ''


# ---- the walk ---------------------------------------------------------------------------------

def hidden(item):
    """True when the artifact marks this item `#[doc(hidden)]`.

    The format carries an attribute as a string or as a structured object depending on the
    attribute, so both shapes are read as text.
    """
    for attr in item.get('attrs', []):
        text = attr if isinstance(attr, str) else json.dumps(attr)
        if _HIDDEN.search(text):
            return True
    return False


def line_of(item):
    """The line the item's span begins on, or 0 when it has none."""
    begin = (item.get('span') or {}).get('begin') or [0, 0]
    return begin[0]


def file_of(item, prefix):
    """The repository-relative file the span names, or None."""
    name = (item.get('span') or {}).get('filename')
    return prefix + name if name else None


def field_ids(data):
    """The named field ids of a struct, a union or one variant.

    A struct's `kind` is an object holding `plain` or `tuple`; a variant's `kind` is the word and
    its `fields` sit beside it.
    """
    kind = data.get('kind')
    if isinstance(kind, dict):
        for shape in ('plain', 'struct'):
            if shape in kind:
                return list(kind[shape].get('fields', []))
        return []      # a tuple field has no name and is not a name
    if kind == 'plain':
        return list(data.get('fields', []))
    if kind is None and 'fields' in data:
        return list(data['fields'])     # a union lists its fields without a `kind`
    return []


class Census:
    """Walk one artifact from its root module, collecting the names a client can write."""

    def __init__(self, document, crate, prefix=''):
        self.index = {str(key): value for key, value in document['index'].items()}
        self.root = str(document['root'])
        self.crate = crate
        self.prefix = prefix
        self.rows = []
        self.seen = set()

    def item(self, item_id):
        return self.index.get(str(item_id))

    def emit(self, item, path, at=None):
        """Add one row, from `at` (a re-export) or from the item's own span."""
        where = at or item
        file = file_of(where, self.prefix)
        line = line_of(where)
        if not file or not line:
            raise Broken(f'`{path}` is client-nameable in {self.crate["name"]} and the artifact '
                         f'gives it no span, so the record cannot be located.')
        if path in self.seen:
            return
        self.seen.add(path)
        self.rows.append({'file': file, 'line': line, 'kind': 'item', 'path': path})

    def visit(self, item_id, parent, allow_restricted=False):
        """Visit one item under `parent`, emitting it and its members when it is nameable."""
        item = self.item(item_id)
        if item is None or hidden(item):
            return
        if not allow_restricted and item.get('visibility') != 'public':
            return
        inner = item['inner']
        kind = next(iter(inner))
        name = item.get('name')
        if kind == 'use':
            self.reexport(item, parent)
            return
        if not name:
            return
        path = f'{parent}::{name}'
        if kind == 'module':
            self.emit(item, path)
            self.module(item_id, path)
            return
        if kind in _DATA:
            self.emit(item, path)
            self.members(item, path, kind)
            return
        if kind == 'trait':
            self.emit(item, path)
            self.trait_items(item, path)
            return
        self.emit(item, path)

    def module(self, module_id, path):
        """Visit a module's children, which the artifact lists whether public or not."""
        item = self.item(module_id)
        for child in item['inner']['module'].get('items', []):
            self.visit(child, path)

    def members(self, item, path, kind):
        """A type's public fields, an enum's variants, and an inherent impl's public items."""
        data = item['inner'][kind]
        if kind == 'enum':
            for variant_id in data.get('variants', []):
                variant = self.item(variant_id)
                if variant is None or hidden(variant) or not variant.get('name'):
                    continue
                where = f'{path}::{variant["name"]}'
                self.emit(variant, where)
                for field_id in field_ids(variant['inner'].get('variant', {})):
                    self.field(field_id, where, default_public=True)
        for field_id in field_ids(data):
            self.field(field_id, path)
        for impl_id in data.get('impls', []):
            self.inherent(impl_id, path)

    def field(self, field_id, path, default_public=False):
        """A public field, which the artifact lists by id.

        A struct's field says `public`; a variant's field says `default`, public by virtue of the
        variant, so the caller that reads a variant asks for that spelling.
        """
        field = self.item(field_id)
        allowed = ('public', 'default') if default_public else ('public',)
        if field is None or field.get('visibility') not in allowed or hidden(field):
            return
        if field.get('name'):
            self.emit(field, f'{path}::{field["name"]}')

    def inherent(self, impl_id, path):
        """An inherent impl's public items; a trait impl's are the trait's names, not these."""
        impl = self.item(impl_id)
        if impl is None or 'impl' not in impl['inner']:
            return
        data = impl['inner']['impl']
        if data.get('trait') is not None or data.get('is_synthetic'):
            return
        for member_id in data.get('items', []):
            member = self.item(member_id)
            if member is None or member.get('visibility') != 'public' or hidden(member):
                continue
            if member.get('name'):
                self.emit(member, f'{path}::{member["name"]}')

    def trait_items(self, item, path):
        """A trait's required and provided items, which belong to its public surface."""
        for member_id in item['inner']['trait'].get('items', []):
            member = self.item(member_id)
            if member is None or hidden(member) or not member.get('name'):
                continue
            self.emit(member, f'{path}::{member["name"]}')

    def reexport(self, item, parent):
        """`pub use`: resolve it, expand a glob, or record a new word at the `use` line."""
        data = item['inner']['use']
        target = self.item(data.get('id')) if data.get('id') is not None else None
        if target is None:
            return      # another crate's name, which is that crate's contract
        if data.get('is_glob'):
            self.module(target['id'], parent)
            return
        name = data.get('name') or target.get('name')
        if not name:
            return
        source = data.get('source') or ''
        if name != source.rsplit('::', 1)[-1]:
            self.emit(item, f'{parent}::{name}')          # a renamed re-export owns its line
            return
        self.visit(target['id'], parent, allow_restricted=True)

    def run(self):
        """The crate's row first, then every item in file and line order."""
        crate = self.crate
        self.rows.append({'file': self.prefix + crate['file'], 'line': 1,
                          'kind': crate['kind'], 'path': crate['name']})
        root = self.item(self.root)
        if root is None or 'module' not in root['inner']:
            raise Broken(f'`{crate["name"]}` has no root module in the artifact, so nothing was '
                         f'judged; the JSON is malformed.')
        if root.get('name') != crate['name']:
            raise Broken(f'`{crate["name"]}` is not the crate in the artifact '
                         f'(`{root.get("name")}`); the artifact is stale or belongs to another '
                         f'crate.')
        self.module(self.root, crate['name'])
        if len(self.rows) == 1:
            raise Broken(f'the artifact for `{crate["name"]}` holds no name beyond the crate\'s '
                         f'own, so nothing was judged; the rustdoc build or its output path is '
                         f'broken.')
        return [self.rows[0]] + sorted(self.rows[1:],
                                       key=lambda row: (row['file'], row['line'], row['path']))


def census_rows(document, crate, prefix=''):
    """The rows of one parsed artifact, or `Broken` when it cannot be read."""
    if not isinstance(document, dict) or not isinstance(document.get('index'), dict) \
            or 'root' not in document:
        raise Broken(f'the artifact for `{crate["name"]}` is not rustdoc JSON, so nothing was '
                     f'judged.')
    version = document.get('format_version')
    if version != FORMAT_VERSION:
        raise Broken(f'the artifact for `{crate["name"]}` is rustdoc format {version}, and this '
                     f'reader knows {FORMAT_VERSION}; the format changed and the walk was not '
                     f'taught it.')
    return Census(document, crate, prefix).run()


# ---- the artifact, built or given --------------------------------------------------------------

def load(path):
    """One parsed artifact from `path`, refusing to read a missing or malformed one."""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError as error:
        raise Broken(f'the artifact at {path} cannot be read, so nothing was judged; '
                     f'{error.strerror}.')
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise Broken(f'the artifact at {path} is not JSON, so nothing was judged; {error}.')


def artifact_path(target_dir, crate):
    """`DIR/doc/<crate>.json`, or the one JSON file rustdoc wrote."""
    doc = os.path.join(target_dir, 'doc')
    wanted = os.path.join(doc, crate['name'].replace('-', '_') + '.json')
    if os.path.isfile(wanted):
        return wanted
    found = sorted(str(path) for path in Path(doc).glob('*.json')) if os.path.isdir(doc) else []
    if len(found) == 1:
        return found[0]
    raise Broken(f'the rustdoc build wrote no artifact at {wanted}, so nothing was judged; the '
                 f'build or its output path is broken.')


def build(manifest, target_dir):
    """Run the one command: rustdoc JSON, every feature on, into `target_dir`."""
    command = ['cargo', '+nightly', 'rustdoc', '--lib', '--all-features',
               '--target-dir', target_dir, '--', '-Zunstable-options', '--output-format', 'json']
    try:
        done = subprocess.run(command, cwd=os.path.dirname(os.path.abspath(manifest)) or None,
                              capture_output=True, text=True)
    except OSError as error:
        raise Broken(f'the rustdoc build could not start, so nothing was judged; {error.strerror}.')
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().split('\n')[-1]
        raise Broken(f'the rustdoc build failed with exit {done.returncode}, so nothing was '
                     f'judged; {tail}')


def census(manifest, target_dir=None, artifact=None):
    """`[{file, line, kind, path}]` for the crate, built unless `artifact` is given."""
    crate = crate_of(manifest)
    if artifact is None:
        if not target_dir:
            raise Broken('no --target-dir was given, so there is nowhere to build the artifact.')
        build(manifest, target_dir)
        artifact = artifact_path(target_dir, crate)
    return census_rows(load(artifact), crate, prefix_of(manifest))


def write(rows, out):
    """Write NAMES, one `<file>:<line>\\t<kind>\\t<path>` a line."""
    text = ''.join(f'{row["file"]}:{row["line"]}\t{row["kind"]}\t{row["path"]}\n' for row in rows)
    try:
        Path(out).write_text(text, encoding='utf-8')
    except OSError as error:
        raise Broken(f'{out} cannot be written, so nothing was recorded; {error.strerror}.')
    return text


# ---- the selftest -----------------------------------------------------------------------------

def _module(name, children, visibility='public', attrs=(), line=1):
    return {'id': 0, 'name': name, 'visibility': visibility, 'attrs': list(attrs),
            'span': {'filename': 'src/lib.rs', 'begin': [line, 1]},
            'inner': {'module': {'items': list(children)}}}


def _item(name, data, inner, visibility='public', attrs=(), file='src/lib.rs', line=1,
          number=0):
    return {'id': number, 'name': name, 'visibility': visibility, 'attrs': list(attrs),
            'span': {'filename': file, 'begin': [line, 1], 'end': [line, 2]},
            'inner': {data: inner}}


def _field(name, number, visibility, file='src/lib.rs', line=1):
    return _item(name, 'struct_field', {}, visibility=visibility, file=file, line=line,
                 number=number)


def _use(source, name, target, number, line, glob=False):
    return _item(None, 'use', {'source': source, 'name': name, 'id': target, 'is_glob': glob},
                 file='src/lib.rs', line=line, number=number)


def _json(items, root=0):
    """A minimal rustdoc document: `{id: item}` with `root` the crate module."""
    index = {}
    for number, item in items:
        item = dict(item)
        item['id'] = number
        index[str(number)] = item
    return {'root': root, 'format_version': FORMAT_VERSION, 'index': index,
            'paths': {}, 'external_crates': {}, 'target': {}}


def _names(rows):
    return [row['path'] for row in rows]


def _fixture():
    """One artifact over every census case: the walk's guards, exercised together."""
    struct_plain = {'kind': {'plain': {'fields': [], 'has_stripped_fields': False}}, 'impls': []}
    private_module = _module('private_module', [10], visibility='default')
    private_child = _item('PrivateModuleStruct', 'struct', dict(struct_plain), number=10, line=8)
    crate_visible = _item('crate_visible', 'function', {}, number=3, line=12,
                          visibility={'restricted': {'parent': 0, 'path': 'crate'}})
    hidden_item = _item('hidden_item', 'function', {}, number=30, line=16,
                        attrs=['#[doc(hidden)]'])
    private_struct = _item('PrivateStruct', 'struct',
                           {'kind': {'plain': {'fields': [21], 'has_stripped_fields': False}},
                            'impls': [22]}, number=20, line=20, visibility='default')
    private_field = _field('visible_field', 21, 'public', line=21)
    private_method = _item('private_method', 'function', {}, number=23, line=26)
    private_impl = _item(None, 'impl',
                         {'trait': None, 'is_synthetic': False, 'items': [23]}, number=22,
                         visibility='default', line=25)
    public_struct = _item('PublicStruct', 'struct',
                          {'kind': {'plain': {'fields': [41, 42], 'has_stripped_fields': True}},
                           'impls': [43]}, number=40, line=32)
    shown_field = _field('public_field', 41, 'public', line=33)
    hidden_field = _field('private_field', 42, 'private', line=34)
    public_method = _item('visible_method', 'function', {}, number=44, line=38)
    own_impl = _item(None, 'impl', {'trait': None, 'is_synthetic': False, 'items': [44]},
                     number=43, visibility='default', line=37)
    trait = _item('PublicTrait', 'trait', {'items': [51, 52]}, number=50, line=42)
    required = _item('required_method', 'function', {}, number=51, line=43, visibility='default')
    provided = _item('provided_method', 'function', {}, number=52, line=45, visibility='default')
    trait_impl_method = _item('rendered', 'function', {}, number=61, line=49, visibility='default')
    trait_impl = _item(None, 'impl',
                       {'trait': {'path': 'Display', 'id': 99}, 'is_synthetic': False,
                        'items': [61]}, number=60, visibility='default', line=48)
    enum = _item('PublicEnum', 'enum', {'variants': [71], 'impls': []}, number=70, line=53)
    variant = _item('Second', 'variant',
                    {'kind': {'struct': {'fields': [72], 'has_stripped_fields': False}},
                     'discriminant': None}, number=71, visibility='default', line=54)
    variant_field = _field('value', 72, 'public', line=54)
    renamed = _item('Renamed', 'struct', dict(struct_plain), number=80, file='src/inner.rs',
                    line=5)
    kept = _item('Kept', 'struct', dict(struct_plain), number=81, file='src/inner.rs', line=9)
    globbed = _item('Globbed', 'struct', dict(struct_plain), number=82, file='src/inner.rs',
                    line=13)
    inner = _module('inner', [80, 81], visibility='default')
    glob_module = _module('glob_module', [82], visibility='default')
    static = _item('PUBLIC_STATIC', 'static',
                   {'type': {}, 'is_mutable': False, 'expr': None, 'is_unsafe': False,
                    'extern_abi': None}, number=95, line=60)
    alias = _item('PublicAlias', 'type_alias', {'type': {}, 'generics': {}}, number=96, line=64)
    union = _item('PublicUnion', 'union',
                  {'fields': [99], 'has_stripped_fields': False, 'impls': []}, number=97, line=68)
    union_field = _field('first', 99, 'public', line=69)
    constant = _item('PUBLIC_CONSTANT', 'constant', {'type': {}, 'const': {}}, number=98, line=72)
    foreign_type = _item('ForeignType', 'extern_type',
                         {'extern_abi': {'C': {'unwind': False}}}, number=100, line=76)
    top = _module('fixture_crate',
                  [2, 3, 30, 20, 40, 50, 70, 90, 91, 92, 93, 94, 95, 96, 97, 98, 100])
    return _json([(0, top), (2, private_module), (10, private_child), (3, crate_visible),
                  (30, hidden_item), (20, private_struct), (21, private_field),
                  (22, private_impl), (23, private_method), (40, public_struct),
                  (41, shown_field), (42, hidden_field), (43, own_impl), (44, public_method),
                  (50, trait), (51, required), (52, provided), (60, trait_impl),
                  (61, trait_impl_method), (70, enum), (71, variant), (72, variant_field),
                  (80, renamed), (81, kept), (82, globbed), (83, inner),
                  (84, glob_module), (95, static), (96, alias), (97, union), (98, constant),
                  (99, union_field), (100, foreign_type),
                  (90, _use('inner::Renamed', 'BetterName', 80, 90, 100)),
                  (91, _use('inner::Kept', 'Kept', 81, 91, 101)),
                  (92, _use('glob_module::*', None, 84, 92, 102, glob=True)),
                  (93, _use('other::Foreign', 'Foreign', 404, 93, 103)),
                  (94, _item('builtins', 'macro', {}, number=94, line=110))])


def selftest(require_live=False):
    """Prove the walk against a written artifact, then against the fixture crate."""
    ok = True
    crate = {'name': 'fixture_crate', 'file': 'src/lib.rs', 'kind': 'crate'}
    document = _fixture()

    def case(label, present=(), absent=(), first_kind=None, artifact=None):
        """One artifact: every present name is printed, every absent one is not."""
        nonlocal ok
        problems = []
        try:
            rows = census_rows(artifact or document, crate)
        except Broken as error:
            print(f'{LABEL}: selftest {label}: refused: {error}')
            return None
        names = _names(rows)
        for name in present:
            if name not in names:
                problems.append(f'missing {name!r}')
        for name in absent:
            if name in names:
                problems.append(f'unexpected {name!r}')
        if len(names) != len(set(names)):
            problems.append('a name is printed twice')
        if first_kind and rows[0]['kind'] != first_kind:
            problems.append(f'first kind {rows[0]["kind"]!r}, wanted {first_kind!r}')
        if problems:
            ok = False
            print(f'{LABEL}: selftest {label}: ' + '; '.join(problems))
            print('\n'.join(names))
        return rows

    case('a public item', present=['fixture_crate::PublicStruct'], first_kind='crate')
    # The five visibility guards. Each name below appears the moment its guard is removed.
    case('a private module item', absent=['fixture_crate::private_module::PrivateModuleStruct'])
    case('a pub(crate) item', absent=['fixture_crate::crate_visible'])
    case('a hidden item', absent=['fixture_crate::hidden_item'])
    case('a field of a private struct', absent=['fixture_crate::PrivateStruct::visible_field'])
    case('a method on a private type', absent=['fixture_crate::PrivateStruct::private_method'])
    case('a public field', present=['fixture_crate::PublicStruct::public_field'],
         absent=['fixture_crate::PublicStruct::private_field'])
    case('an inherent method', present=['fixture_crate::PublicStruct::visible_method'])
    case('a trait impl method', absent=['fixture_crate::PublicStruct::rendered'])
    case('a trait item', present=['fixture_crate::PublicTrait::required_method',
                                  'fixture_crate::PublicTrait::provided_method'])
    case('an enum variant and its field',
         present=['fixture_crate::PublicEnum::Second',
                  'fixture_crate::PublicEnum::Second::value'])
    case('a renamed re-export', present=['fixture_crate::BetterName'],
         absent=['fixture_crate::Renamed'])
    case('a plain re-export', present=['fixture_crate::Kept'])
    case('a glob re-export', present=['fixture_crate::Globbed', 'fixture_crate::Kept'])
    case('a foreign re-export', absent=['fixture_crate::Foreign'])
    case('the other item kinds', present=['fixture_crate::PUBLIC_STATIC',
                                          'fixture_crate::PublicAlias',
                                          'fixture_crate::PublicUnion',
                                          'fixture_crate::PublicUnion::first',
                                          'fixture_crate::PUBLIC_CONSTANT',
                                          'fixture_crate::ForeignType',
                                          'fixture_crate::builtins'])

    # A plain re-export takes the definition's span; a renamed one takes the `use` line.
    rows = census_rows(document, crate)
    by_path = {row['path']: row for row in rows}
    kept = by_path.get('fixture_crate::Kept', {})
    if (kept.get('file'), kept.get('line')) != ('src/inner.rs', 9):
        ok = False
        print(f'{LABEL}: selftest a plain re-export takes the definition span: got {kept}')
    renamed = by_path.get('fixture_crate::BetterName', {})
    if (renamed.get('file'), renamed.get('line')) != ('src/lib.rs', 100):
        ok = False
        print(f'{LABEL}: selftest a renamed re-export takes the use line: got {renamed}')

    # The refusals: an unknown format, an empty census, a foreign crate, malformed JSON.
    for label, broken, want in (
            ('an unknown format', dict(document, format_version=999), 'rustdoc format 999'),
            ('an empty census', _json([(0, _module('fixture_crate', []))]), 'holds no name'),
            ('a foreign crate', _json([(0, _module('other_crate', []))]),
             'not the crate in the artifact'),
            ('not an artifact', {'root': 0, 'index': {}}, 'rustdoc format None')):
        try:
            census_rows(broken, crate)
        except Broken as error:
            if want not in str(error):
                ok = False
                print(f'{LABEL}: selftest {label}: message {error} lacks {want!r}')
        else:
            ok = False
            print(f'{LABEL}: selftest {label}: did not refuse')

    # The real entry point over a written artifact, and its exits.
    with tempfile.TemporaryDirectory() as root:
        Path(root, 'Cargo.toml').write_text(
            '[package]\nname = "fixture_crate"\nversion = "0.1.0"\nedition = "2024"\n',
            encoding='utf-8')
        Path(root, 'src').mkdir()
        Path(root, 'src/lib.rs').write_text('//! A fixture.\n', encoding='utf-8')
        Path(root, 'artifact.json').write_text(json.dumps(document), encoding='utf-8')
        out = Path(root, 'NAMES')
        for label, argv, want_exit in (
                ('census writes NAMES', ['census', '--manifest', 'Cargo.toml',
                                         '--artifact', 'artifact.json', '--out', str(out)], 0),
                ('a missing artifact', ['census', '--manifest', 'Cargo.toml',
                                        '--artifact', 'absent.json', '--out', str(out)], 2),
                ('a malformed artifact', ['census', '--manifest', 'Cargo.toml',
                                          '--artifact', 'Cargo.toml', '--out', str(out)], 2)):
            stream = io.StringIO()
            with contextlib.chdir(root), contextlib.redirect_stdout(stream), \
                    contextlib.redirect_stderr(stream):
                try:
                    code = main(argv)
                except SystemExit as stop:
                    code = stop.code
            if code != want_exit:
                ok = False
                print(f'{LABEL}: selftest {label}: exit {code}, wanted {want_exit}')
        lines = out.read_text(encoding='utf-8').splitlines()
        if not lines or lines[0].split('\t') != ['src/lib.rs:1', 'crate', 'fixture_crate']:
            ok = False
            print(f'{LABEL}: selftest NAMES first line: {lines[:1]}')

    if require_live:
        ok = live() and ok

    if ok:
        print(f'{LABEL}: selftest ok')
        return 0
    return 1


def live():
    """Build `fixtures/name-census` under nightly and assert the names it must and must not print."""
    here = Path(__file__).resolve().parent.parent
    manifest = here / 'fixtures' / 'name-census' / 'Cargo.toml'
    if not manifest.is_file():
        print(f'{LABEL}: selftest live: no fixture at {manifest}')
        return False
    with tempfile.TemporaryDirectory() as target:
        try:
            rows = census(str(manifest), target)
        except Broken as error:
            print(f'{LABEL}: selftest live: refused: {error}')
            return False
    names = _names(rows)
    required = ['name_census_fixture',
                'name_census_fixture::top_level',
                'name_census_fixture::PublicStruct',
                'name_census_fixture::PublicStruct::public_field',
                'name_census_fixture::PublicStruct::visible_method',
                'name_census_fixture::PublicStruct::ASSOCIATED_CONSTANT',
                'name_census_fixture::PublicTrait',
                'name_census_fixture::PublicTrait::Required',
                'name_census_fixture::PublicTrait::required_method',
                'name_census_fixture::PublicTrait::provided_method',
                'name_census_fixture::PublicEnum',
                'name_census_fixture::PublicEnum::First',
                'name_census_fixture::PublicEnum::Second',
                'name_census_fixture::PublicEnum::Second::value',
                'name_census_fixture::BetterName',
                'name_census_fixture::Globbed',
                'name_census_fixture::PUBLIC_STATIC',
                'name_census_fixture::PublicAlias',
                'name_census_fixture::PublicUnion',
                'name_census_fixture::PublicUnion::first',
                'name_census_fixture::public_module::nested',
                'name_census_fixture::BUILTINS',
                'name_census_fixture::feature_item']
    forbidden = ['name_census_fixture::private_module::PrivateModuleStruct',
                 'name_census_fixture::crate_visible',
                 'name_census_fixture::hidden_item',
                 'name_census_fixture::PrivateStruct::visible_field',
                 'name_census_fixture::PrivateStruct::private_method',
                 'name_census_fixture::PublicStruct::private_field',
                 'name_census_fixture::test_only']
    missing = [name for name in required if name not in names]
    extra = [name for name in forbidden if name in names]
    if missing or extra:
        print(f'{LABEL}: selftest live: missing {missing}; unexpected {extra}')
        print('\n'.join(names))
        return False
    print(f'{LABEL}: selftest live ok ({len(names)} names)')
    return True


def main(argv):
    parser = argparse.ArgumentParser(
        prog='name_census_json.py',
        description="List every name a client can write, from a crate's rustdoc JSON.")
    parser.add_argument('--selftest', action='store_true', help='run the cases in this file')
    parser.add_argument('--require-live', action='store_true',
                        help='with --selftest, build fixtures/name-census under nightly')
    modes = parser.add_subparsers(dest='mode')
    command = modes.add_parser('census', help='write NAMES, one name a line')
    command.add_argument('--manifest', required=True, help="the crate's Cargo.toml")
    command.add_argument('--target-dir', help='where to build the rustdoc JSON')
    command.add_argument('--artifact', help='read this JSON instead of building one')
    command.add_argument('--out', required=True, help='the NAMES file to write')
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest(args.require_live)
    try:
        if args.mode == 'census':
            rows = census(args.manifest, args.target_dir, args.artifact)
            write(rows, args.out)
            print(f'{LABEL}: {len(rows)} names, the crate\'s own first.')
            return 0
    except Broken as error:
        print(f'{LABEL}: {error}', file=sys.stderr)
        return 2
    parser.print_usage(sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
