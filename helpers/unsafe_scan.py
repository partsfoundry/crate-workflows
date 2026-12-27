#!/usr/bin/env python3
"""helpers/unsafe_scan.py [--unsafe-fn-only] CRATE_DIR: refuse a crate whose shipped source contains `unsafe`.

The weekly fuzz job publishes crash inputs where any signed-in GitHub user can read them, so it is
safe only for a crate in which a crash is a panic or a hang and never a memory-safety flaw. This is
the check that holds that line: it exits 1, naming every file and line, when src/**/*.rs has the
keyword `unsafe` (a block, fn, impl, trait, extern block or attribute) outside `#[cfg(test)]` and
`#[cfg(kani)]`.

Why a scan and not `cargo geiger`: geiger is a heavy install on every run, counts dependencies this
rule does not judge, and cannot be proven offline. This scan is the standard library alone and runs
in script/lint against fixtures. It is token-aware: comments (nested block comments too), string,
raw string, byte string and character literals are blanked before the search, so the word in a
comment or a string never counts, while a lifetime is not mistaken for a character literal.

`#![forbid(unsafe_code)]` outside any bracket in every crate root (lib.rs, main.rs, bin/*.rs, and targets
the manifest names), or `unsafe_code = "forbid"` under `[lints.rust]` in Cargo.toml, passes the crate
without a search, since the compiler then refuses any `unsafe` in it. A manifest lint set to `deny`,
`warn` or missing is searched as before. Only that string form in the crate's own Cargo.toml is read:
the table form `{ level = "forbid" }` and a lint inherited with `workspace = true` are searched too.
Fuzz targets and dependencies are out of scope. A cfg other than exactly `cfg(test)` or `cfg(kani)` is
not treated as test code, so the scan errs toward refusing.

A file is skipped when it is declared (`#[cfg(test)] mod tests;`) and no shipped module declares it,
directly or through another shipped module. A file nothing declares counts as shipped, since the
scan may have missed its declaration, and so does a target the manifest names by `path`. Every file
is searched when the source has `path =`, the word `include`, an attribute a macro
fills in, a `mod x;` inside brackets, `mod` followed by anything but a name and `;` or
`{`, or text the scan may split into tokens unlike Rust (`HARD_TO_LEX`), because the scan does not resolve those. A module that another crate's macro writes is not seen.

With `--unsafe-fn-only`, the form helpers/fuzz-weekly.sh runs, the scan also passes a crate whose
every `unsafe` is the head of an `unsafe fn` or lies inside the body of one, as long as no Rust file
under CRATE_DIR/fuzz (its build output aside) contains `unsafe`. Safe code reaches the body of an
`unsafe fn` only through an `unsafe` block, and every block is then inside another `unsafe fn`, so a
fuzz target with no `unsafe` of its own runs safe code alone and a crash it finds is a panic or a
hang. A body that holds `impl`, `macro_rules`, `macro`, `extern` or `$` is not judged and counts
as refused, since an item there can be reached from outside it, and so does an `unsafe fn` inside a
macro call or definition, and an `unsafe` inside a macro call in a body, which may expand to an
item.

Exit codes: 0 clean; 1 `unsafe` found; 2 a mistake in the arguments or no source to read.
"""
import os
import re
import sys
import tomllib

RAW_OR_PLAIN = re.compile(r'(?:[bc]?r(#*)"|[bc]?")')
IDENT = re.compile(r'r#[A-Za-z_]\w*|[A-Za-z_]\w*')
CFG_TEST = re.compile(r'#\s*(!?)\s*\[\s*cfg\s*\(\s*(?:test|kani)\s*\)\s*\]')
MOD_FILE = re.compile(r'\bmod\s+(?:r#)?(\w+)\s*;')
MACRO_HEAD = re.compile(r'!\s*\w*\s*\Z')
UNRESOLVED = re.compile(r'\binclude\b|#\s*!?\s*\[\s*\$|\bpath\s*=')
# A lone carriage return, a byte order mark, a shebang, white space that only Rust or only Python
# counts as such, or a raw string whose prefix may belong to the token before it.
HARD_TO_LEX = re.compile(r'\r(?!\n)|[\x1c-\x1f\x85\xa0\ufeff\u1680\u2000-\u200f\u2028\u2029\u202f\u205f\u3000]|'
                         r'\A\s*#!(?!\[)|(?:["\'#]|[^\x00-\x7f])[bc]?r#*"|cr#*"')
