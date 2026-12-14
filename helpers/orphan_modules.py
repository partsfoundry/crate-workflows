#!/usr/bin/env python3
"""Every Rust file of a crate sits in a module tree (nife's orphan-file rule).

    python3 orphan_modules.py [--exemptions FILE] [--src DIR]...

Roots are `lib.rs`, `main.rs`, `src/bin/*.rs`, `src/bin/*/main.rs`, `build.rs`, `*.rs` and
`*/main.rs` under `tests/`, `benches/` and `examples/`, the `path` of `[lib]` and of every `[[bin]]`,
`[[test]]`, `[[example]]` and `[[bench]]` in `Cargo.toml`, and every `#[path = "..."]` a module
declaration names. `mod foo;` resolves the way rustc resolves it: to `foo.rs` or `foo/mod.rs` beside
a crate root or a `mod.rs`, and inside a directory named for the declaring file
otherwise (`a.rs` declares `a/b.rs`). An `include!`, `include_str!` or
`include_bytes!` whose argument is a `.rs` file reaches that file, resolved from the directory of
the file that writes it. Comments and string literals name no module, apart from that include
argument. A `.rs` file that nothing reaches is reported: dead on arrival, a second binary pretending
to be a module, a test helper no test declares, or a file nothing includes, and each reading
deserves a pull request comment.

Every `.rs` file at the crate root, under `src/`, and under `tests/`, `benches/` and `examples/` is
judged, so the root-level files a `mod` in `build.rs` declares sit in the same tree. A directory
under `tests/`, `benches/` or `examples/` that carries its own `Cargo.toml` is a crate of its own:
nothing under it is judged, and its files root nothing here.

A repository that carries code another project owns, such as a vendored allocator, keeps that code
as written so its fixes go upstream, and lists each orphan in `--exemptions FILE`, one
`<path> <reason>` per line with the path from the repository root (`exemptions_file.py` reads it).
An entry that matches no orphan in the run fails, so the list can only shrink; a missing file
exempts nothing, and a broken entry exits 2. Code the repository owns has no such way out.
"""

import os
import sys
import tomllib
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import exemptions_file  # noqa: E402
import rust_names  # noqa: E402


def module_declarations(text):
    """`(name, path_attribute, inline_dirs)` for every `mod name;` in `text`, read from the tokens
    so a comment, a string or a raw string never names a module. `inline_dirs` lists the inline
    modules around the declaration, whose names are directories on the way to the file."""
    toks = [t for t in rust_names.tokens(text) if t.kind != 'doc']
    found, inline, depth = [], [], 0
    path, i, n = None, 0, len(toks)
    while i < n:
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < n else None
        if t.text == '#' and t.kind == 'punct' and nxt is not None and nxt.text == '[':
            end = rust_names._match(toks, i + 1)
            body = toks[i + 2:end - 1]
            if len(body) >= 3 and body[0].text == 'path' and body[1].text == '=' \
                    and body[2].kind == 'str':
                path = body[2].text
            i = end
            continue
        if t.kind == 'ident' and t.text == 'pub':
            i += 1
            if i < n and toks[i].text == '(' and toks[i].kind == 'punct':
                i = rust_names._match(toks, i)
            continue
        if t.kind == 'ident' and t.text == 'mod' and nxt is not None and nxt.kind == 'ident':
            after = toks[i + 2] if i + 2 < n else None
            if after is not None and after.kind == 'punct' and after.text == ';':
                found.append((nxt.text, path, tuple(name for name, _ in inline)))
            elif after is not None and after.kind == 'punct' and after.text == '{':
                inline.append((nxt.text, depth))
                depth += 1
                i += 3
                path = None
                continue
            path = None
            i += 2
            continue
        if t.kind == 'punct' and t.text == '{':
            depth += 1
        elif t.kind == 'punct' and t.text == '}':
            depth -= 1
            if inline and inline[-1][1] == depth:
                inline.pop()
        path = None
        i += 1
    return found


def include_targets(text):
    """The path string of every `include!`, `include_str!` and `include_bytes!` in `text` that names
    a `.rs` file, read from the tokens so a comment or an unrelated string names none. The rule
    matches nife's helpers/orphan_rust.py, which this check ports (#216)."""
    toks = [t for t in rust_names.tokens(text) if t.kind != 'doc']
    found, i, n = [], 0, len(toks)
    while i + 3 < n:
        if toks[i].kind == 'ident' and toks[i].text in ('include', 'include_str', 'include_bytes') \
                and toks[i + 1].text == '!' and toks[i + 2].text == '(' \
                and toks[i + 3].kind == 'str':
            if toks[i + 3].text.endswith('.rs'):
                found.append(toks[i + 3].text)
            i += 4
            continue
        i += 1
    return found


