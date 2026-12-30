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

**Fingerprints.** Each row also carries `fingerprint`, a digest of the public declaration the name
stands for (signature, type, generics, constant value, deprecation, attributes and trait
implementations, without documentation comments, private members or item ids), which the
stranger-test release gate compares between the tested commit and the release commit; `write` does
not write it to NAMES.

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
import hashlib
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
_SPAN = re.compile(r'(?:span: )?[^\s,{}\[\]()]*:\d+:\d+: \d+:\d+ \(#\d+\)')
_DROP_ATTR_TEXT = re.compile(r'^#\[\s*(?:allow|warn|deny|forbid|doc|cfg_attr)\b')
_DROP_ATTR_OBJECT = re.compile(r'^#\[\s*(?:doc\b|attr = (?:LintCheck|Inline)\b)')
_DROP_KEYS = frozenset(('id', 'impls', 'items', 'implementations', 'variants',
                        'default_unstable', 'is_synthetic', 'is_crate', 'is_stripped'))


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


def file_of(item):
    """The workspace-relative file the span names, or None."""
    name = (item.get('span') or {}).get('filename')
    return name if name else None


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


# ---- fingerprints -----------------------------------------------------------------------------
# Provisional names: `fingerprint` and the helpers below, until calef's naming pass.

def _attrs(item):
    """The item's attributes with spans masked, dropping attributes that never shape the API."""
    result = []
    for attr in item.get('attrs') or []:
        if isinstance(attr, str):
            text = _SPAN.sub('span', attr)
            if not _DROP_ATTR_TEXT.match(text):
                result.append(text)
        elif isinstance(attr, dict):
            other = attr.get('other')
            if isinstance(other, str):
                if not _DROP_ATTR_OBJECT.match(other):
                    copy = dict(attr)
                    copy['other'] = _SPAN.sub('span', other)
                    result.append(copy)
            else:
                result.append(dict(attr))
        else:
            result.append(attr)
    return result


def _resolved_path(data, index, paths):
    """One resolved path with its item id replaced by a canonical path."""
    if not isinstance(data, dict):
        return _canonical(data, index, paths)
    result = {}
    for key, value in data.items():
        if key == 'id':
            continue
        result[key] = _canonical(value, index, paths)
    if 'id' in data:
        item_id = data.get('id')
        entry = paths.get(str(item_id))
        resolved = None
        if entry and entry.get('path'):
            path = entry['path']
            if entry.get('crate_id') == 0:
                resolved = path[-1]
            else:
                resolved = '::'.join(path)
        else:
            item = index.get(str(item_id))
            if item and item.get('name'):
                resolved = item['name']
        if resolved is not None:
            result['path'] = resolved
    return result


def _fields(ids, index, paths, default=False):
    """Canonical public fields of a struct, union or variant, keeping stripped tuple positions."""
    allowed = ('public', 'default') if default else ('public',)
    result = []
    for field_id in ids or []:
        if field_id is None:
            result.append(None)
            continue
        field = index.get(str(field_id))
        if field is None or field.get('visibility') not in allowed or hidden(field):
            continue
        result.append({'attrs': _attrs(field),
                       'inner': _canonical_inner(field, index, paths)})
    return result


