#!/usr/bin/env python3
"""A README's comparison with other crates names the version it read; a weekly run says when one moves.

    python3 compared_crates.py check --crate-dir DIR [--today YYYY-MM-DD]
    python3 compared_crates.py weekly --crate-dir DIR [--manifest-path PATH] [--repository OWNER/NAME]
        [--branch BRANCH] [--run-url URL] [--file-issue] [--summary FILE]
    python3 compared_crates.py --selftest

A README's `## How it differs from <other crates>` section states facts about other projects, and
those facts go stale as the projects release: a missing feature arrives, a version moves, an
unreleased branch ships. Nothing in the crate changes when that happens, so nothing would say so.

# THE FILE

`docs/compared-crates.toml` in the crate's directory, beside its README (the name is provisional):

    # The crates the README's comparison describes, each at the version it was read from.
    other-names = ["core_io", "bytemuck"]

    [[crate]]
    name = "fatfs"
    version = "0.3.6"
    read = 2026-11-29

Each `[[crate]]` is one crate the section makes claims about: `name` as crates.io spells it,
`version` the exact version whose source or documentation the claims were read from, and `read` the
date (UTC) it was read, a TOML date. `other-names` lists the words the section uses that look like
crate names but are not crates it compares: a dependency of a compared crate, a feature or a
function named in passing.

The comparison section is in the crate's README unless a top-level key says where it is:

    comparison-section-file = "docs/how-it-differs.md"

`comparison-section-file` names the page that carries the `How it differs from ...` section, headed
at either level, `#` or `##`, as a path relative to the crate's directory (the directory holding the
README and this file). A page that is itself the comparison has no reason to carry a second heading
above it, so its own title may be the section. It exists
for the crate whose README splits under a prose cap: the comparison moves whole to a page of its
own, the README keeps a sentence pointing there, and the check reads the names and versions where
they now are instead of asking the README to carry them again. Absent, the section is read from
`README.md`, so a crate that keeps its comparison in its README says nothing about it. A page named
here that does not exist, or that has no such section, is a finding naming the page and the key:
the check never falls back to the README.

A project the section compares that is not on crates.io (a driver inside another system, a kernel,
a system call's manual page) is a `[[project]]`, pinned to its source by git:

    [[project]]
    name = "nvmed"                       # as the section spells it
    repository = "https://gitlab.redox-os.org/redox-os/base.git"
    revision = "0123456789abcdef0123456789abcdef01234567"   # a full commit, or a release tag
    path = "drivers/storage/nvmed"       # optional, with a commit only: the part the claims read
    read = 2026-12-01

A commit suits a small repository that does not tag what the claims read; a release tag (`v6.18`)
suits a large one, such as Linux, whose history the weekly run cannot clone. Nothing else is
allowed in the file.

The file names at least one source, a `[[crate]]` or a `[[project]]`. A section whose honest answer
is that no crate on crates.io does this work records the tree it read instead, a kernel driver or a
project's source, as a `[[project]]` with the revision and the date read: that entry is what dates
the section, and what the weekly run follows. A section with no crates and no projects is refused,
because it then names nothing it could have read and no date exists anywhere the weekly run can
find.

# THE CHECK (`check`, in `check / standalone`, offline; every finding fails)

- A page with the section has the file, and a file has the section in that page: the README, or the
  page `comparison-section-file` names. A page that the key names and that is not there, or that has
  no section, fails naming the page and the key, and the check never falls back to the README.
- The file names at least one source: a `[[crate]]` at the version read, or a `[[project]]` at its
  revision. A section that compares with no crate records the kernel or project it read as a
  `[[project]]`, which is what dates the section and what the weekly run follows; `other-names`
  alone dates nothing. A file with no `[[crate]]` and no `[[project]]` is refused.
- The section links to the file, so a reader finds the dates. A published crate links the absolute
  form, `[...](https://github.com/<org>/<repo>/blob/main/docs/compared-crates.toml)` (inside a
  workspace, the path from the repository root): a relative link is dead on docs.rs and
  crates.io, which render the README away from the repository, and `main` stays live as the file
  moves on while a tag would name the file as it was. Any ref is accepted, and so is the relative
  form, which still works on GitHub, and so is a link that reaches the file from the page's own
  directory (`compared-crates.toml` on `docs/how-it-differs.md`); an absolute link to anywhere else
  is refused.
- Every `[[crate]]` appears in the section with its version beside its name at least once, as
  `fatfs 0.3.6`, `` `slots` 0.4.0 `` or `` [`x86_64`](https://crates.io/crates/x86_64) 0.15.5 ``.
  The page therefore says which version each claim describes, and the file says when.
- Every name followed by a version in the section (`name 1.2.3`) is a `[[crate]]` at that same
  version, so a version changed in one place and not the other fails. A plain English word before a
  version (`version 0.68.0`, `is 2.5.0`) is prose, not a citation, unless it is in backticks or a
  link.
- Every crate named in the heading, and every word in the section that is shaped like a crate name
  and is not an English word (helpers/english_words.txt, plurals and hyphenated compounds of them
  included), a Rust keyword or type, or one of PROSE_WORDS below, is a
  `[[crate]]` or in `other-names`. A crate added to the prose without a version fails here.
- Every `[[project]]` appears in the section by its name, and the section cites its revision: the
  tag (with or without a leading `v`), or at least the first 7 characters of the commit. A project
  in the heading or the prose counts as listed by its `[[project]]`.
- Every `[[crate]]`, `[[project]]` and `other-names` word still appears in the section, so the file
  holds nothing the README dropped.
- The file parses, each entry has exactly its keys (a `[[crate]]`: a crate-shaped name, a semantic
  version and a date not after today; a `[[project]]`: an https repository, a full commit or a tag,
  a relative path only beside a commit, and the date), and no name is listed twice.

# THE WEEKLY RUN (`weekly`, in `weekly / compared crates`)

For each `[[crate]]` it asks crates.io (`https://crates.io/api/v1/crates/<name>`, User-Agent
`crate-demand-check`, one request a second) for the crate's versions. A crate is behind when a
version that is not yanked is newer by semantic-version precedence than the version read; a newer
pre-release counts, since a release candidate can change a claim as well. A crate crates.io does not
know, and a version read that crates.io does not list, are reported the same way.

For each `[[project]]` it asks the repository with git (User-Agent `crate-demand-check`). A tag is
behind when the repository has a newer tag of the same shape: `v6.19` after `v6.18`, while
`v6.19-rc1` counts only after a tag read at a candidate. A commit is behind when the default
branch has commits after it that touch `path` (any commit, without a path), found in a partial
clone that fetches no file contents, or when the commit is no longer on that branch.

With `--file-issue` (the caller's scheduled or dispatched run on its default branch), it keeps one
issue in the crate's repository, labeled `compared-crates` (provisional) and told apart from another
crate's by the marker `<!-- compared-crates: <manifest-path> -->` on a line of its own. A rewrite
keeps triage text above the marker, and moves there any it finds between the marker and the
rendered paragraph:

| crates.io says | the crate's issue |
|---|---|
| a crate is behind, and no issue is open | opened, listing what to re-read |
| a crate is behind, and the list differs from the open issue's | marker block rewritten, triage text kept above it, one comment linking the run |
| a crate is behind, and the list is the open issue's | left as it is: no weekly comment |
| nothing is behind | one comment, then closed |

A network failure (no answer, a timeout, a 429 or a 5xx from crates.io, git unable to reach a
repository) ends the run with a
`::notice::` and touches no issue; next week's run asks again. A crate without the file passes with a
note. Filing never fails the job: a refused GitHub call is one `::warning::` line, as in
mutation_issue.py, and the job carries `continue-on-error`.

# WHAT IT DOES NOT CATCH

A crate named in the prose, without a version, by a word that is also English (`slab`, `slots`) or
in snake case inside backticks (`` `core_io` ``) is not recognized as a crate. The heading and the
version beside every compared crate cover the usual case; the rest is the reviewer's.

A weekly rewrite drops text a person puts below the rendered paragraph, and an edit to that
paragraph or its table. Triage text goes above the marker.

# REJECTED

- Versions and dates inline in the README with nothing to check them: they drift as silently as
  unversioned claims do.
- Reading versions out of the prose alone, weekly: it cannot tell a crate from an English word, and
  it cannot say when a claim was read.
- The version only in the file: a reader of the README cannot tell which release a claim describes.
- Failing a pull request when a compared crate releases: an unrelated change turns red for news
  about another project. The weekly issue carries it instead.
- An issue per crate per week, or a comment every week: nobody reads the third one. One issue per
  crate, rewritten when its list changes, is the record.
- A workflow of its own: a new caller file in every crate, where weekly.yml already runs there.

Name: provisional, from the compared-crates lane.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import native_priority

sys.dont_write_bytecode = True

FILE = 'docs/compared-crates.toml'
# The key that says where the comparison section is, and the page read when it is absent.
PAGE_KEY = 'comparison-section-file'
PAGE_DEFAULT = 'README.md'
# The file as GitHub serves it: https://github.com/<org>/<repo>/blob/<ref>/[<crate dir>/]docs/compared-crates.toml
BLOB_LINK = re.compile(r'^https://github\.com/[\w.-]+/[\w.-]+/blob/[^/\s]+/(?:[^\s#]+/)?' + re.escape(FILE) + r'$')
HEADING = 'How it differs from'
# The heading as a writer may spell it: a page that is itself the comparison heads it at h1.
HEADING_FORM = f'`# {HEADING} ...` or `## {HEADING} ...`'
AGENT = 'crate-demand-check'
API = 'https://crates.io/api/v1/crates/'
PAUSE_SECONDS = 1.0  # crates.io's crawler policy asks for at most one request a second
LABEL = 'compared-crates'
LABEL_COLOR = '889955'
LABEL_DESCRIPTION = 'A crate the README compares with has released past the version it was read at.'

CRATE_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
PROJECT_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$')
COMMIT = re.compile(r'^[0-9a-f]{40}$')
# A tag has a digit and a character no commit has, so a short commit is never taken for one.
TAG = re.compile(r'^(?=.*\d)(?=.*[^0-9a-f])[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')
GIT_SECONDS = 300
VERSION = r'\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?'
SEMVER = re.compile(rf'^{VERSION}$')
LINK = re.compile(r'\[([^\]]*)\]\(([^)\s]*)\)')
BARE_URL = re.compile(r'<https?://[^>\s]*>|https?://\S+')
# A release tag cited in prose (`v7.3`, `v26.09`, `v6.19-rc1`), so `v7` is not taken for a crate.
RELEASE_TAG = r'(?<![\w.-])v\d+(?:\.\d+)*(?:-rc\d+)?(?![\w.-]*\w)'
# A name, in backticks or bare, then whitespace and a version. The version ends where a word would
# not, so a sentence's closing period is not part of it.
PAIR = re.compile(r'(?:`([^`\s]+)`|(?<![\w.`/-])([A-Za-z][A-Za-z0-9_-]*))\s+v?(' + VERSION + r')(?![\w-])')
CODE = re.compile(r'`([^`]*)`')
WORD = re.compile(r'(?<![\w:./@-])([a-z][a-z0-9]*(?:[-_][a-z0-9]+)*)(?![\w:(!/@]|-\w)')
RUST_WORDS = frozenset('''
    as async await break const continue crate dyn else enum extern false fn for if impl in let loop
    match mod move mut pub ref return self static struct super trait true type unsafe use where while
    u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64 bool char str
    std core alloc no_std no_main
'''.split())
# Words of computing that comparisons use and the English list lacks. A word joins when a README's
# prose trips on it and no crate the README could mean goes by it.
PROSE_WORDS = frozenset('''
    accessor admin allocator changelog codec deque filesystem formatter generational growable
    pre timeout untrusted
'''.split())


# ---------------------------------------------------------------------------------------- versions

def semver_key(version):
    """A key that sorts versions by semantic-version precedence; build metadata is ignored."""
    core, _, pre = version.split('+', 1)[0].partition('-')
    numbers = tuple(int(p) for p in core.split('.'))
    if not pre:
        return numbers, (1,)
    parts = []
    for p in pre.split('.'):
        parts.append((0, int(p), '') if p.isdigit() else (1, 0, p))
    return numbers, (0, tuple(parts))


def newer(a, b):
    """True when version a has higher precedence than version b."""
    return semver_key(a) > semver_key(b)


# ------------------------------------------------------------------------------------- the README

def readme_section(text):
    """(heading text, [section lines]) for the comparison section, or None. Fenced code is skipped.

    The section heads at either level, `#` or `##`: a page that is itself the comparison has no
    reason to carry a second heading above it.
    """
    lines, fence, out, heading = text.split('\n'), None, None, None
    for line in lines:
        mark = re.match(r'\s*(`{3,}|~{3,})', line)
        if mark:
            if fence is None:
                fence = mark.group(1)
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = None
        if not fence and re.match(r'#{1,2} ', line):
            if out is not None:
                break
            head = re.match(r'(#{1,2}) ' + re.escape(HEADING) + ' ', line)
            if head:
                heading, out = line[len(head.group(1)) + 1:].strip(), []
                continue
        if out is not None and not fence and not mark:
            out.append(line)
    return None if out is None else (heading, out)


def heading_names(heading):
    """The crate-shaped names the heading lists after `How it differs from`."""
    rest = heading[len(HEADING):].strip()
    names = []
    for part in re.split(r',\s*|\s+and\s+|\s+or\s+', rest):
        part = part.strip().strip('`')
        if CRATE_NAME.match(part) and part == part.lower():
            names.append(part)
    return names


def load_english():
    path = Path(__file__).resolve().parent / 'english_words.txt'
    return frozenset(w.strip() for w in path.read_text().splitlines()
                     if w.strip() and not w.startswith('#'))


def is_word(token, english):
    """An English word, a plural of one, a compound of them (`fixed-capacity`), or Rust's own."""
    if token in RUST_WORDS or token in PROSE_WORDS:
        return True
    parts = token.split('-')
    if len(parts) > 1 and '_' not in token:
        return all(p.isdigit() or is_word(p, english) for p in parts)
    if token in english:
        return True
    return any(token.endswith(end) and len(token) > len(end) + 1 and is_word(token[:-len(end)], english)
               for end in ('s', 'es'))