def children_dir(f, is_root):
    """Where `mod x;` inside `f` looks for `x`: beside a crate root or a `mod.rs`, and inside a
    directory named for the file otherwise (`a.rs` declares `a/b.rs`)."""
    if is_root or f.name == 'mod.rs':
        return f.parent
    return f.parent / f.stem


def nested_packages(root):
    """The directories under tests/, benches/ and examples/ that carry their own Cargo.toml. Cargo
    builds each as its own package, since a manifest inside such a directory makes it a crate of
    its own, so its sources are not in this crate's module tree. A directory with no Cargo.toml
    stays part of this crate, `*/main.rs` included."""
    found = []
    for sub in ('tests', 'benches', 'examples'):
        d = root / sub
        if not d.is_dir():
            continue
        for dirpath, dirnames, _ in os.walk(d):
            here = Path(dirpath)
            if (here / 'Cargo.toml').is_file():
                found.append(here.resolve())
                dirnames[:] = []  # nothing under a package belongs to this crate
    return found


def in_package(path, packages):
    """Whether `path` sits in one of the nested `packages`."""
    resolved = path.resolve()
    return any(p == resolved or p in resolved.parents for p in packages)


def roots(root):
    """The crate roots: lib.rs, main.rs, build.rs, src/bin/*.rs, src/bin/*/main.rs, `*.rs` and
    `*/main.rs` under tests/, benches/ and examples/, and the `path` of every Cargo target that
    names one. A nested package under those directories is a crate of its own and roots nothing
    here."""
    found = []
    for name in ('lib.rs', 'main.rs'):
        p = root / 'src' / name
        if p.is_file():
            found.append(p)
    if (root / 'build.rs').is_file():
        found.append(root / 'build.rs')
    bindir = root / 'src' / 'bin'
    if bindir.is_dir():
        found.extend(sorted(bindir.glob('*.rs')))
        found.extend(sorted(bindir.glob('*/main.rs')))
    for sub in ('tests', 'benches', 'examples'):
        d = root / sub
        if d.is_dir():
            found.extend(sorted(d.glob('*.rs')))
            found.extend(sorted(d.glob('*/main.rs')))
    manifest = root / 'Cargo.toml'
    if manifest.is_file():
        data = tomllib.loads(manifest.read_text(encoding='utf-8'))
        targets = [data.get('lib') or {}]
        for kind in ('bin', 'test', 'example', 'bench'):
            targets.extend(data.get(kind) or [])
        found.extend(root / t['path'] for t in targets if isinstance(t, dict) and t.get('path'))
    packages = nested_packages(root)
    return [p.resolve() for p in found if p.is_file() and not in_package(p, packages)]


def judged(root):
    """Every .rs file the check reports on: the crate root's own .rs files (build.rs and the helpers
    its `mod` declarations name live there), and everything under src/, tests/, benches/ and
    examples/, less any nested package, whose files belong to its own crate."""
    packages = nested_packages(root)
    found = sorted(root.glob('*.rs'))
    for sub in ('src', 'tests', 'benches', 'examples'):
        d = root / sub
        if d.is_dir():
            found.extend(sorted(d.rglob('*.rs')))
    return [p for p in found if p.is_file() and not in_package(p, packages)]


def declared(root):
    """The set of .rs files reachable from the roots, as absolute Path objects."""
    seen = set()
    top = set(roots(root))
    crate_roots = set(top)
    queue = list(top)
    while queue:
        f = queue.pop()
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        base = children_dir(f, f in crate_roots)
        text = f.read_text(encoding='utf-8', errors='replace')
        for target in include_targets(text):
            included = (f.parent / target).resolve()
            crate_roots.add(included)
            queue.append(included)
        for name, path, inline in module_declarations(text):
            if path:
                queue.append((f.parent.joinpath(*inline, path)).resolve())
                continue
            here = base.joinpath(*inline)
            plain = here / (name + '.rs')
            queue.append((plain if plain.is_file() else here / name / 'mod.rs').resolve())
    return seen


def orphans(root):
    """The .rs files under `judged(root)` that no root reaches, in path order."""
    reach = declared(root)
    return [p for p in judged(root) if p.resolve() not in reach]