def _kind(value, index, paths, default=False):
    """A struct, union or variant kind, with its fields canonicalized."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if 'plain' in value and isinstance(value['plain'], dict):
            plain = value['plain']
            return {'plain': {'fields': _fields(plain.get('fields'), index, paths, default),
                              'has_stripped_fields': plain.get('has_stripped_fields')}}
        if 'struct' in value and isinstance(value['struct'], dict):
            struct = value['struct']
            return {'struct': {'fields': _fields(struct.get('fields'), index, paths, True),
                               'has_stripped_fields': struct.get('has_stripped_fields')}}
        if 'tuple' in value:
            return {'tuple': _fields(value['tuple'], index, paths, default)}
    return _canonical(value, index, paths)


def _canonical(value, index, paths):
    """A value with item ids, docs, private members and source spelling of paths removed."""
    if isinstance(value, list):
        return [_canonical(entry, index, paths) for entry in value]
    if not isinstance(value, dict):
        return value
    signature = 'inputs' in value and 'output' in value
    result = {}
    for key, entry in value.items():
        if key in _DROP_KEYS:
            continue
        if key == 'fields' and isinstance(entry, list):
            result[key] = _fields(entry, index, paths)
        elif key == 'resolved_path' and isinstance(entry, dict):
            result[key] = _resolved_path(entry, index, paths)
        elif key == 'attrs':
            result[key] = _attrs({'attrs': entry})
        elif key == 'trait' and isinstance(entry, dict) and 'id' in entry:
            result[key] = _resolved_path(entry, index, paths)
        elif key == 'inputs' and signature and isinstance(entry, list):
            kept = []
            for pair in entry:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    kept.append(_canonical(pair[1], index, paths))
                elif isinstance(pair, dict) and 'type' in pair:
                    kept.append(_canonical(pair['type'], index, paths))
                else:
                    kept.append(_canonical(pair, index, paths))
            result[key] = kept
        elif key == 'params' and isinstance(entry, list):
            kept = []
            for param in entry:
                if isinstance(param, dict) and isinstance(param.get('name'), str) \
                        and param['name'].startswith('impl '):
                    param = dict(param, name='impl')
                kept.append(_canonical(param, index, paths))
            result[key] = kept
        else:
            result[key] = _canonical(entry, index, paths)
    return result


def _canonical_inner(item, index, paths):
    """Canonical `inner` of one item, by its kind."""
    inner = item.get('inner') or {}
    if not inner:
        return {}
    kind = next(iter(inner))
    data = inner.get(kind) or {}
    if kind in ('struct', 'union'):
        result = {}
        for key, entry in data.items():
            if key == 'impls':
                continue
            if key == 'kind':
                result[key] = _kind(entry, index, paths)
            elif key == 'fields':
                result[key] = _fields(entry, index, paths)
            else:
                result[key] = _canonical(entry, index, paths)
        return result
    if kind == 'enum':
        return {key: _canonical(entry, index, paths)
                for key, entry in data.items() if key not in ('impls', 'variants')}
    if kind == 'variant':
        result = {}
        for key, entry in data.items():
            if key == 'kind':
                result[key] = _kind(entry, index, paths, True)
            else:
                result[key] = _canonical(entry, index, paths)
        return result
    if kind == 'trait':
        return {key: _canonical(entry, index, paths)
                for key, entry in data.items() if key not in ('items', 'implementations')}
    if kind == 'use':
        return {key: _canonical(entry, index, paths)
                for key, entry in data.items() if key not in ('id', 'source')}
    if kind == 'module':
        return {key: _canonical(entry, index, paths)
                for key, entry in data.items() if key not in ('items', 'is_crate', 'is_stripped')}
    return _canonical({kind: data}, index, paths)


def _trait_impls(item, index, paths):
    """Trait implementations of a type that change its public interface."""
    inner = item.get('inner') or {}
    kind = next(iter(inner), None)
    if kind not in _DATA:
        return []
    data = inner.get(kind) or {}
    entries = []
    for impl_id in data.get('impls') or []:
        impl = index.get(str(impl_id))
        if impl is None:
            continue
        impl_data = (impl.get('inner') or {}).get('impl')
        if not isinstance(impl_data, dict):
            continue
        if impl_data.get('is_synthetic') or impl_data.get('blanket_impl') is not None:
            continue
        trait = impl_data.get('trait')
        if trait is None:
            continue
        assoc = []
        for member_id in impl_data.get('items') or []:
            member = index.get(str(member_id))
            if member is None:
                continue
            member_kind = next(iter(member.get('inner') or {}), None)
            if member_kind in ('assoc_type', 'assoc_const'):
                assoc.append((member.get('name'), _canonical_inner(member, index, paths)))
        assoc.sort(key=lambda pair: (pair[0] or '', json.dumps(pair[1], sort_keys=True)))
        entries.append({
            'trait': _resolved_path(trait, index, paths) if isinstance(trait, dict)
            else _canonical(trait, index, paths),
            'generics': _canonical(impl_data.get('generics'), index, paths),
            'is_unsafe': impl_data.get('is_unsafe'),
            'is_negative': impl_data.get('is_negative'),
            'assoc': assoc,
        })
    entries.sort(key=lambda entry: json.dumps(entry, sort_keys=True, separators=(',', ':')))
    return entries


def fingerprint(item, index, paths, extra=None):
    """SHA-256 of the canonical public declaration of one item."""
    payload = {
        'attrs': _attrs(item),
        'inner': _canonical_inner(item, index, paths),
        'deprecation': _canonical(item.get('deprecation'), index, paths),
    }
    kind = next(iter(item.get('inner') or {}), None)
    if kind in _DATA:
        payload['trait_impls'] = _trait_impls(item, index, paths)
    if extra:
        payload.update(extra)
    text = json.dumps(payload, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Census:
    """Walk one artifact from its root module, collecting the names a client can write."""

    def __init__(self, document, crate, prefix=''):
        self.document = document
        self.index = {str(key): value for key, value in document['index'].items()}
        self.paths = {str(key): value for key, value in (document.get('paths') or {}).items()}
        self.root = str(document['root'])
        self.crate = crate
        self.prefix = prefix
        self.rows = []
        self.seen = {}
        self.foreign_uses = set()
        self.aliases = frozenset()

    def item(self, item_id):
        return self.index.get(str(item_id))

    def emit(self, item, path, at=None, target=None, extra=None):
        """Add one row, from `at` (a re-export) or from the item's own span."""
        where = at or item
        file = file_of(where)
        line = line_of(where)
        if not file or not line:
            raise Broken(f'`{path}` is client-nameable in {self.crate["name"]} and the artifact '
                         f'gives it no span, so the record cannot be located.')
        digest = fingerprint(target or item, self.index, self.paths, extra)
        entry = self.seen.get(path)
        if entry is None:
            row = {'file': file, 'line': line, 'kind': 'item', 'path': path,
                   'fingerprint': digest}
            self.rows.append(row)
            self.seen[path] = (row, {digest})
            return
        row, digests = entry
        digests.add(digest)
        if len(digests) > 1:
            row['fingerprint'] = hashlib.sha256(
                json.dumps(sorted(digests), separators=(',', ':')).encode('utf-8')).hexdigest()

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
        impl_generics = _canonical(data.get('generics'), self.index, self.paths)
        for member_id in data.get('items', []):
            member = self.item(member_id)
            if member is None or member.get('visibility') != 'public' or hidden(member):
                continue
            if member.get('name'):
                self.emit(member, f'{path}::{member["name"]}',
                          extra={'impl_generics': impl_generics})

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
            source = data.get('source')
            self.foreign_uses.add(source if source is not None else '')
            return      # another crate's name, which is that crate's contract
        if data.get('is_glob'):
            self.module(target['id'], parent)
            return
        name = data.get('name') or target.get('name')
        if not name:
            return
        source = data.get('source') or ''
        if name != source.rsplit('::', 1)[-1]:
            target_id = target.get('id')
            pairs = []
            if target_id not in self.aliases:
                scratch = Census(self.document, self.crate, self.prefix)
                scratch.aliases = self.aliases | {target_id}
                scratch.visit(target_id, parent, allow_restricted=True)
                target_prefix = f'{parent}::{target.get("name")}'
                pairs = sorted((row['path'].removeprefix(target_prefix), row['fingerprint'])
                               for row in scratch.rows)
            self.emit(item, f'{parent}::{name}', at=item, extra={'reexported': pairs})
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
        self.rows[0]['fingerprint'] = fingerprint(
            root, self.index, self.paths,
            {'crate_kind': crate['kind'], 'foreign_uses': sorted(self.foreign_uses)})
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

    # Fingerprint cases over written artifacts.
    def fp_rows(document):
        return census_rows(document, crate)

    def fp_by_path(document):
        return {row['path']: row['fingerprint'] for row in fp_rows(document)}

    def doc_of(children, extra=(), paths=None):
        top = _module('fixture_crate', list(children))
        document = _json([(0, top)] + list(extra))
        if paths is not None:
            document['paths'] = paths
        return document

    def compare(label, left, right, same=True, path=None):
        nonlocal ok
        try:
            a = fp_by_path(left)
            b = fp_by_path(right)
        except Broken as error:
            ok = False
            print(f'{LABEL}: selftest fingerprint {label}: refused: {error}')
            return
        if path is not None:
            if path not in a or path not in b:
                ok = False
                print(f'{LABEL}: selftest fingerprint {label}: missing {path}')
                return
            a = {path: a[path]}
            b = {path: b[path]}
        if (a == b) != same:
            ok = False
            print(f'{LABEL}: selftest fingerprint {label}: equal={a == b}, wanted {same}')
            if path is not None:
                print(f'{LABEL}:   left {a.get(path)} right {b.get(path)}')

    def fn(name, number, output='u8', attrs=(), line=2, header=None, generics=None,
           inputs=None):
        out = {'primitive': output} if isinstance(output, str) else output
        data = {'sig': {'inputs': inputs if inputs is not None else [], 'output': out,
                        'is_c_variadic': False},
                'generics': generics or {'params': [], 'where_predicates': []},
                'header': header or {'is_const': False, 'is_unsafe': False, 'is_async': False,
                                     'abi': 'Rust'},
                'has_body': True, 'default_unstable': None}
        return _item(name, 'function', data, attrs=attrs, line=line, number=number)

    def struct(name, number, fields=(), stripped=False, attrs=(), impls=(), line=2,
               kind=None):
        data = {'kind': kind or {'plain': {'fields': list(fields),
                                           'has_stripped_fields': stripped}},
                'generics': {'params': [], 'where_predicates': []},
                'impls': list(impls)}
        return _item(name, 'struct', data, attrs=attrs, line=line, number=number)

    def enum(name, number, attrs=(), impls=(), line=2):
        data = {'generics': {'params': [], 'where_predicates': []},
                'has_stripped_variants': False, 'variants': [], 'impls': list(impls)}
        return _item(name, 'enum', data, attrs=attrs, line=line, number=number)

    def field(name, number, type_name='u8', visibility='public', line=3):
        return _item(name, 'struct_field', {'type': {'primitive': type_name}},
                     visibility=visibility, line=line, number=number)

    def constant(name, number, value='1u8', expr='1', deprecation=None, line=2):
        item = _item(name, 'constant', {'type': {'primitive': 'u8'},
                                        'const': {'expr': expr, 'value': value,
                                                  'is_literal': True}},
                     line=line, number=number)
        item['deprecation'] = deprecation
        return item

    def impl(number, trait=None, items=(), generics=None, is_synthetic=False,
             blanket_impl=None):
        data = {'trait': trait, 'is_synthetic': is_synthetic, 'blanket_impl': blanket_impl,
                'items': list(items),
                'generics': generics or {'params': [], 'where_predicates': []},
                'is_unsafe': False, 'is_negative': False}
        return _item(None, 'impl', data, visibility='default', number=number, line=1)

    def method(name, number, output='u8', line=5):
        return fn(name, number, output=output, line=line)

    # A tuple struct with a stripped tuple field has a fingerprint and does not raise.
    tuple_struct = _item('TupleStruct', 'struct',
                         {'kind': {'tuple': [None, 5]},
                          'generics': {'params': [], 'where_predicates': []}, 'impls': []},
                         number=10, line=2)
    tuple_doc = doc_of([10], [(10, tuple_struct), (5, field('value', 5, 'u8'))])
    if not fp_by_path(tuple_doc).get('fixture_crate::TupleStruct'):
        ok = False
        print(f'{LABEL}: selftest fingerprint a tuple struct with a stripped field: '
              'no fingerprint')

    # A workspace member's span is already relative to the workspace root.
    member_item = fn('member_fn', 10, line=3)
    member_item['span']['filename'] = 'one/src/lib.rs'
    member_rows = census_rows(doc_of([10], [(10, member_item)]), crate, prefix='one')
    member_by_path = {row['path']: row for row in member_rows}
    got = member_by_path.get('fixture_crate::member_fn', {}).get('file')
    if got != 'one/src/lib.rs':
        ok = False
        print(f'{LABEL}: selftest a workspace member item file: got {got!r}, '
              'wanted one/src/lib.rs')

    # Moving a cfg item down two lines leaves its fingerprint equal.
    cfg_a = {'other': '#[attr = CfgTrace([NameValue { name: "feature", '
                      'value: Some("extra"), span: src/lib.rs:141:7: 141:24 (#0) }])]'}
    cfg_b = {'other': '#[attr = CfgTrace([NameValue { name: "feature", '
                      'value: Some("extra"), span: src/lib.rs:143:7: 143:24 (#0) }])]'}
    compare('a moved cfg item',
            doc_of([10], [(10, fn('gated', 10, attrs=[cfg_a], line=10))]),
            doc_of([10], [(10, fn('gated', 10, attrs=[cfg_b], line=12))]),
            same=True, path='fixture_crate::gated')

    # The cfg forms rustdoc writes with spans that have no `span: ` prefix.
    cfg_forms = (
        ('any',
         '#[attr = CfgTrace([Any([NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:1:11: 1:24 (#0) }, NameValue { name: "feature", value: '
         'Some("b"), span: src/lib.rs:1:26: 1:39 (#0) }], src/lib.rs:1:10: 1:40 (#0))])]',
         '#[attr = CfgTrace([Any([NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:3:11: 3:24 (#0) }, NameValue { name: "feature", value: '
         'Some("b"), span: src/lib.rs:3:26: 3:39 (#0) }], src/lib.rs:3:10: 3:40 (#0))])]'),
        ('all',
         '#[attr = CfgTrace([All([NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:4:11: 4:24 (#0) }, NameValue { name: "feature", value: '
         'Some("b"), span: src/lib.rs:4:26: 4:39 (#0) }], src/lib.rs:4:10: 4:40 (#0))])]',
         '#[attr = CfgTrace([All([NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:6:11: 6:24 (#0) }, NameValue { name: "feature", value: '
         'Some("b"), span: src/lib.rs:6:26: 6:39 (#0) }], src/lib.rs:6:10: 6:40 (#0))])]'),
        ('not',
         '#[attr = CfgTrace([Not(NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:7:11: 7:24 (#0) }, src/lib.rs:7:10: 7:25 (#0))])]',
         '#[attr = CfgTrace([Not(NameValue { name: "feature", value: Some("a"), '
         'span: src/lib.rs:9:11: 9:24 (#0) }, src/lib.rs:9:10: 9:25 (#0))])]'),
        ('true',
         '#[attr = CfgTrace([Bool(true, src/lib.rs:10:7: 10:11 (#0))])]',
         '#[attr = CfgTrace([Bool(true, src/lib.rs:12:7: 12:11 (#0))])]'),
    )
    for label, before, after in cfg_forms:
        compare(f'a moved cfg {label} item',
                doc_of([10], [(10, fn('gated', 10, attrs=[{'other': before}], line=10))]),
                doc_of([10], [(10, fn('gated', 10, attrs=[{'other': after}], line=12))]),
                same=True, path='fixture_crate::gated')

    # A function's output type and header change its fingerprint.
    compare('a function output change',
            doc_of([10], [(10, fn('f', 10, output='u8'))]),
            doc_of([10], [(10, fn('f', 10, output='u16'))]),
            same=False, path='fixture_crate::f')
    for label, header in (
            ('const', {'is_const': True, 'is_unsafe': False, 'is_async': False, 'abi': 'Rust'}),
            ('async', {'is_const': False, 'is_unsafe': False, 'is_async': True, 'abi': 'Rust'}),
            ('unsafe', {'is_const': False, 'is_unsafe': True, 'is_async': False, 'abi': 'Rust'})):
        compare(f'a function header change ({label})',
                doc_of([10], [(10, fn('f', 10))]),
                doc_of([10], [(10, fn('f', 10, header=header))]),
                same=False, path='fixture_crate::f')

    # A doc string change leaves the fingerprint equal.
    documented = fn('f', 10)
    documented['docs'] = 'first'
    redocumented = fn('f', 10)
    redocumented['docs'] = 'second'
    compare('a doc string change',
            doc_of([10], [(10, documented)]), doc_of([10], [(10, redocumented)]),
            same=True, path='fixture_crate::f')

    # Adding a private field changes the first one and leaves a later one equal.
    public_field = field('value', 5, 'u8')
    compare('the first private field',
            doc_of([10], [(10, struct('S', 10, fields=[5], stripped=False)), (5, public_field)]),
            doc_of([10], [(10, struct('S', 10, fields=[5], stripped=True)), (5, public_field)]),
            same=False, path='fixture_crate::S')
    compare('a later private field',
            doc_of([10], [(10, struct('S', 10, fields=[5], stripped=True)),
                          (5, public_field),
                          (6, field('hidden', 6, 'u8', visibility='private'))]),
            doc_of([10], [(10, struct('S', 10, fields=[5], stripped=True)), (5, public_field)]),
            same=True, path='fixture_crate::S')

    # A public field's type change changes the fingerprint.
    compare('a public field type change',
            doc_of([10], [(10, struct('S', 10, fields=[5])), (5, field('value', 5, 'u8'))]),
            doc_of([10], [(10, struct('S', 10, fields=[5])), (5, field('value', 5, 'u16'))]),
            same=False, path='fixture_crate::S')

    # Adding #[non_exhaustive] to an enum changes the fingerprint.
    compare('a non_exhaustive enum',
            doc_of([10], [(10, enum('E', 10))]),
            doc_of([10], [(10, enum('E', 10, attrs=['non_exhaustive']))]),
            same=False, path='fixture_crate::E')

    # A constant's value and a #[deprecated] attribute change the fingerprint.
    compare('a constant value change',
            doc_of([10], [(10, constant('C', 10, '1u8', '1'))]),
            doc_of([10], [(10, constant('C', 10, '2u8', '2'))]),
            same=False, path='fixture_crate::C')
    compare('a deprecated item',
            doc_of([10], [(10, constant('C', 10))]),
            doc_of([10], [(10, constant('C', 10, deprecation={'since': None, 'note': None}))]),
            same=False, path='fixture_crate::C')

    # A derive Clone or an impl Default trait impl changes the fingerprint.
    trait_paths = {
        '60': {'crate_id': 1, 'path': ['core', 'clone', 'Clone'], 'kind': 'trait'},
        '61': {'crate_id': 1, 'path': ['core', 'default', 'Default'], 'kind': 'trait'},
        '62': {'crate_id': 1, 'path': ['core', 'marker', 'Copy'], 'kind': 'trait'},
    }
    bare = doc_of([10], [(10, struct('S', 10))], paths=trait_paths)
    compare('a derive Clone impl', bare,
            doc_of([10], [(10, struct('S', 10, impls=[20])),
                          (20, impl(20, trait={'id': 60, 'path': 'Clone'}))],
                   paths=trait_paths),
            same=False, path='fixture_crate::S')
    compare('an impl Default', bare,
            doc_of([10], [(10, struct('S', 10, impls=[21])),
                          (21, impl(21, trait={'id': 61, 'path': 'Default'}))],
                   paths=trait_paths),
            same=False, path='fixture_crate::S')

    # Tightening an inherent impl's generic bound changes its member.
    def bound_doc(trait_id, trait_path):
        bound = {'bound_predicate': {
            'generic_params': [],
            'bounds': [{'trait_bound': {'trait': {'id': trait_id, 'path': trait_path},
                                        'generic_params': [], 'modifier': 'none'}}],
            'type': {'generic': 'T'}}}
        generics = {'params': [{'name': 'T', 'kind': {'type': {}}}],
                    'where_predicates': [bound]}
        return doc_of([10], [(10, struct('S', 10, impls=[20])),
                             (20, impl(20, trait=None, items=[30], generics=generics)),
                             (30, method('m', 30))], paths=trait_paths)
    compare('a tightened inherent impl bound',
            bound_doc(60, 'Clone'), bound_doc(62, 'Copy'),
            same=False, path='fixture_crate::S::m')

    # A renamed re-export's fingerprint follows its target's method signature.
    def renamed_doc(output):
        target = struct('Renamed', 80, impls=[82], line=5)
        target['span'] = {'filename': 'src/inner.rs', 'begin': [5, 1]}
        member = method('visible', 83, output=output, line=6)
        member['span'] = {'filename': 'src/inner.rs', 'begin': [6, 1]}
        return doc_of([90], [(80, target),
                             (82, impl(82, trait=None, items=[83])),
                             (83, member),
                             (90, _use('inner::Renamed', 'BetterName', 80, 90, 100))])
    compare('a renamed re-export target signature',
            renamed_doc('u8'), renamed_doc('u16'),
            same=False, path='fixture_crate::BetterName')

    # Removing a foreign pub use changes the crate row.
    compare('a removed foreign pub use',
            doc_of([10, 93], [(10, fn('f', 10)),
                              (93, _use('other::Foreign', 'Foreign', 404, 93, 103))]),
            doc_of([10], [(10, fn('f', 10))]),
            same=False, path='fixture_crate')

    # Moving a local type between private modules leaves a signature equal.
    def moved_type_doc(module_name):
        out = {'resolved_path': {'id': 70, 'path': f'{module_name}::Thing', 'args': None}}
        paths = {'70': {'crate_id': 0, 'path': ['fixture_crate', module_name, 'Thing'],
                        'kind': 'struct'}}
        return doc_of([10], [(10, fn('f', 10, output=out))], paths=paths)
    compare('a local type moved between private modules',
            moved_type_doc('private_a'), moved_type_doc('private_b'),
            same=True, path='fixture_crate::f')

    # Object-shaped LintCheck, Inline and doc(alias) attributes leave it equal.
    base_fn = doc_of([10], [(10, fn('f', 10))])
    for label, other in (
            ('LintCheck', '#[attr = LintCheck([LintCheck {lint_name_normalized: LintName '
                          '{ tool: None, name: "dead_code" },\\nkind: Allow}])]'),
            ('Inline', '#[attr = Inline(Hint)]'),
            ('doc(alias)', '#[doc(alias = "thing")]')):
        compare(f'an object-shaped {label} attribute', base_fn,
                doc_of([10], [(10, fn('f', 10, attrs=[{'other': other}]))]),
                same=True, path='fixture_crate::f')

    # A module and a function of one name share one row, and changing the function changes it.
    shared_left = doc_of([5, 6], [(5, _module('thing', [], line=2)),
                                  (6, fn('thing', 6, output='u8', line=4))])
    shared_right = doc_of([5, 6], [(5, _module('thing', [], line=2)),
                                   (6, fn('thing', 6, output='u16', line=4))])
    shared_rows = [row for row in fp_rows(shared_left) if row['path'] == 'fixture_crate::thing']
    if len(shared_rows) != 1:
        ok = False
        print(f'{LABEL}: selftest fingerprint a shared module and function name: '
              f'{len(shared_rows)} rows')
    compare('a shared module and function name', shared_left, shared_right,
            same=False, path='fixture_crate::thing')

    # Two spellings of one trait in a bound give equal fingerprints.
    def trait_bound_doc(spelling):
        bound = {'bound_predicate': {
            'generic_params': [],
            'bounds': [{'trait_bound': {'trait': {'id': 70, 'path': spelling},
                                        'generic_params': [], 'modifier': 'none'}}],
            'type': {'generic': 'T'}}}
        generics = {'params': [{'name': 'T', 'kind': {'type': {}}}],
                    'where_predicates': [bound]}
        paths = {'70': {'crate_id': 0, 'path': ['fixture_crate', 'a', 'Trait'], 'kind': 'trait'}}
        return doc_of([10], [(10, fn('f', 10, generics=generics))], paths=paths)
    compare('two spellings of one trait bound',
            trait_bound_doc('a::Trait'), trait_bound_doc('Trait'),
            same=True, path='fixture_crate::f')

    # Splitting an inherent impl block leaves the type's fingerprint equal.
    one_impl = doc_of([10], [(10, struct('S', 10, impls=[20])),
                             (20, impl(20, trait=None, items=[30, 31])),
                             (30, method('m', 30, line=5)),
                             (31, method('n', 31, line=6))])
    two_impls = doc_of([10], [(10, struct('S', 10, impls=[20, 21])),
                              (20, impl(20, trait=None, items=[30])),
                              (30, method('m', 30, line=5)),
                              (21, impl(21, trait=None, items=[31])),
                              (31, method('n', 31, line=6))])
    compare('splitting an inherent impl block', one_impl, two_impls,
            same=True, path='fixture_crate::S')

    # Renaming a parameter and respelling an impl Trait argument leave it equal.
    def param_doc(name):
        return doc_of([10], [(10, fn('f', 10, inputs=[[name, {'primitive': 'u8'}]]))])
    compare('a renamed parameter', param_doc('a'), param_doc('b'),
            same=True, path='fixture_crate::f')

    def impl_trait_doc(param_name, spelling):
        impl_type = {'impl_trait': [{'trait_bound': {
            'trait': {'id': 70, 'path': spelling}, 'generic_params': [], 'modifier': 'none'}}]}
        generics = {'params': [{'name': param_name, 'kind': {'type': {'bounds': []}}}],
                    'where_predicates': []}
        paths = {'70': {'crate_id': 0, 'path': ['fixture_crate', 'a', 'Trait'], 'kind': 'trait'}}
        return doc_of([10], [(10, fn('f', 10, generics=generics,
                                     inputs=[['arg', impl_type]]))], paths=paths)
    compare('respelling the trait of an impl Trait argument',
            impl_trait_doc('impl TraitA', 'a::Trait'),
            impl_trait_doc('impl TraitB', 'Trait'),
            same=True, path='fixture_crate::f')

    # Moving and renaming the private target of a renamed re-export leaves it equal.
    def target_doc(name, source, file, line):
        target = struct(name, 80, line=line)
        target['span'] = {'filename': file, 'begin': [line, 1]}
        return doc_of([90], [(80, target), (90, _use(source, 'BetterName', 80, 90, 100))])
    compare('a moved and renamed private target',
            target_doc('Renamed', 'inner::Renamed', 'src/inner.rs', 5),
            target_doc('Other', 'other::Other', 'src/other.rs', 9),
            same=True, path='fixture_crate::BetterName')

    # pub use crate as prelude gets a fingerprint and does not recurse without end.
    prelude_doc = doc_of([90], [(90, _use('crate', 'prelude', 0, 90, 100))])
    if not fp_by_path(prelude_doc).get('fixture_crate::prelude'):
        ok = False
        print(f'{LABEL}: selftest fingerprint pub use crate as prelude: no fingerprint')

    # Every row of the existing fixture carries a non-empty fingerprint.
    for row in census_rows(document, crate):
        if not row.get('fingerprint'):
            ok = False
            print(f'{LABEL}: selftest fingerprint missing on {row.get("path")}')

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