def read_section(heading, lines, english):
    """What the section says: links, (name, version, marked) pairs, and crate-shaped candidates."""
    raw = ' '.join(lines)
    links = [target for _, target in LINK.findall(raw)]
    prose = LINK.sub(lambda m: m.group(1) if m.group(1).startswith('`') else m.group(1), raw)
    prose = BARE_URL.sub(' ', prose)
    prose = re.sub(r'\s+', ' ', prose)
    pairs = []
    for m in PAIR.finditer(prose):
        name = m.group(1) or m.group(2)
        # A plain word before a version is prose (`version 0.68.0`) unless it is a crate listed.
        prose_word = m.group(1) is None and (is_word(name, english) or name != name.lower())
        pairs.append((name, m.group(3), prose_word))
    # Versions out of the way, so `-rc` is not a word; code spans kept only when they are a bare
    # name without an underscore (a snake-case span is code: a function, a feature).
    bare = re.sub(VERSION, ' ', prose)
    bare = re.sub(RELEASE_TAG, ' ', bare)
    candidates = set()

    def code(m):
        inner = m.group(1)
        if CRATE_NAME.match(inner) and inner == inner.lower() and '_' not in inner \
                and not is_word(inner, english):
            candidates.add(inner)
        return ' '
    bare = CODE.sub(code, bare)
    for m in WORD.finditer(bare):
        token = m.group(1)
        if not is_word(token, english):
            candidates.add(token)
    candidates.update(heading_names(heading))
    words = set(WORD.findall(CODE.sub(lambda m: ' ' + m.group(1) + ' ', prose)))
    return links, pairs, candidates, words


# --------------------------------------------------------------------------------------- the file

def load_project(i, p, today, problems):
    """(name, {repository, revision, path, read}) for one [[project]] table, or None."""
    where = f'{FILE}: [[project]] {i}'
    if not isinstance(p, dict):
        problems.append(f'{where} is not a table')
        return None
    keys = set(p)
    if not {'name', 'repository', 'revision', 'read'} <= keys <= {'name', 'repository', 'revision',
                                                                    'read', 'path'}:
        problems.append(f'{where} has keys {", ".join(sorted(keys)) or "none"}; it wants name, '
                        'repository, revision and read, and path only beside a commit')
    name = p.get('name')
    if not isinstance(name, str) or not PROJECT_NAME.match(name):
        problems.append(f'{where}: name {name!r} is not one word as the section spells it')
        return None
    where = f'{FILE}: {name}'
    repository, revision, sub, read = (p.get('repository'), p.get('revision'), p.get('path'),
                                       p.get('read'))
    if not isinstance(repository, str) or not re.match(r'^https://[^\s]+$', repository):
        problems.append(f'{where}: repository {repository!r} is not an https URL git can clone')
        repository = None
    if not isinstance(revision, str) or not (COMMIT.match(revision) or TAG.match(revision)):
        problems.append(f'{where}: revision {revision!r} is neither a full 40-character commit nor '
                        'a release tag such as v6.18')
        revision = None
    if sub is not None and (not isinstance(sub, str) or not sub or sub.startswith('/')
                            or '..' in sub.split('/') or not (revision and COMMIT.match(revision))):
        problems.append(f'{where}: path {sub!r} must be a relative path in the repository, beside a '
                        'commit revision')
        sub = None
    if not isinstance(read, datetime.date) or isinstance(read, datetime.datetime):
        problems.append(f'{where}: read {read!r} is not a TOML date such as 2026-12-01')
        read = None
    elif read > today:
        problems.append(f'{where}: read {read} is after today, {today}')
    return name, {'repository': repository, 'revision': revision, 'path': sub, 'read': read}