def main(argv):
    srcs = []
    exemptions = None
    args = argv[1:]
    i = 0
    while i < len(args):
        if args[i] == '--selftest':
            return selftest()
        if args[i] == '--src':
            srcs.append(Path(args[i + 1])); i += 2
        elif args[i] == '--exemptions':
            exemptions = args[i + 1]; i += 2
        else:
            srcs.append(Path(args[i])); i += 1
    if not srcs:
        srcs = [Path('.')]
    entries, errors = exemptions_file.load(exemptions, ('path',))
    for e in errors:
        print(f'orphan_modules: {e}', file=sys.stderr)
    if errors:
        return 2
    name = Path(exemptions).name if exemptions else 'orphan-modules-exemptions'
    bad = False
    findings = []
    for root in srcs:
        if not (root / 'Cargo.toml').is_file():
            print(f'orphan_modules: no Cargo.toml in {root}', file=sys.stderr)
            bad = True
            continue
        findings.extend(orphans(root))
    used = set()
    for p in findings:
        key = (exemptions_file.normal_path(str(p)),)
        if key in entries:
            used.add(key)
            print(f'==> orphan modules: {key[0]} is exempt ({name}:{entries[key]["line"]})')
        else:
            print(f'orphan_modules: {p} is in no module tree', file=sys.stderr)
            bad = True
    for key, entry in entries.items():
        if key not in used:
            print(f'orphan_modules: {name}:{entry["line"]}: {key[0]} is in a module tree or does '
                  'not exist in this run; drop the entry', file=sys.stderr)
            bad = True
    if not bad:
        print('==> orphan modules: every Rust file is declared')
    return 1 if bad else 0