MOD_WORD = re.compile(r'\bmod\b')
MOD_PLAIN = re.compile(r'mod\s+(?:r#)?\w+\s*[;{]')
INNER_ATTRS = re.compile(r'(?:\s|#\s*!\s*\[[^\]]*\])*')
ITEM = re.compile(r'\s*(?:pub\b\s*(?:\([^)]*\))?\s*)?'
                  r'(?:(?:mod|fn|impl|use|struct|enum|const|static|type|trait|unsafe|extern|async)\b'
                  r'|macro_rules\s*!)')
FORBID = re.compile(r'#\s*!\s*\[\s*forbid\s*\(\s*unsafe_code\s*\)\s*\]')
ATTR = re.compile(r'\s*#\s*!?\s*\[')
# `unsafe fn` and `unsafe extern "abi" fn` (the abi string is blanked to spaces).
UNSAFE_FN_HEAD = re.compile(r'unsafe\s+(?:extern\s+)?fn\b')
# Words that, inside an `unsafe fn` body, name an item a safe path could reach from outside it.
LEAKY_IN_BODY = {'impl', 'macro_rules', 'macro', 'extern'}


def blank(src):
    """Return src with comments and literals replaced by spaces; newlines stay, so lines hold."""
    out = list(src)
    n = len(src)

    def wipe(a, b):
        for k in range(a, min(b, n)):
            if out[k] != '\n':
                out[k] = ' '

    i = 0
    while i < n:
        c = src[i]
        prev_ident = i > 0 and (src[i - 1].isalnum() or src[i - 1] == '_')
        if src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            wipe(i, j)
            i = j
        elif src.startswith('/*', i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith('/*', j):
                    depth, j = depth + 1, j + 2
                elif src.startswith('*/', j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            wipe(i, j)
            i = j
        elif (c == '"' or not prev_ident) and (m := RAW_OR_PLAIN.match(src, i)):
            hashes = m.group(1)
            j = m.end()
            if hashes is not None:
                end = src.find('"' + hashes, j)
                j = n if end < 0 else end + 1 + len(hashes)
            else:
                while j < n and src[j] != '"':
                    j += 2 if src[j] == '\\' else 1
                j += 1
            wipe(i, j)
            i = j
        elif c == "'":
            if src.startswith("'\\", i):
                j = src.find("'", i + 3)
                j = n if j < 0 else j + 1
                wipe(i, j)
                i = j
            elif i + 2 < n and src[i + 2] == "'":
                wipe(i, i + 3)
                i += 3
            else:
                i += 1  # a lifetime
        else:
            i += 1
    return ''.join(out)


def skip_balanced(text, i, open_c, close_c):
    depth = 0
    while i < len(text):
        if text[i] == open_c:
            depth += 1
        elif text[i] == close_c:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def depth_at(text, at):
    """How many brackets of any kind are open at a place in blanked text."""
    return sum(text.count(c, 0, at) for c in '([{') - sum(text.count(c, 0, at) for c in ')]}')


def before_attributes(text):
    """The text up to the attributes that end it."""
    while True:
        text = text.rstrip()
        if not text.endswith(']'):
            return text
        depth, i = 0, len(text)
        while i and (depth or i == len(text)):
            i -= 1
            depth += (text[i] == ']') - (text[i] == '[')
        head = text[:i].rstrip()
        head = head[:-1].rstrip() if head.endswith('!') else head
        if not head.endswith('#'):
            return text
        text = head[:-1]


def in_macro(text):
    """Whether the end of the text is inside a macro call or definition, which may drop a cfg."""
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] in ')]}':
            depth += 1
        elif text[i] in '([{':
            if depth:
                depth -= 1
            elif MACRO_HEAD.search(text, max(0, i - 200), i):
                return True
    return False


def drop_test_items(text):
    """Blank every item under #[cfg(test)] or #[cfg(kani)], and a file that opens with the inner form.

    Only a whole item is dropped, one that starts with an item keyword where an item can start. A
    field, variant, match arm, parameter, expression or macro fragment under the attribute stays, so
    nothing after it is hidden.
    """
    out = list(text)
    for m in CFG_TEST.finditer(text):
        i = m.end()
        if m.group(1):
            if not INNER_ATTRS.fullmatch(text, 0, m.start()):
                continue
            end = len(text)
        else:
            before = before_attributes(text[:m.start()])
            if (before and before[-1] not in ';{}') or in_macro(before):
                continue
            while (a := ATTR.match(text, i)):
                i = skip_balanced(text, a.end() - 1, '[', ']')
            if not ITEM.match(text, i):
                continue
            depth, end = 0, None
            while i < len(text) and depth >= 0:
                c = text[i]
                if c in '([':
                    depth += 1
                elif c in ')]}':
                    depth -= 1
                elif c == '{' and depth == 0:
                    end = skip_balanced(text, i, '{', '}')
                    break
                elif c == ';' and depth == 0:
                    end = i + 1
                    break
                i += 1
            if end is None or '$' in text[m.start():end]:
                continue
        for k in range(m.start(), end):
            if out[k] != '\n':
                out[k] = ' '
    return ''.join(out)


def blanked(path):
    return blank(text_of(path))


def text_of(path):
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        return f.read()


def code_of(path):
    return drop_test_items(blanked(path))


def module_files(path, name, roots, every_place=False):
    """Where `mod name;` in path may live; every_place ignores which kind of file path is."""
    parent, base = os.path.split(path)
    own = os.path.join(parent, base[:-len('.rs')])
    if every_place:
        dirs = [parent, own]
    else:
        dirs = [parent if path in roots or base == 'mod.rs' else own]
    return {f for d in dirs for f in (os.path.join(d, f'{name}.rs'), os.path.join(d, name, 'mod.rs'))}


def shipped_files(files, roots):
    """The files to search: all of them, less those only a #[cfg(test)] or #[cfg(kani)] mod reaches.

    A shipped declaration reaches each place its file could be,
    and a test one reaches exactly the place Rust reads.
    """
    declared, edges = set(), {}
    for path in files:
        raw = text_of(path)
        whole = blank(raw)
        if HARD_TO_LEX.search(raw) or UNRESOLVED.search(whole) or any(not MOD_PLAIN.match(whole, m.start())
                                           for m in MOD_WORD.finditer(whole)) \
                or any(depth_at(whole, m.start()) for m in MOD_FILE.finditer(whole)):
            return files
        code = drop_test_items(whole)
        shipped = {m.group(1) for m in MOD_FILE.finditer(code)}
        edges[path] = set()
        for name in shipped:
            edges[path] |= module_files(path, name, roots, every_place=True)
        for m in MOD_FILE.finditer(whole):
            declared |= module_files(path, m.group(1), roots)
    shipped = set()
    todo = [f for f in files if f in roots or f not in declared]
    while todo:
        f = todo.pop()
        if f not in shipped:
            shipped.add(f)
            todo += [g for g in edges[f] if g in edges]
    return [f for f in files if f in shipped]


def find_unsafe(code):
    hits = []
    for m in IDENT.finditer(code):
        if m.group(0) == 'unsafe':
            hits.append(code.count('\n', 0, m.start()) + 1)
    return hits


def roots_of(src):
    roots = [os.path.join(src, n) for n in ('lib.rs', 'main.rs')]
    bindir = os.path.join(src, 'bin')
    if os.path.isdir(bindir):
        for n in sorted(os.listdir(bindir)):
            p = os.path.join(bindir, n)
            roots.append(os.path.join(p, 'main.rs') if os.path.isdir(p) else p)
    return [r for r in roots if r.endswith('.rs') and os.path.isfile(r)]


def manifest_of(crate):
    """The parsed Cargo.toml of crate, or an empty mapping when there is none."""
    manifest = os.path.join(crate, 'Cargo.toml')
    if not os.path.isfile(manifest):
        return {}
    with open(manifest, 'rb') as f:
        return tomllib.load(f)


def manifest_targets(crate, told):
    """The target files `told`, a parsed Cargo.toml, names by `path`, test targets included."""
    tables = [told.get('lib', {})]
    for kind in ('bin', 'example', 'test', 'bench'):
        tables += told.get(kind, [])
    return [os.path.normpath(os.path.join(crate, t['path'])) for t in tables if 'path' in t]


def manifest_forbids_unsafe(told):
    """Whether `told`, a parsed Cargo.toml, sets `unsafe_code = "forbid"` under `[lints.rust]`."""
    lints = told.get('lints')
    rust = lints.get('rust') if isinstance(lints, dict) else None
    return isinstance(rust, dict) and rust.get('unsafe_code') == 'forbid'


def forbids_unsafe(path):
    code = code_of(path)
    return any(not depth_at(code, m.start()) for m in FORBID.finditer(code))


def unsafe_fn_bodies(code):
    """The places of each `unsafe fn` head and the span of each body a safe path cannot enter.

    Returns (heads, spans): the offsets of the `unsafe` that opens an `unsafe fn`, and (start, end)
    of each such body that holds none of LEAKY_IN_BODY and no `$`. A head whose body is not judged
    is left out, and so is one inside a macro call or definition.
    """
    heads, spans = set(), []
    for m in IDENT.finditer(code):
        if m.group(0) != 'unsafe':
            continue
        head = UNSAFE_FN_HEAD.match(code, m.start())
        if not head or in_macro(code[:m.start()]):
            continue
        i, depth = head.end(), 0
        while i < len(code):
            c = code[i]
            if c in '([':
                depth += 1
            elif c in ')]':
                depth -= 1
            elif depth == 0 and c in ';{':
                break
            i += 1
        if i >= len(code):
            continue
        if code[i] == ';':
            heads.add(m.start())
            continue
        end = skip_balanced(code, i, '{', '}')
        body = code[i:end]
        if '$' in body or any(w.group(0) in LEAKY_IN_BODY for w in IDENT.finditer(body)):
            continue
        heads.add(m.start())
        spans.append((i, end))
    return heads, spans


def fuzz_unsafe(crate):
    """Every (path, line) of `unsafe` in the Rust files under crate/fuzz, its build output aside."""
    fuzz = os.path.join(crate, 'fuzz')
    hits = []
    for d, dirs, fs in os.walk(fuzz):
        dirs[:] = sorted(x for x in dirs if not (d == fuzz and x in ('target', 'corpus', 'artifacts', 'seeds')))
        for f in sorted(fs):
            if f.endswith('.rs'):
                path = os.path.join(d, f)
                hits += [(path, line) for line in find_unsafe(blanked(path))]
    return hits


def main(argv):
    unsafe_fn_only = len(argv) == 3 and argv[1] == '--unsafe-fn-only'
    if unsafe_fn_only:
        argv = argv[:1] + argv[2:]
    if len(argv) != 2:
        print('usage: unsafe_scan.py [--unsafe-fn-only] CRATE_DIR', file=sys.stderr)
        return 2
    crate = os.path.normpath(argv[1])
    src = os.path.join(crate, 'src')
    files = sorted(os.path.join(d, f) for d, _, fs in os.walk(src) for f in fs if f.endswith('.rs'))
    if not files:
        print(f'unsafe-scan: no Rust source under {src}, so the crate cannot be judged', file=sys.stderr)
        return 2
    try:
        told = manifest_of(crate)
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f'unsafe-scan: the manifest of {crate} could not be read: {e}', file=sys.stderr)
        return 2
    if manifest_forbids_unsafe(told):
        print('unsafe-scan: ok, Cargo.toml sets unsafe_code = "forbid" under [lints.rust]')
        return 0
    targets = manifest_targets(crate, told)
    roots = roots_of(src)
    roots += [t for t in targets if t in files and t not in roots]
    if roots and all(forbids_unsafe(r) for r in roots):
        print('unsafe-scan: ok, every crate root has #![forbid(unsafe_code)]')
        return 0
    found = confined = 0
    for path in shipped_files(files, roots):
        code = code_of(path)
        heads, spans = unsafe_fn_bodies(code) if unsafe_fn_only else (set(), [])
        for m in IDENT.finditer(code):
            if m.group(0) != 'unsafe':
                continue
            line = code.count('\n', 0, m.start()) + 1
            if m.start() in heads or (any(a < m.start() < b for a, b in spans)
                                       and not in_macro(code[:m.start()])):
                confined += 1
                print(f'{path}:{line}: `unsafe fn` or inside one, which no safe path enters')
                continue
            found += 1
            print(f'{path}:{line}: `unsafe` in shipped source')
            if os.environ.get('GITHUB_ACTIONS'):
                print(f'::error file={path},line={line}::`unsafe` in shipped source; '
                      'the weekly fuzz job publishes crash inputs, so its targets must reach safe code alone')
    if confined and not found:
        for path, line in fuzz_unsafe(crate):
            found += 1
            print(f'{path}:{line}: `unsafe` in a fuzz target, which could call an `unsafe fn`')
            if os.environ.get('GITHUB_ACTIONS'):
                print(f'::error file={path},line={line}::`unsafe` in a fuzz target; the crate holds '
                      '`unsafe fn` code, so its fuzz targets must reach safe code alone')
    if found:
        print(f'unsafe-scan: {found} use(s) of `unsafe`; refused', file=sys.stderr)
        return 1
    if confined:
        print(f'unsafe-scan: ok, {confined} use(s) of `unsafe`, each an `unsafe fn` or inside one, '
              'and no `unsafe` in the fuzz targets')
        return 0
    print('unsafe-scan: ok, no `unsafe` outside tests')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