def load_file(path, today):
    """(entries, projects, other-names, the page holding the section [None when misnamed], [problems])."""
    problems = []
    try:
        data = tomllib.loads(Path(path).read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        return {}, {}, [], PAGE_DEFAULT, [f'{FILE} does not parse: {e}']
    extra = set(data) - {'crate', 'project', 'other-names', PAGE_KEY}
    if extra:
        problems.append(f'{FILE}: unknown key(s) {", ".join(sorted(extra))}; only [[crate]], '
                        f'[[project]], other-names and {PAGE_KEY} belong here')
    page = data.get(PAGE_KEY, PAGE_DEFAULT)
    if not isinstance(page, str) or not page or page.startswith('/') or '..' in page.split('/') \
            or not page.endswith('.md'):
        problems.append(f'{FILE}: {PAGE_KEY} {page!r} is not a path to a Markdown file inside the '
                        'crate, such as docs/how-it-differs.md')
        page = None
    else:
        page = page[2:] if page.startswith('./') else page
    entries = {}
    crates = data.get('crate', [])
    if not isinstance(crates, list):
        problems.append(f'{FILE}: `crate` must be an array of tables, [[crate]]')
        crates = []
    for i, c in enumerate(crates, 1):
        where = f'{FILE}: [[crate]] {i}'
        if not isinstance(c, dict):
            problems.append(f'{where} is not a table')
            continue
        keys = set(c)
        if keys != {'name', 'version', 'read'}:
            problems.append(f'{where} has keys {", ".join(sorted(keys)) or "none"}; it wants exactly '
                            'name, version and read')
        name, version, read = c.get('name'), c.get('version'), c.get('read')
        if not isinstance(name, str) or not CRATE_NAME.match(name):
            problems.append(f'{where}: name {name!r} is not a crate name')
            continue
        where = f'{FILE}: {name}'
        if not isinstance(version, str) or not SEMVER.match(version):
            problems.append(f'{where}: version {version!r} is not a semantic version such as 1.2.3')
            version = None
        if not isinstance(read, datetime.date) or isinstance(read, datetime.datetime):
            problems.append(f'{where}: read {read!r} is not a TOML date such as 2026-12-01')
            read = None
        elif read > today:
            problems.append(f'{where}: read {read} is after today, {today}')
        if name in entries:
            problems.append(f'{where} is listed twice')
        entries[name] = (version, read)
    projects = {}
    raw = data.get('project', [])
    if not isinstance(raw, list):
        problems.append(f'{FILE}: `project` must be an array of tables, [[project]]')
        raw = []
    for i, p in enumerate(raw, 1):
        got = load_project(i, p, today, problems)
        if got is None:
            continue
        name, fields = got
        if name in entries or name in projects:
            problems.append(f'{FILE}: {name} is listed twice')
        projects[name] = fields
    others = data.get('other-names', [])
    if not isinstance(others, list) or not all(isinstance(o, str) for o in others):
        problems.append(f'{FILE}: other-names must be a list of strings')
        others = []
    for o in others:
        if o in entries or o in projects:
            problems.append(f'{FILE}: {o} is both listed for comparison and in other-names')
    if len(set(others)) != len(others):
        problems.append(f'{FILE}: other-names lists a word twice')
    if not data.get('crate') and not data.get('project'):
        problems.append(f'{FILE} names no [[crate]] and no [[project]]; a comparison section dates '
                        'itself by one of them, so record what it read as a [[crate]] at the version '
                        'read or a [[project]] at its revision, or delete the file and the section')
    return entries, projects, others, page, problems


def cites_revision(revision, text):
    """True when the section's text cites the revision: the tag, or a 7+ character commit prefix."""
    if COMMIT.match(revision):
        return any(revision.startswith(h.lower()) for h in re.findall(r'(?<![0-9A-Fa-f])[0-9a-f]{7,40}(?![0-9A-Fa-f])', text))
    bare = revision[1:] if revision[:1] in 'vV' and revision[1:2].isdigit() else revision
    return any(re.search(r'(?<![\w.-])' + re.escape(t) + r'(?![\w-]|\.\d)', text) for t in {revision, bare})


def check(crate_dir, today, english=None):
    """[findings] for one crate directory; empty when the comparison and the file agree."""
    english = english if english is not None else load_english()
    crate_dir = Path(crate_dir)
    readme = crate_dir / 'README.md'
    listing = crate_dir / FILE
    if not listing.exists():
        section = readme_section(readme.read_text() if readme.is_file() else '')
        if section is not None:
            heading = section[0]
            return [f'the README compares this crate with others (`## {heading}`) and {FILE} is missing: '
                    'list each crate it makes claims about with the version read and the date']
        return []
    entries, projects, others, page, findings = load_file(listing, today)
    if page is None:
        return findings
    source = crate_dir / page
    if page != PAGE_DEFAULT and not source.is_file():
        findings.append(f'{FILE}: {PAGE_KEY} names {page}, which is not in the crate; write that page '
                        f'with a {HEADING_FORM} heading, or remove the key and keep the section in '
                        'the README')
        return findings
    section = readme_section(source.read_text() if source.is_file() else '')
    if section is None:
        if page == PAGE_DEFAULT:
            findings.append(f'{FILE} exists but the README has no {HEADING_FORM} section; delete the '
                            'file or restore the section')
        else:
            findings.append(f'{FILE}: {PAGE_KEY} names {page}, but that page has no '
                            f'{HEADING_FORM} section; write the comparison there, or remove the key')
        return findings
    heading, lines = section
    links, pairs, candidates, words = read_section(heading, lines, english)
    text = ' '.join(lines)
    pairs = [(n, v, w) for n, v, w in pairs if n in entries or not w]
    section_name = 'the section' if page == PAGE_DEFAULT else f'the section in {page}'
    here = os.path.dirname(page)

    def reaches_file(t):
        """True when a link target is the file, named from the crate root or from the page's directory."""
        if t == FILE or BLOB_LINK.match(t):
            return True
        return bool(here) and not re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', t) \
            and os.path.normpath(os.path.join(here, t)) == FILE

    targets = [t.split('#', 1)[0].rstrip('/') for t in links]
    targets = [t for t in targets if t.endswith(FILE) or reaches_file(t)]
    absolute = f'https://github.com/<org>/<repo>/blob/main/{FILE}'
    relative = FILE if page == PAGE_DEFAULT else os.path.relpath(FILE, here)
    if not targets:
        findings.append(f'{section_name} does not link to {FILE}; add a sentence that does, such as '
                        f'"The versions named here are the ones read, on the dates in [`{relative}`]({absolute})."')
    elif not any(reaches_file(t) for t in targets):
        findings.append(f'{section_name} links to {FILE} as {targets[0]}, which is neither the relative '
                        f'`{relative}` nor a GitHub blob link; use `{absolute}`, which works on docs.rs and '
                        'crates.io where a relative link is dead')
    seen_pairs = {(n, v) for n, v, _ in pairs}
    for name, (version, _) in sorted(entries.items()):
        if version and (name, version) not in seen_pairs:
            findings.append(f'{name}: {section_name} never names it with the version read, {version}, as '
                            f'`{name} {version}`')
    for name, version, _ in pairs:
        if name in entries:
            want = entries[name][0]
            if want and version != want:
                findings.append(f'{name} {version}: {section_name} cites a version other than the one '
                                f'{FILE} records as read, {want}')
        elif name in others:
            findings.append(f'{name} {version}: a claim at a version; move {name} from other-names to '
                            'a [[crate]] entry')
        else:
            findings.append(f'{name} {version}: {section_name} cites a crate {FILE} does not list; add a '
                            '[[crate]] entry')
    for name, p in sorted(projects.items()):
        if not re.search(r'(?<![\w-])' + re.escape(name) + r'(?![\w-])', text):
            findings.append(f'{name}: listed as a [[project]] but {section_name} never names it')
        elif p['revision'] and not cites_revision(p['revision'], text):
            shown = p['revision'][:7] if COMMIT.match(p['revision']) else p['revision']
            findings.append(f'{name}: {section_name} never cites the revision read, {shown}; name it '
                            'beside the project')
    cited = {n for n, _, _ in pairs}
    for name in sorted(candidates - set(entries) - set(projects) - set(others) - cited):
        findings.append(f'{name}: {section_name} names it and {FILE} lists it neither as a [[crate]] '
                        'or [[project]] nor in other-names')
    present = words | candidates | cited
    for name in sorted(set(entries) | set(others)):
        if name not in present:
            findings.append(f'{name}: listed in {FILE} but {section_name} no longer names it; delete it')
    return findings


# --------------------------------------------------------------------------------- the weekly run

class NetworkError(Exception):
    pass


class ApiError(Exception):
    pass


def crates_io(name):
    """crates.io's answer for one crate as JSON, None when it does not know the crate, or NetworkError."""
    req = urllib.request.Request(API + name, headers={'User-Agent': AGENT, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise NetworkError(f'crates.io answered {e.code} for {name}') from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise NetworkError(f'crates.io did not answer for {name}: {e}') from e


def assess(name, version, answer):
    """None when the crate is current, else {name, read version, newest, why, links}."""
    if answer is None:
        return {'name': name, 'version': version, 'newest': None,
                'why': 'crates.io does not know this crate'}
    crate = answer.get('crate') or {}
    listed = [v for v in answer.get('versions') or [] if isinstance(v, dict) and 'num' in v]
    live = [v['num'] for v in listed if not v.get('yanked') and SEMVER.match(v['num'])]
    if live:
        newest = max(live, key=semver_key)
    else:
        newest = crate.get('max_version') or ''
    out = {'name': name, 'version': version, 'newest': newest,
           'stable': crate.get('max_stable_version'), 'repository': crate.get('repository')}
    if listed and version not in {v['num'] for v in listed}:
        return dict(out, why=f'crates.io lists no version {version}')
    if newest and SEMVER.match(newest) and newer(newest, version):
        pre = ' (a pre-release)' if '-' in newest.split('+', 1)[0] else ''
        return dict(out, why=f'released {newest}{pre} since')
    return None


def git(*argv, cwd=None):
    """git's stdout, or NetworkError when it fails or takes longer than GIT_SECONDS."""
    cmd = ['git', '-c', f'http.userAgent={AGENT}', *argv]
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    try:
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=GIT_SECONDS,
                              check=False, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NetworkError(f'git {argv[0]} did not finish: {e}') from e
    if done.returncode != 0:
        line = (done.stderr.strip().splitlines() or ['no output'])[-1]
        raise NetworkError(f'git {argv[0]} failed: {line}')
    return done.stdout


def tag_shape(tag):
    return re.sub(r'\d+', '#', tag)


def tag_key(tag):
    return tuple(int(n) for n in re.findall(r'\d+', tag))


def tag_state(revision, listing):
    """None when no newer tag of the revision's shape exists, else why. listing: `git ls-remote` text."""
    tags = {line.split('refs/tags/', 1)[1] for line in listing.splitlines() if 'refs/tags/' in line}
    if revision not in tags:
        return f'the repository has no tag {revision}'
    same = [t for t in tags if tag_shape(t) == tag_shape(revision)]
    newest = max(same, key=tag_key)
    return f'tagged {newest} since' if tag_key(newest) > tag_key(revision) else None


def probe_project(name, project):
    """None when the project is current, else {name, version, why, repository}; or NetworkError."""
    import tempfile
    repository, revision, sub = project['repository'], project['revision'], project['path']
    out = {'name': name, 'version': revision if not COMMIT.match(revision) else revision[:12],
           'repository': repository, 'project': True}
    if not COMMIT.match(revision):
        why = tag_state(revision, git('ls-remote', '--tags', '--refs', repository))
        return dict(out, why=why) if why else None
    with tempfile.TemporaryDirectory() as d:
        git('clone', '--quiet', '--bare', '--filter=blob:none', '--single-branch', repository, d)
        try:
            git('cat-file', '-e', revision + '^{commit}', cwd=d)
            git('merge-base', '--is-ancestor', revision, 'HEAD', cwd=d)
        except NetworkError:
            return dict(out, why='the commit read is no longer on the default branch')
        since = git('rev-list', '-n', '1', f'{revision}..HEAD', *(['--', sub] if sub else []), cwd=d)
    if since.strip():
        return dict(out, why=f'{sub} changed since' if sub else 'new commits since')
    return None


def crate_key(manifest_path):
    key = (manifest_path or '').strip()
    while key.startswith('./'):
        key = key[2:]
    return key or 'Cargo.toml'


def marker(manifest_path):
    return f'<!-- compared-crates: {crate_key(manifest_path)} -->'


def triage_text(body, manifest_path):
    """The triage text of an issue body, or None when no line of the body is the marker.

    It is the text above the marker line, then any text between the marker line and the rendered
    paragraph, which starts `The [README](`. A body without that paragraph gives only the text
    above the marker. Lines are compared after CRLF is read as LF.
    """
    lines = (body or '').replace('\r\n', '\n').split('\n')
    key = marker(manifest_path)
    if key not in lines:
        return None
    at = lines.index(key)
    rest = lines[at + 1:]
    end = next((n for n, line in enumerate(rest) if line.startswith('The [README](')), 0)
    between = '\n'.join(rest[:end]).strip('\n')
    return ''.join(line + '\n' for line in lines[:at]) + (between + '\n\n' if between else '')


def title(manifest_path):
    key = crate_key(manifest_path)
    where = '' if key == 'Cargo.toml' else f' of {key.rsplit("/Cargo.toml", 1)[0]}'
    return f'The README{where} compares with crates that have released since it was read'


def render(behind, entries, manifest_path, repository, branch, projects=None):
    key = crate_key(manifest_path)
    crate_dir = '' if key == 'Cargo.toml' else key.rsplit('Cargo.toml', 1)[0]
    base = f'https://github.com/{repository}/blob/{branch}/{crate_dir}'
    lines = [marker(manifest_path), '',
             f'The [README]({base}README.md)\'s `## {HEADING} ...` section makes claims about the '
             f'crates and projects below at the versions [`{FILE}`]({base}{FILE}) records, and '
             'each has moved '
             'since. Re-read each at its newest version, correct what the README says of it, and '
             f'record the version and the date read in `{FILE}` and beside its name in the README. '
             'The weekly run closes this issue when no crate is behind.', '',
             '| compared | read | on | now | where to read |', '| --- | --- | --- | --- | --- |']
    for b in sorted(behind, key=lambda b: b['name']):
        name = b['name']
        if b.get('project'):
            read = (projects or {}).get(name, {}).get('read')
            lines.append(f'| {name} | {b["version"]} | {read or "?"} | {b["why"]} | '
                         f'[repository]({b["repository"]}) |')
            continue
        read = entries.get(name, (None, None))[1]
        places = [f'[versions](https://crates.io/crates/{name}/versions)']
        if b.get('repository'):
            places.append(f'[repository]({b["repository"]})')
        if b.get('newest') and b.get('version') and b.get('repository'):
            places.append(f'[docs.rs](https://docs.rs/{name}/{b["newest"]})')
        lines.append(f'| `{name}` | {b["version"]} | {read or "?"} | {b["why"]} | {", ".join(places)} |')
    return '\n'.join(lines) + '\n'


def gh_api(method, path, body=None):
    cmd = ['gh', 'api', '-X', method, path]
    if body is not None:
        cmd += ['--input', '-']
    try:
        done = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                              capture_output=True, text=True, check=False)
    except OSError as e:
        raise ApiError(f'gh did not start: {e}') from e
    if done.returncode != 0:
        lines = (done.stderr or done.stdout or 'no output').strip().splitlines() or ['no output']
        raise ApiError(f'{method} {path}: {lines[0]}')
    return json.loads(done.stdout) if done.stdout.strip() else None


def find_issue(api, repository, manifest_path):
    mine, page = [], 1
    while True:
        got = api('GET', f'repos/{repository}/issues?labels={LABEL}&state=open&per_page=100'
                  f'&page={page}') or []
        mine += [i for i in got if 'pull_request' not in i
                 and triage_text(i.get('body'), manifest_path) is not None]
        if len(got) < 100:
            break
        page += 1
    return min(mine, key=lambda i: i['number']) if mine else None


def ensure_label(api, repository):
    try:
        api('GET', f'repos/{repository}/labels/{LABEL}')
    except ApiError:
        try:
            api('POST', f'repos/{repository}/labels',
                {'name': LABEL, 'color': LABEL_COLOR, 'description': LABEL_DESCRIPTION})
        except ApiError as e:
            print(f'==> label {LABEL} not created ({e}); the issue names it anyway')


def file_issue(api, args, behind, entries, projects=None):
    """What the run's findings ask of the issue. Returns a line saying what was done."""
    repository, manifest = args.repository, args.manifest_path
    issue = find_issue(api, repository, manifest)
    if not behind:
        if issue is None:
            return 'no crate is behind, and no issue is open'
        n = issue['number']
        api('POST', f'repos/{repository}/issues/{n}/comments',
            {'body': f'[This run]({args.run_url}) finds every crate the comparison names at the '
                     'version read, or none newer. Closing.'})
        api('PATCH', f'repos/{repository}/issues/{n}', {'state': 'closed', 'state_reason': 'completed'})
        return f'closed issue #{n}'
    rendered = render(behind, entries, manifest, repository, args.branch, projects)
    if issue is None:
        ensure_label(api, repository)
        made = api('POST', f'repos/{repository}/issues',
                   {'title': title(manifest), 'body': rendered, 'labels': [LABEL]})
        number = made['number']
        native_priority.set_priority(api, repository, number, 'medium',
                                     'filed by the weekly compared-crates run')
        return f'opened issue #{number}'
    n = issue['number']
    current = (issue.get('body') or '').replace('\r\n', '\n')
    body = (triage_text(current, manifest) or '') + rendered
    if current == body:
        return f'issue #{n} already lists these crates; left as it is'
    api('PATCH', f'repos/{repository}/issues/{n}', {'title': title(manifest), 'body': body})
    api('POST', f'repos/{repository}/issues/{n}/comments',
        {'body': f'[This run]({args.run_url}) changed the list above.'})
    return f'updated issue #{n}'


def weekly(args, fetch=crates_io, api=gh_api, pause=PAUSE_SECONDS, probe=None):
    listing = Path(args.crate_dir) / FILE
    if not listing.exists():
        print(f'==> compared crates: no {FILE}; the README compares with no other crate')
        return 0
    probe = probe or probe_project
    entries, projects, _, _, problems = load_file(listing, datetime.datetime.now(datetime.timezone.utc).date())
    if problems:
        for p in problems:
            print(f'::warning::compared crates: {p}')
    behind = []
    try:
        for i, (name, (version, _)) in enumerate(sorted(entries.items())):
            if version is None:
                continue
            if i and pause:
                time.sleep(pause)
            found = assess(name, version, fetch(name))
            print(f'==> {name} {version}: {found["why"] if found else "current"}')
            if found:
                behind.append(found)
        for name, project in sorted(projects.items()):
            if not project['repository'] or not project['revision']:
                continue
            found = probe(name, project)
            print(f'==> {name} {project["revision"]}: {found["why"] if found else "current"}')
            if found:
                behind.append(found)
    except NetworkError as e:
        print(f'::notice::compared crates: skipped, {e}. The issue is left as it is; next week\'s run '
              'asks again.')
        return 0
    if args.summary:
        with open(args.summary, 'a') as f:
            f.write(f'### compared crates: {len(behind)} of {len(entries) + len(projects)} behind\n\n')
            for b in behind:
                f.write(f'- `{b["name"]}` read at {b["version"]}: {b["why"]}\n')
    if not args.file_issue:
        print('==> compared crates: report only (no --file-issue)')
        return 0
    try:
        print(f'==> compared crates: {file_issue(api, args, behind, entries, projects)}')
    except ApiError as e:
        print(f'::warning::compared crates: issue not filed ({e}). The caller\'s weekly job grants '
              '`issues: write` for this.')
    except Exception as e:  # noqa: BLE001 - a fault in filing must never turn the run red
        print(f'::warning::compared crates: issue not filed ({type(e).__name__}: {e})')
    return 0


# ------------------------------------------------------------------------------------------- main

def parser():
    p = argparse.ArgumentParser(prog='compared_crates.py')
    p.add_argument('command', choices=('check', 'weekly'))
    p.add_argument('--crate-dir', default='.')
    p.add_argument('--today', default='')
    p.add_argument('--manifest-path', default='Cargo.toml')
    p.add_argument('--repository', default='')
    p.add_argument('--branch', default='main')
    p.add_argument('--run-url', default='')
    p.add_argument('--file-issue', action='store_true')
    p.add_argument('--summary', default='')
    return p


def main(argv, fetch=crates_io, api=gh_api, pause=PAUSE_SECONDS, probe=None):
    if '--selftest' in argv[1:]:
        return selftest()
    args = parser().parse_args(argv[1:])
    if args.command == 'weekly':
        return weekly(args, fetch=fetch, api=api, pause=pause, probe=probe)
    today = (datetime.date.fromisoformat(args.today) if args.today
             else datetime.datetime.now(datetime.timezone.utc).date())
    findings = check(args.crate_dir, today)
    for f in findings:
        print(f'compared_crates: {f}', file=sys.stderr)
    if findings:
        print(f'compared_crates: {len(findings)} finding(s). {FILE} names each crate or project the '
              'README\'s comparison makes claims about, at the version or revision read; '
              'helpers/compared_crates.py says how.', file=sys.stderr)
        return 1
    print('compared_crates: ok')
    return 0


def selftest():
    import contextlib
    import io
    import tempfile
    ok = True
    record = 'Priority set to medium: filed by the weekly compared-crates run.'

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    today = datetime.date(2026, 12, 1)
    english = load_english()
    for token in ('pre-release', 'pre-releases', 'fixed-capacity'):
        expect(f'is_word {token}', is_word(token, english), True)
    fenced = '````\n```\n````\n## How it differs from fatfs\n\nfatfs 0.3.6 is compared.\n'
    expect('a four-backtick fence keeps a shorter run inside and reads the section after it',
           readme_section(fenced), ('How it differs from fatfs', ['', 'fatfs 0.3.6 is compared.', '']))
    fenced_long = '````\n```\n`````\n## How it differs from fatfs\n\nfatfs 0.3.6 is compared.\n'
    expect('a longer run of the same mark closes a four-backtick fence',
           readme_section(fenced_long), ('How it differs from fatfs', ['', 'fatfs 0.3.6 is compared.', '']))
    expect('a run of the other mark does not close a fence',
           readme_section('```\n~~~\n## How it differs from fatfs\n```\n'), None)

    good_readme = '''# demo

## BUGS

- None known.

## How it differs from fatfs, slab and slots

fatfs 0.3.6 builds under `no_std` only through `core_io`, and `lamfat` 0.4.3 is its main branch.
`slab` 0.4.12 has no generations; `slots` 0.4.0 has a `take` and a `try_read`. The stable
[`x86_64`](https://crates.io/crates/x86_64) 0.15.5 has `VirtAddr`. Version 0.68.0 of a tool is
prose, and so is a release that is 2.5.0.

The versions named here are the ones read, on the dates in [`docs/compared-crates.toml`](docs/compared-crates.toml).

```text
## How it differs from nothing, inside a fence
```

## License
'''
    good_file = '''other-names = ["core_io"]

[[crate]]
name = "fatfs"
version = "0.3.6"
read = 2026-11-29

[[crate]]
name = "lamfat"
version = "0.4.3"
read = 2026-11-29

[[crate]]
name = "slab"
version = "0.4.12"
read = 2026-12-01

[[crate]]
name = "slots"
version = "0.4.0"
read = 2026-11-08

[[crate]]
name = "x86_64"
version = "0.15.5"
read = 2026-11-08
'''

    def crate(readme, listing=None):
        d = Path(tempfile.mkdtemp())
        (d / 'README.md').write_text(readme)
        if listing is not None:
            (d / 'docs').mkdir()
            (d / FILE).write_text(listing)
        return d

    def run(readme, listing=None):
        return check(crate(readme, listing), today, english)

    expect('good: no finding', run(good_readme, good_file), [])
    expect('no section, no file: nothing to check', run('# demo\n\n## BUGS\n'), [])
    expect('section without file', len(run(good_readme)), 1)
    expect('section without file names the file', FILE in run(good_readme)[0], True)
    expect('file without section', 'has no' in ' '.join(run('# demo\n', good_file)), True)

    def one(readme, listing, needle, label):
        got = run(readme, listing)
        expect(label, any(needle in f for f in got), True)
        if not any(needle in f for f in got):
            print(f'  findings were: {got}', file=sys.stderr)

    one(good_readme.replace('fatfs 0.3.6', 'fatfs 0.3.7'), good_file, 'fatfs 0.3.7',
        'a README version that disagrees with the file')
    one(good_readme, good_file.replace('"0.3.6"', '"0.3.7"'), 'never names it with the version read',
        'a file version that the README does not cite')
    one(good_readme.replace('has no generations', 'has no generations, unlike `thunderdome`'),
        good_file, 'thunderdome', 'a new crate in backticks without a version')
    one(good_readme.replace('has no generations', 'has no generations, unlike slotmap'),
        good_file, 'slotmap', 'a new bare crate without a version')
    one(good_readme.replace('has no generations', 'has no generations, unlike `generational-arena` 0.2.9'),
        good_file, 'generational-arena 0.2.9', 'a new crate cited with a version')
    one(good_readme.replace('fatfs, slab and slots', 'fatfs, slab, slots and coca'), good_file, 'coca',
        'a crate named only in the heading')
    one(good_readme.replace('`core_io`', 'core_io'), good_file.replace('other-names = ["core_io"]',
        'other-names = []'), 'core_io', 'a snake-case word in prose is a candidate when unlisted')
    one(good_readme, good_file.replace('other-names = ["core_io"]', 'other-names = ["core_io", "zzq"]'),
        'zzq', 'an other-name the section dropped')
    one(good_readme.replace('through `core_io`', 'through core_io 0.1.0'), good_file,
        'move core_io', 'an other-name cited at a version')
    one(good_readme.replace('[`docs/compared-crates.toml`](docs/compared-crates.toml)', 'a file'),
        good_file, 'does not link', 'the section must link to the file')
    rel = '[`docs/compared-crates.toml`](docs/compared-crates.toml)'
    blob = 'https://github.com/o/r/blob/main/docs/compared-crates.toml'
    expect('the relative link passes', run(good_readme, good_file), [])
    for ref_and_dir in ('main', 'v1.2.3', 'HEAD', 'main/crates/x'):
        link = f'[`docs/compared-crates.toml`](https://github.com/o/r/blob/{ref_and_dir}/docs/compared-crates.toml)'
        expect(f'the absolute link on {ref_and_dir} passes', run(good_readme.replace(rel, link), good_file), [])
    expect('an absolute link with a fragment passes',
           run(good_readme.replace(rel, f'[`docs/compared-crates.toml`]({blob}#top)'), good_file), [])
    one(good_readme.replace(rel, '[`docs/compared-crates.toml`](https://example.com/docs/compared-crates.toml)'),
        good_file, 'neither the relative', 'an absolute link away from GitHub blob')
    one(good_readme.replace(rel, '[`docs/compared-crates.toml`](https://github.com/o/r/raw/main/docs/compared-crates.toml)'),
        good_file, 'neither the relative', 'a raw link')
    # The comparison on a page of its own: `comparison-section-file` names it and the README is free
    # to be a crate page. Absent, the README is read as before; misnamed, the page is refused.
    page_path = 'docs/how-it-differs.md'
    page_text = '''# How this crate differs

## How it differs from fatfs, slab and slots

fatfs 0.3.6 builds under `no_std` only through `core_io`, and `lamfat` 0.4.3 is its main branch.
`slab` 0.4.12 has no generations; `slots` 0.4.0 has a `take` and a `try_read`. The stable
[`x86_64`](https://crates.io/crates/x86_64) 0.15.5 has `VirtAddr`.

The versions named here are the ones read, on the dates in [`docs/compared-crates.toml`](compared-crates.toml).
'''
    pointer_readme = '''# demo

## How it differs from other crates

The comparison moved whole to [a page of its own](docs/how-it-differs.md), where each crate is
named at the version read.

## License
'''
    keyed_file = f'{PAGE_KEY} = "{page_path}"\n' + good_file

    def page_run(readme, listing, body=page_text):
        d = crate(readme, listing)
        (d / page_path).parent.mkdir(parents=True, exist_ok=True)
        (d / page_path).write_text(body)
        return check(d, today, english)

    expect('no key: the README is read, not the page beside it',
           [f for f in page_run(pointer_readme, good_file)
            if 'never names it with the version read' in f] != [], True)
    expect('the key: the page it names carries the comparison under h2',
           page_run(pointer_readme, keyed_file), [])
    # A page that is itself the comparison heads it at h1, with no second heading above it.
    h1_page = page_text.replace('# How this crate differs\n\n', '')
    expect('the key: the page reads the comparison headed at h1',
           page_run(pointer_readme, keyed_file, body=h1_page), [])
    expect('an h1 section ends at the next heading',
           page_run(pointer_readme, keyed_file,
                    body=h1_page + '\n## Later\n\n`latercrate` 1.0.0 appears past the section.\n'), [])
    expect('a page with neither heading is refused, naming the page',
           [f for f in page_run(pointer_readme, keyed_file, body='# Something else\n\nProse.\n')
            if page_path in f and HEADING in f] != [], True)
    expect('the key: the absolute link passes from the page too',
           page_run(pointer_readme, keyed_file,
                    body=page_text.replace('](compared-crates.toml)', f']({blob})')), [])
    gone = page_run(pointer_readme, f'{PAGE_KEY} = "docs/gone.md"\n' + good_file)
    expect('a page the key names and that is missing is refused, naming the page and the key',
           (gone != [], [f for f in gone if 'docs/gone.md' in f and PAGE_KEY in f] != []), (True, True))
    dropped = page_run(pointer_readme, keyed_file, body=page_text.replace('fatfs 0.3.6', 'fatfs'))
    expect('a crate the file lists and the page drops is refused, naming the page',
           [f for f in dropped if f.startswith('fatfs: ') and page_path in f
            and 'never names it with the version read' in f] != [], True)
    expect('a page outside the crate is refused',
           [f for f in page_run(pointer_readme, f'{PAGE_KEY} = "/etc/passwd"\n' + good_file)
            if PAGE_KEY in f and 'Markdown file' in f] != [], True)
    one(good_readme, good_file + '\n[[crate]]\nname = "gone"\nversion = "1.0.0"\nread = 2026-11-01\n',
        'no longer names it', 'an entry the README dropped')
    one(good_readme, good_file.replace('read = 2026-12-01', 'read = 2026-12-02'), 'after today',
        'a read date in the future')
    one(good_readme, good_file.replace('read = 2026-12-01', 'read = "2026-12-01"'), 'not a TOML date',
        'a read date as a string')
    one(good_readme, good_file.replace('"0.4.12"', '"0.4"'), 'not a semantic version',
        'a version that is not semantic')
    one(good_readme, good_file + '\n[[crate]]\nname = "slab"\nversion = "0.4.12"\nread = 2026-12-01\n',
        'listed twice', 'a crate listed twice')
    one(good_readme, good_file.replace('name = "fatfs"', 'name = "fatfs"\nnote = "x"'),
        'exactly name, version and read', 'an unknown key in an entry')
    one(good_readme, 'nonsense = [\n', 'does not parse', 'a file that does not parse')
    one(good_readme.replace('fatfs, slab and slots', 'fatfs, slab, slots and num-traits').replace(
        'has no generations', 'has no generations, as num-traits 0.2.19 has none'), good_file +
        '\n[[crate]]\nname = "num-traits"\nversion = "0.2.18"\nread = 2026-11-01\n', 'num-traits 0.2.19',
        'a crate whose name is English words is still read at its version')
    # Projects not on crates.io.
    sha = '0123456789abcdef0123456789abcdef01234567'
    project_readme = good_readme.replace('prose, and so is a release that is 2.5.0.',
        'prose, and so is a release that is 2.5.0. Redox `nvmed` at drivers commit `0123456`\nqueues '
        'its own commands, and Linux 6.18 owns the whole path.')
    project_file = good_file + f'''
[[project]]
name = "nvmed"
repository = "https://gitlab.example.org/redox/drivers.git"
revision = "{sha}"
path = "storage/nvmed"
read = 2026-12-01

[[project]]
name = "Linux"
repository = "https://git.example.org/linux.git"
revision = "v6.18"
read = 2026-12-01
'''
    expect('projects: no finding', run(project_readme, project_file), [])
    expect('a project cited by a short release tag: no finding',
           run(project_readme.replace('Linux 6.18', 'Linux v6.18'), project_file), [])
    one(project_readme.replace('`0123456`', '`0123457`'), project_file, 'never cites the revision read, 0123456',
        'a project whose commit the section does not cite')
    one(project_readme.replace('Linux 6.18', 'Linux 6.17'), project_file, 'never cites the revision read, v6.18',
        'a project whose tag the section does not cite')
    one(project_readme.replace('Linux 6.18 owns', 'it owns'), project_file, 'Linux: listed as a [[project]]',
        'a project the section no longer names')
    one(project_readme, project_file.replace('revision = "v6.18"', 'revision = "v6.18"\npath = "drivers"'),
        'beside a commit revision', 'a path beside a tag')
    one(project_readme, project_file.replace(f'revision = "{sha}"', 'revision = "0123456"'),
        'neither a full 40-character commit', 'a short commit')
    one(project_readme, project_file.replace('repository = "https://git.example.org/linux.git"',
        'repository = "git@example.org:linux.git"'), 'not an https URL', 'a repository git cannot clone anonymously')
    one(project_readme, project_file.replace('name = "nvmed"', 'name = "nvmed"\nversion = "1.0.0"'),
        'it wants name, repository, revision and read', 'a crate key in a project')
    one(project_readme, project_file.replace('other-names = ["core_io"]', 'other-names = ["core_io", "nvmed"]'),
        'both listed for comparison and in other-names', 'a project also in other-names')
    one(project_readme.replace('`nvmed`', 'nvmed'), project_file.replace('name = "nvmed"', 'name = "nvmed2"'),
        'nvmed: the section names it', 'a crate-shaped project name the file does not list')
    # A section that names no crate peer dates itself by the project it read, and one that names
    # nothing at all is refused: an empty list is not a pass.
    only_readme = '''# demo

## How it differs from Linux

Linux 6.18 owns the whole path.

The versions named here are the ones read, on the dates in [`docs/compared-crates.toml`](docs/compared-crates.toml).

## License
'''
    only_file = '''[[project]]
name = "Linux"
repository = "https://git.example.org/linux.git"
revision = "v6.18"
read = 2026-12-01
'''
    expect('a project-only file dates the section', run(only_readme, only_file), [])
    empty_run = run(only_readme, 'other-names = []\n')
    expect('a file with no crate and no project is refused',
           (len(empty_run), 'names no [[crate]] and no [[project]]' in ' '.join(empty_run)), (1, True))
    expect('an empty file is refused the same way',
           [f for f in run(only_readme, '') if 'names no [[crate]] and no [[project]]' in f] != [], True)
    tags = '\n'.join(f'x\trefs/tags/{t}' for t in ('v6.17', 'v6.18', 'v6.19-rc1', 'v6.9', 'show'))
    expect('a tag with nothing newer of its shape', tag_state('v6.18', tags), None)
    expect('a candidate tag does not count against a release', tag_state('v6.18', tags + '\nx\trefs/tags/v6.19-rc2'), None)
    expect('a newer release tag', tag_state('v6.18', tags + '\nx\trefs/tags/v6.19'), 'tagged v6.19 since')
    expect('numbers compare as numbers', tag_state('v6.9', tags), 'tagged v6.18 since')
    expect('a candidate read moves on to the next candidate', tag_state('v6.19-rc1', tags + '\nx\trefs/tags/v6.19-rc2'),
           'tagged v6.19-rc2 since')
    expect('a tag that is gone', tag_state('v6.16', tags), 'the repository has no tag v6.16')
    expect('a tag cited without its v', cites_revision('v6.18', 'Linux 6.18 owns'), True)
    expect('a tag is not cited by a longer version', cites_revision('v6.18', 'Linux 6.18.1 owns'), False)
    expect('a commit cited by its prefix', cites_revision(sha, 'commit 0123456789a here'), True)
    expect('a commit prefix under seven is not a citation', cites_revision(sha, 'commit 012345 here'), False)

    expect('a sentence-final version keeps its period out',
           [p[:2] for p in read_section(HEADING + ' x', ['the `slots` 0.4.0.'], english)[1]],
           [('slots', '0.4.0')])
    expect('a pre-release version is read whole',
           [p[:2] for p in read_section(HEADING + ' x', ['hadris-fat 3.0.0-rc.4, a release'], english)[1]],
           [('hadris-fat', '3.0.0-rc.4')])
    expect('a version across a line break pairs with its name',
           [p[:2] for p in read_section(HEADING + ' x', ['read `slots`', '0.4.0 here'], english)[1]],
           [('slots', '0.4.0')])

    # Versions.
    expect('patch newer', newer('0.9.4', '0.9.3'), True)
    expect('equal is not newer', newer('1.0.0', '1.0.0'), False)
    expect('release beats its candidate', newer('3.0.0', '3.0.0-rc.4'), True)
    expect('candidate numbers compare as numbers', newer('3.0.0-rc.10', '3.0.0-rc.4'), True)
    expect('numeric pre-release fields', newer('1.0.0-alpha.10', '1.0.0-alpha.9'), True)
    expect('older stable is not newer than a candidate', newer('2.5.0', '3.0.0-rc.4'), False)
    expect('build metadata ignored', newer('1.0.0+b', '1.0.0+a'), False)

    def answer(*nums, yanked=(), repository='https://example.org/r'):
        return {'crate': {'max_version': nums[-1] if nums else '', 'max_stable_version': None,
                          'repository': repository},
                'versions': [{'num': n, 'yanked': n in yanked} for n in nums]}
    expect('current', assess('a', '0.9.3', answer('0.9.2', '0.9.3')), None)
    expect('behind', assess('a', '0.9.3', answer('0.9.3', '0.9.4'))['why'], 'released 0.9.4 since')
    expect('a yanked newer version is not a release', assess('a', '0.9.3', answer('0.9.3', '0.9.4',
                                                                                  yanked={'0.9.4'})), None)
    expect('a newer pre-release counts', assess('a', '0.15.5', answer('0.15.5', '0.16.0-rc.0'))['why'],
           'released 0.16.0-rc.0 (a pre-release) since')
    expect('an unknown crate', assess('a', '1.0.0', None)['why'], 'crates.io does not know this crate')
    expect('a version read that crates.io lacks', assess('a', '1.0.1', answer('1.0.0'))['why'],
           'crates.io lists no version 1.0.1')

    # The weekly run, against stand-ins for crates.io and the GitHub API.
    class Fake:
        def __init__(self, refuse=()):
            self.issues, self.labels, self.refuse = {}, set(), set(refuse)

        def __call__(self, method, path, body=None):
            if path == 'graphql':
                query = (body or {}).get('query')
                variables = (body or {}).get('variables') or {}
                if query == native_priority.PRIORITY_QUERY:
                    full = f"{variables['owner']}/{variables['name']}"
                    field = {'id': 'FIELD_PRIORITY', 'name': 'Priority',
                             'options': [{'id': 'OPT_' + option.upper(), 'name': option}
                                         for option in ('Urgent', 'High', 'Medium', 'Low')]}
                    return {'data': {
                        'organization': {'issueFields': {'nodes': [field]}},
                        'repository': {'issue': {'id': f"I_{full}#{variables['number']}"}}}}
                if query == native_priority.SET_PRIORITY_MUTATION:
                    _, _, number = variables['issue'][len('I_'):].rpartition('#')
                    option = variables['option']
                    level = (option[len('OPT_'):].capitalize()
                             if option.startswith('OPT_') else option)
                    self.issues[int(number)]['priority'] = level
                    return {}
                raise ApiError(f'unexpected query: {query}')
            if method in self.refuse:
                raise ApiError(f'{method} {path}: HTTP 403: Resource not accessible by integration')
            parts = path.split('?')[0].split('/')
            if parts[3] == 'labels':
                if method == 'GET':
                    if parts[4] not in self.labels:
                        raise ApiError('HTTP 404')
                    return {}
                self.labels.add(body['name'])
                return {}
            if method == 'GET':
                page = int(path.rsplit('page=', 1)[1])
                listed = [i for i in sorted(self.issues.values(), key=lambda i: i['number'])
                          if i['state'] == 'open' and LABEL in i.get('labels', [])]
                return listed[(page - 1) * 100:page * 100]
            if len(parts) == 4:
                n = max(self.issues, default=0) + 1
                self.issues[n] = dict(body, number=n, state='open', comments=[], priority=None)
                return {'number': n}
            n = int(parts[4])
            if len(parts) == 6:
                self.issues[n]['comments'].append(body['body'])
                return {}
            self.issues[n].update(body)
            return {}

    registry = {'fatfs': answer('0.3.6'), 'lamfat': answer('0.4.3'), 'slab': answer('0.4.12'),
                'slots': answer('0.4.0'), 'x86_64': answer('0.15.5')}

    def fetch(name):
        got = registry[name]
        if isinstance(got, Exception):
            raise got
        return got

    d = crate(good_readme, good_file)

    def go(api, *extra, manifest='Cargo.toml'):
        argv = ['compared_crates.py', 'weekly', '--crate-dir', str(d), '--repository', 'o/r',
                '--run-url', 'https://github.com/o/r/actions/runs/7', '--manifest-path', manifest, *extra]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(argv, fetch=fetch, api=api, pause=0)
        return rc, out.getvalue()

    fake = Fake()
    rc, out = go(fake, '--file-issue')
    expect('all current: nothing opened', (rc, 'no issue is open' in out, len(fake.issues)), (0, True, 0))
    registry['slots'] = answer('0.4.0', '0.5.0')
    rc, out = go(fake)
    expect('report only: no issue', (rc, len(fake.issues), 'report only' in out), (0, 0, True))
    rc, out = go(fake, '--file-issue')
    expect('behind: opened with Priority Medium',
           ('opened issue #1' in out, fake.issues[1]['labels'], fake.issues[1].get('priority'),
            fake.issues[1]['comments']),
           (True, [LABEL], 'Medium', [record]))
    expect('body names the crate and both versions',
           all(s in fake.issues[1]['body'] for s in ('`slots`', '0.4.0', 'released 0.5.0 since',
                                                     '2026-11-08', marker('Cargo.toml'))), True)
    rc, out = go(fake, '--file-issue')
    expect('the same list next week: no comment, no rewrite',
           ('left as it is' in out, fake.issues[1]['comments']), (True, [record]))
    registry['fatfs'] = answer('0.3.6', '0.4.0')
    rc, out = go(fake, '--file-issue')
    expect('the list grows: rewritten with one comment',
           ('updated issue #1' in out, len(fake.issues[1]['comments']), '`fatfs`' in fake.issues[1]['body']),
           (True, 2, True))
    rc, out = go(fake, '--file-issue', manifest='member/Cargo.toml')
    expect('another crate of the repository: its own issue', ('opened issue #2' in out, len(fake.issues)),
           (True, 2))
    registry['lamfat'] = NetworkError('crates.io did not answer for lamfat: no route')
    rc, out = go(fake, '--file-issue')
    expect('network failure: a notice, exit 0, issue untouched',
           (rc, '::notice::' in out, len(fake.issues[1]['comments'])), (0, True, 2))
    registry.update(lamfat=answer('0.4.3'), slots=answer('0.4.0'), fatfs=answer('0.3.6'))
    rc, out = go(fake, '--file-issue')
    expect('all current again: closed with a comment',
           ('closed issue #1' in out, fake.issues[1]['state'], len(fake.issues[1]['comments'])),
           (True, 'closed', 3))
    expect('the other crate stays open', fake.issues[2]['state'], 'open')
    registry['slots'] = answer('0.4.0', '0.5.0')
    denied = Fake(refuse={'POST', 'PATCH'})
    rc, out = go(denied, '--file-issue')
    expect('not granted: a warning naming the permission, exit 0',
           (rc, '::warning::' in out, 'issues: write' in out), (0, True, True))

    # A triaged issue: the marker line sits below the triage fields. find_issue finds it, and a
    # weekly run rewrites only its marker block and closes it when its row lands.
    triage = ('**Customer:** the maintainer triaging a compared-crates issue\n'
              '**Driver:** triage moves the marker below the six fields\n'
              '**Scope:** helpers/compared_crates.py\n'
              '**Acceptance:** a triaged issue is found, updated and closed\n'
              '**Dependencies:** none\n\n')
    old_block = render([{'name': 'slots', 'version': '0.4.0', 'why': 'released 0.4.1 since'}],
                       {'slots': ('0.4.0', datetime.date(2026, 11, 8))},
                       'Cargo.toml', 'o/r', 'main')
    look = Fake()
    look.issues[3] = {'number': 3, 'state': 'open', 'labels': [LABEL], 'comments': [],
                      'body': triage + old_block}
    found = find_issue(look, 'o/r', 'Cargo.toml')
    expect('find_issue finds a triaged issue by its marker line',
           found['number'] if found else None, 3)
    expect('find_issue does not take another crate\'s marker',
           find_issue(look, 'o/r', 'member/Cargo.toml'), None)
    quoted = Fake()
    quoted.issues[4] = {'number': 4, 'state': 'open', 'labels': [LABEL], 'comments': [],
                        'body': 'The marker `<!-- compared-crates: Cargo.toml -->` is missing.\n'}
    expect('find_issue wants the marker on a line of its own',
           find_issue(quoted, 'o/r', 'Cargo.toml'), None)

    registry.update(fatfs=answer('0.3.6'), lamfat=answer('0.4.3'), slab=answer('0.4.12'),
                    slots=answer('0.4.0', '0.5.0'), x86_64=answer('0.15.5'))
    triaged = Fake()
    triaged.issues[1] = {'number': 1, 'state': 'open', 'labels': [LABEL], 'comments': [],
                         'body': triage + old_block}
    rc, out = go(triaged, '--file-issue')
    expect('triaged issue: marker block rewritten, triage text kept',
           ('updated issue #1' in out, len(triaged.issues),
            triaged.issues[1]['body'].startswith(triage),
            'released 0.4.1 since' not in triaged.issues[1]['body'],
            'released 0.5.0 since' in triaged.issues[1]['body'],
            len(triaged.issues[1]['comments'])),
           (True, 1, True, True, True, 1))
    kept = triaged.issues[1]['body']
    rc, out = go(triaged, '--file-issue')
    expect('triaged issue unchanged: left as it is, no new comment',
           ('left as it is' in out, triaged.issues[1]['body'] == kept,
            len(triaged.issues[1]['comments'])), (True, True, 1))
    head = marker('Cargo.toml') + '\n'
    below = Fake()
    below.issues[1] = {'number': 1, 'state': 'open', 'labels': [LABEL], 'comments': [],
                       'body': head + triage + old_block[len(head) + 1:]}
    rc, out = go(below, '--file-issue')
    expect('triage text between the marker and the paragraph: kept, moved above the marker',
           ('updated issue #1' in out, below.issues[1]['body'] == kept), (True, True))
    registry['slots'] = answer('0.4.0')
    rc, out = go(triaged, '--file-issue')
    expect('triaged issue closed when its row lands, triage text kept',
           ('closed issue #1' in out, triaged.issues[1]['state'],
            triaged.issues[1]['body'] == kept, len(triaged.issues[1]['comments'])),
           (True, 'closed', True, 2))

    pd = crate(project_readme, project_file)
    probes = {'nvmed': None, 'Linux': None}

    def probe(name, project):
        got = probes[name]
        if isinstance(got, Exception):
            raise got
        return got and {'name': name, 'version': project['revision'][:12], 'repository': project['repository'],
                        'project': True, 'why': got}
    pfake = Fake()

    def pgo(*extra):
        argv = ['compared_crates.py', 'weekly', '--crate-dir', str(pd), '--repository', 'o/p',
                '--run-url', 'https://github.com/o/p/actions/runs/8', *extra]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(argv, fetch=fetch, api=pfake, pause=0, probe=probe)
        return rc, out.getvalue()
    registry['slots'] = answer('0.4.0')
    rc, out = pgo('--file-issue')
    expect('projects current: nothing opened', (rc, len(pfake.issues)), (0, 0))
    probes['nvmed'] = 'storage/nvmed changed since'
    rc, out = pgo('--file-issue')
    expect('a project behind: opened with Priority Medium',
           ('opened issue #1' in out, '| nvmed | 0123456789ab | 2026-12-01 | storage/nvmed changed since | '
            '[repository](https://gitlab.example.org/redox/drivers.git) |' in pfake.issues[1]['body'],
            pfake.issues[1].get('priority')),
           (True, True, 'Medium'))
    probes['Linux'] = NetworkError('git ls-remote failed: unable to access')
    rc, out = pgo('--file-issue')
    expect('git unreachable: a notice, issue untouched', (rc, '::notice::' in out, pfake.issues[1]['comments']),
           (0, True, [record]))
    registry['slots'] = answer('0.4.0', '0.5.0')

    def broken(method, path, body=None):
        raise KeyError('number')
    rc, out = go(broken, '--file-issue')
    expect('a fault in filing: a warning, exit 0', (rc, '::warning::' in out), (0, True))
    empty = Path(tempfile.mkdtemp())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = main(['compared_crates.py', 'weekly', '--crate-dir', str(empty), '--file-issue'],
                  fetch=fetch, api=Fake(), pause=0)
    expect('no file: a note, exit 0', (rc, f'no {FILE}' in out.getvalue()), (0, True))

    print('compared_crates selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