def selftest():
    import tempfile
    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'src').mkdir(parents=True)
        (root / 'Cargo.toml').write_text('[package]\nname = "x"\n')
        (root / 'src' / 'lib.rs').write_text('mod a;\npub mod b;\n#[path = "renamed.rs"]\nmod c;\n')
        (root / 'src' / 'a.rs').write_text('//! a\n')
        (root / 'src' / 'b.rs').write_text('//! b\n')
        (root / 'src' / 'renamed.rs').write_text('//! c\n')
        (root / 'src' / 'orphan.rs').write_text('//! nobody declares me\n')
        reach = declared(root)
        expect('three declared', len(reach), 4)
        found = sorted(p.name for p in (root / 'src').rglob('*.rs') if p.resolve() not in reach)
        expect('one orphan', found, ['orphan.rs'])
        (root / 'tests').mkdir()
        (root / 'tests' / 'it.rs').write_text('//! an integration test is its own root\n')
        expect('integration test is a root', 'it.rs' in [p.name for p in declared(root)], True)

    # False orphans: files rustc does reach.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / 'src'
        for d in ('a/b', 'bin/tool', 'm', 'inline'):
            (src / d).mkdir(parents=True)
        (root / 'Cargo.toml').write_text('[package]\nname = "x"\n')
        files = {
            # A child of a non-mod.rs file lives in a directory named for the parent.
            'lib.rs': 'mod a;\nmod m;\nmod one; mod two;\nmod model;\n#[path = "p.rs"] mod p;\n'
                      '#[path = "q.rs"]\n#[cfg(test)]\nmod q;\n/* mod ghost; */\n'
                      'const URL: &str = "http://example.test/*"; mod after;\n'
                      'mod inline { mod deep; }\n',
            'a.rs': 'pub mod b;\n',
            'a/b.rs': 'pub(crate) mod c;\n',
            'a/b/c.rs': '//! grandchild\n',
            'm/mod.rs': 'mod n;\n',
            'm/n.rs': '//! beside mod.rs\n',
            'one.rs': '', 'two.rs': '', 'p.rs': '', 'q.rs': '', 'model.rs': '',
            'bin/tool/main.rs': 'mod helper;\n',
            'bin/tool/helper.rs': '//! a bin directory target\n',
            'bin/flat.rs': 'mod flat_child;\n',
            'bin/flat_child.rs': '//! beside a crate root, not under bin/flat/\n',
            'after.rs': '', 'inline/deep.rs': '',
            'ghost.rs': '//! only a block comment names me\n',
        }
        for name, body in files.items():
            (src / name).write_text(body)
        reach = declared(root)
        found = sorted(str(p.relative_to(src)) for p in src.rglob('*.rs') if p.resolve() not in reach)
        expect('only the commented-out module is an orphan', found, ['ghost.rs'])

    # Cargo target paths are roots, and their children resolve beside them.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / 'src'
        (src / 'tool').mkdir(parents=True)
        (root / 'Cargo.toml').write_text(
            '[package]\nname = "x"\n[lib]\npath = "src/library.rs"\n'
            '[[bin]]\nname = "tool"\npath = "src/tool/main.rs"\n'
            '[[bin]]\nname = "other"\npath = "src/other.rs"\n')
        (src / 'tool' / 'main.rs').write_text('mod helper;\n')
        (src / 'tool' / 'helper.rs').write_text('//! beside the [[bin]] path root\n')
        (src / 'library.rs').write_text('mod child;\n')
        (src / 'child.rs').write_text('//! beside the [lib] path root\n')
        (src / 'other.rs').write_text('#[path = "elsewhere.rs"]\nmod e;\n')
        (src / 'elsewhere.rs').write_text('//! a #[path] module of a [[bin]] path root\n')
        reach = declared(root)
        found = sorted(str(p.relative_to(src)) for p in src.rglob('*.rs') if p.resolve() not in reach)
        expect('Cargo target paths are roots', found, [])

    # Every root kind is judged: tests/, benches/, examples/, build.rs and an include of a .rs file.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for d in ('src/gen', 'tests/support', 'benches/support', 'examples/shared'):
            (root / d).mkdir(parents=True)
        (root / 'Cargo.toml').write_text('[package]\nname = "x"\n')
        (root / 'build.rs').write_text('mod build_helper;\n')
        (root / 'build_helper.rs').write_text('//! a helper beside build.rs\n')
        (root / 'stray.rs').write_text('//! at the crate root, declared by nothing\n')
        (root / 'src' / 'lib.rs').write_text(
            'include!("gen/spliced.rs");\n'
            'const EMBEDDED: &str = include_str!("gen/embedded.rs");\n'
            '// include!("gen/commented.rs");\n')
        (root / 'src' / 'gen' / 'spliced.rs').write_text('mod spliced_child;\n')
        (root / 'src' / 'gen' / 'spliced_child.rs').write_text('//! beside its including file\n')
        (root / 'src' / 'gen' / 'embedded.rs').write_text('')
        (root / 'src' / 'gen' / 'commented.rs').write_text('//! only a comment includes me\n')
        (root / 'tests' / 'it.rs').write_text('mod support;\n')
        (root / 'tests' / 'support' / 'mod.rs').write_text('')
        (root / 'tests' / 'support' / 'unused.rs').write_text('//! a helper no test declares\n')
        (root / 'benches' / 'speed.rs').write_text('#[path = "support/timed.rs"]\nmod timed;\n')
        (root / 'benches' / 'support' / 'timed.rs').write_text('')
        (root / 'benches' / 'support' / 'unused.rs').write_text('//! no bench declares me\n')
        (root / 'examples' / 'demo.rs').write_text('')
        (root / 'examples' / 'shared' / 'util.rs').write_text('//! no example declares me\n')
        expect('every root kind is judged, in tests, benches, examples and an include',
               sorted(str(p.relative_to(root)) for p in orphans(root)),
               ['benches/support/unused.rs', 'examples/shared/util.rs', 'src/gen/commented.rs',
                'stray.rs', 'tests/support/unused.rs'])

    # A directory under tests/ with its own Cargo.toml is its own crate: none of it is judged here,
    # and its `main.rs` roots nothing. A directory without one stays part of this crate.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'src').mkdir()
        (root / 'Cargo.toml').write_text('[package]\nname = "x"\n')
        (root / 'src' / 'lib.rs').write_text('')
        pkg = root / 'tests' / 'nested'
        (pkg / 'src').mkdir(parents=True)
        (pkg / 'Cargo.toml').write_text('[package]\nname = "nested"\n')
        (pkg / 'main.rs').write_text('mod undeclared;\n')
        (pkg / 'build.rs').write_text('')
        (pkg / 'src' / 'main.rs').write_text('')
        (pkg / 'src' / 'undeclared.rs').write_text('//! nobody declares me\n')
        expect('a nested package is its own crate, not judged', orphans(root), [])
        expect('a nested package roots nothing here',
               sorted(str(p.relative_to(root.resolve())) for p in declared(root)), ['src/lib.rs'])

    # An exemptions file passes an orphan, and refuses a stale entry or a broken one.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'src').mkdir()
        (root / 'Cargo.toml').write_text('[package]\nname = "x"\n')
        (root / 'src' / 'lib.rs').write_text('mod a;\n')
        (root / 'src' / 'a.rs').write_text('')
        (root / 'src' / 'vendored.rs').write_text('')
        ex = root / 'orphan-modules-exemptions'

        def run(text):
            ex.write_text(text)
            before = os.getcwd()
            os.chdir(root)  # entries name a path from the repository root
            try:
                return main(['orphan_modules.py', '--exemptions', str(ex), '--src', '.'])
            finally:
                os.chdir(before)

        here = 'src/vendored.rs'
        expect('exempted orphan passes', run(f'{here} owned by another project\n'), 0)
        expect('entry for a declared file fails',
               run(f'{here} owned by another project\n'
                   'src/a.rs wrong\n'), 1)
        expect('entry with no reason exits 2', run(f'{here}\n'), 2)
        expect('no entry leaves the orphan', run('# nothing\n'), 1)
    print('orphan_modules selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
