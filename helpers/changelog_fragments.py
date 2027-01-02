#!/usr/bin/env python3
"""A change writes one fragment under `changelog.d/`; the release folds the fragments into a section.

    python3 helpers/changelog_fragments.py order <dir>
    python3 helpers/changelog_fragments.py text  <dir>
    python3 helpers/changelog_fragments.py caps  <dir>
    python3 helpers/changelog_fragments.py --selftest

A fragment is `changelog.d/<issue>-<slug>.md`, where `<issue>` is one to six digits with no leading
zero and `<slug>` is one to forty characters of `a-z`, `0-9` and single hyphens with no leading or
trailing one; a change that answers no issue is `changelog.d/+<slug>.md`. One name holds one entry,
in the form the released section gives it: a `- ` bullet with two-space continuations, or
`### <title>`, one blank line, then adjacent bullets. UTF-8, LF line endings, one trailing newline,
no tab, and no other blank line.

`read` returns `(name, text)` pairs in the order `order` gives, and refuses a name or a body outside
the grammar with the file and the fix. The order is a function of the names alone: a fragment whose
name carries an issue comes before a `+` fragment, numbered fragments compare as integers in
descending order, and a tie comes in ascending file name compared as bytes.

`caps` is a provisional name: it reads the fragments with `read`, so a fragment outside the
fragment grammar is refused with the grammar's message too. It prints
`<dir>/<name>: longest sentence <n> words over the <limit> cap` on standard error for each
fragment whose longest sentence is over `prose_caps.DEFAULTS['longest']` (40), exits 1 when it
finds one or when `read` refuses a fragment and 0 otherwise. It counts with `prose_caps.prose`,
the count the fold's prose cap judges by, and `check / standalone` and `script/lint` run it.

`fold` is pure: it returns the new changelog text, with the shipped fragments and the released
`## Unreleased` bullets under the tag's heading, and the shipped names. `apply` is its only writer:
it folds, trims, measures the file it is about to write, writes the changelog, and deletes the
shipped fragments. `shipped_left` names a fragment still in the directory.

A refold may take corrected fragment text from a commit on main. `with_corrected` replaces the
tag's text for each shipped name the corrected set holds, ignores a corrected name the release did
not ship, and keeps the tag's text for a shipped name the set lacks. `fold` and `apply` take those
pairs as `corrected_fragments`, and `apply` refuses a shipped name on main whose bytes differ from
the corrected text, because a dispatch must name the commit whose text matches main.

The prose cap judges the file the fold writes, not the file as it stood before: the released
sections that would take the file over the cap, or within 10 per cent of it, move, oldest first, to
`CHANGELOG-archive.md`, a page the fold creates on the first crossing and appends to after that.
The live file keeps a link to the page at its top, so a reader looking for an old release is told
where it is (ruled 2026-12-15 UTC, issue 325). A section is never cut to fit, and the cap is never
raised. The page has no word cap, since a history has none; its sentences are judged as the live
file's are, and a finding names the file it is in. A sentence no author can revise in the release
is held by a row in the repository's `.github/prose-caps-baseline` under the page's own name
(`CHANGELOG-archive.md <cap> <measured> <reason>`), applied the way `prose_caps.judge` applies
rows to the files it reads: the row holds exactly its number, so a page that grows past it fails,
and a row whose finding is gone fails too.

`changelog.d` is a provisional name, as `AGENTS.md` asks beside a minted name, and its manual is
`changelog.d/README.md`, the one `*.md` file there that is not a fragment.
"""

import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from changelog_fold import SPLIT_SHAPES, split  # noqa: E402
from changelog_sections import check as sections_check  # noqa: E402
from changelog_sections import keep  # noqa: E402
import exemptions_file  # noqa: E402
import prose_caps  # noqa: E402

UNRELEASED = '## Unreleased'
EMPTY = 'Nothing yet.'
POINTER = 'Changes for the next release are in changelog.d/.'
DIRECTORY = 'changelog.d'
MANUAL = 'README.md'
SLUG_MAX = 40
ARCHIVE = 'CHANGELOG-archive.md'
BASELINE = Path('.github') / 'prose-caps-baseline'
ARCHIVE_TITLE = '# Changelog: released history'
ARCHIVE_INTRO = (
    'Dates are UTC. [CHANGELOG.md](CHANGELOG.md) holds `## Unreleased` and the releases that fit '
    'the word cap; a release that would put the file over it moves here.')
LINK = f'Released history is in [{ARCHIVE}]({ARCHIVE}).'
LINK_SHAPE = re.compile('^' + re.escape(LINK) + '$')
RELEASE = re.compile(r'^## (v\d+)(?:\s|$)')
NUMBERED = re.compile(r'^([1-9]\d{0,5})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$')
PLUS = re.compile(r'^\+([a-z0-9]+(?:-[a-z0-9]+)*)\.md$')


class FragmentsError(Exception):
    """A name or a body outside the fragment grammar, with the file and the fix in the message."""


def parse_name(name):
    """The issue number a fragment's name carries, or None for a `+` fragment.

    A name outside `changelog.d/<issue>-<slug>.md` and `changelog.d/+<slug>.md` raises
    FragmentsError, so a name with no place in the order stops the read beside the file's name.
    """
    match = NUMBERED.match(name)
    if match:
        number, slug = int(match.group(1)), match.group(2)
    else:
        match = PLUS.match(name)
        if not match:
            raise FragmentsError(
                f'{name}: a fragment is named <issue>-<slug>.md or +<slug>.md, where <issue> is '
                f'one to six digits with no leading zero and <slug> is 1 to {SLUG_MAX} characters '
                f'of a-z, 0-9 and single hyphens')
        number, slug = None, match.group(1)
    if len(slug) > SLUG_MAX:
        raise FragmentsError(
            f'{name}: the slug is {len(slug)} characters and a fragment takes at most {SLUG_MAX}; '
            f'shorten it')
    return number


def order(names):
    """The section order: numbered before `+`, descending issue number, then name as bytes.

    `README.md` is the directory's manual and no fragment, so it is dropped here and never placed.
    """
    rows = []
    for name in names:
        if name == MANUAL:
            continue
        number = parse_name(name)
        rows.append(((1, 0, name.encode()) if number is None else (0, -number, name.encode()), name))
    return [name for _, name in sorted(rows)]


def check_body(name, text):
    """Refuse a body outside the grammar, naming the file and the fix.

    The checks run in this order, and a fault raises once, because the message a line yields is
    part of the contract a caller reads: the opening line, the one-entry count, every later line,
    then the empty body and the heading's one blank line.
    """
    if text.strip() == '':
        raise FragmentsError(f'{name}: an entry is not empty; write the one entry the fragment holds')
    lines = text.split('\n')
    first = lines[0]
    heading = first.startswith('### ')
    if first.startswith('#') and not heading:
        raise FragmentsError(f'{name}: a heading entry is ###; a fragment holds no ## heading')
    if not heading and not first.startswith('- '):
        raise FragmentsError(
            f'{name}: a first line has no - ; open a bullet with "- " or a heading with "### "')
    if not heading and any(line.startswith('- ') for line in lines[1:]):
        raise FragmentsError(
            f'{name}: a fragment holds one entry; a second "- " line is a change of its own and '
            f'takes its own name')
    for index, line in enumerate(lines[1:], start=1):
        if line.startswith('  ') or (heading and line.startswith('- ')):
            continue
        if heading and index == 1 and line == '':
            continue
        raise FragmentsError(
            f'{name}: a continuation begins with two spaces; indent every later line by two spaces')
    if heading and (len(lines) < 2 or lines[1] != ''):
        raise FragmentsError(
            f'{name}: a heading entry has one blank line; put it after the ### title')
    if heading and len(lines) < 3:
        raise FragmentsError(f'{name}: a heading entry holds bullets; write at least one below the '
                             f'blank line')
    if '\r' in text:
        raise FragmentsError(f'{name}: a fragment uses LF line endings; convert the file')
    if '\t' in text:
        raise FragmentsError(f'{name}: a fragment holds no tab; use spaces')


def read(dir):
    """[(name, text)] for each fragment in `dir`, in the order `order` gives.

    `text` is the file's text with its single trailing newline removed and nothing else changed. An
    absent directory is no fragment and returns an empty list.
    """
    directory = Path(dir)
    if not directory.is_dir():
        return []
    pairs = []
    for name in order([entry.name for entry in directory.glob('*.md')]):
        path = directory / name
        if not path.is_file():
            raise FragmentsError(f'{name}: a fragment is a file, and this entry in {DIRECTORY} is '
                                 f'not one')
        entry = path.read_text(encoding='utf-8')
        if entry.endswith('\n'):
            entry = entry[:-1]
        check_body(name, entry)
        pairs.append((name, entry))
    return pairs


def text(dir):
    """The entries the fold will emit, joined by a blank line."""
    return '\n\n'.join(entry for _, entry in read(dir))


def with_corrected(released_fragments, corrected_fragments):
    """The released `(name, text)` pairs with the corrected text where it holds the name.

    A corrected name the release did not ship is ignored, and a shipped name the corrected set
    lacks keeps the tag's text, so the shipped names and their order stay the released ones.
    """
    corrected = {name: entry for name, entry in corrected_fragments}
    return [(name, corrected.get(name, entry)) for name, entry in released_fragments]


def shipped_left(dir, names):
    """The names in `names` still present in `dir`, in the order given."""
    directory = Path(dir)
    if not directory.is_dir():
        return []
    present = {entry.name for entry in directory.iterdir()}
    return [name for name in names if name in present]


def words(text):
    """The prose word count `prose_caps` reads in `text`, the number the cap judges."""
    return sum(prose_caps.prose(text))


def fits(text):
    """True when `text` clears the cap and the 10 per cent margin the near-cap rule holds it to."""
    return words(text) * 10 < prose_caps.DEFAULTS['words'] * 9


def parts(text):
    """(header lines, [section]): the lines above the first `## ` heading, and each section whole.

    A section is a `## ` heading and every line to the next one, with the blank lines that closed
    it dropped, so `join_text` puts back the one blank line two sections share.
    """
    lines = text.split('\n')
    starts = [index for index, line in enumerate(lines) if line.startswith('## ')]
    if not starts:
        return lines, []
    blocks = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        blocks.append('\n'.join(lines[start:end]).strip('\n'))
    return lines[:starts[0]], blocks


def join_text(header, blocks):
    """The document `header` lines and `blocks` make, one blank line between sections."""
    head = '\n'.join(header).rstrip('\n')
    return head + ''.join('\n\n' + block for block in blocks) + '\n'


def release_number(block):
    """The tag a section's heading names, or None for `## Unreleased` and any other heading."""
    match = RELEASE.match(block.split('\n', 1)[0])
    return match.group(1) if match else None


def linked(header):
    """The header with one archive link as its first paragraph, the line a reader looks for.

    A file that already carries the line keeps one, and a line left behind by a page since removed
    is replaced rather than repeated.
    """
    lines = [line for line in header if not LINK_SHAPE.match(line)]
    tidy = []
    for line in lines:
        if line == '' and tidy and tidy[-1] == '':
            continue
        tidy.append(line)
    while tidy and tidy[-1] == '':
        tidy.pop()
    if len(tidy) >= 2 and tidy[0].startswith('# ') and tidy[1] == '':
        return [tidy[0], '', LINK, ''] + tidy[2:]
    return tidy + ['', LINK]


def place_history(text, archive_text):
    """(live, archive, moved): `text` with the released sections it cannot hold moved out.

    The cap judges the file the fold writes, so the oldest released section moves to the archive
    while the file is over the cap or within 10 per cent of it, and stops as soon as it fits: a
    changelog that fits keeps every section, and a huge release leaves `## Unreleased` alone on a
    page that links the rest. `archive_text` is the page as it stands, None when there is none, and
    `moved` is the tags moved, newest first, so a caller knows whether it must write the page. A
    text that moves nothing and links no page comes back byte for byte.
    """
    header, blocks = parts(text)

    def rest(dropped):
        return [block for index, block in enumerate(blocks) if index not in dropped]

    held = [index for index, block in enumerate(blocks) if release_number(block)]
    moved = []
    while held and not fits(join_text(linked(header), rest(moved))):
        index = min(held, key=lambda i: int(release_number(blocks[i])[1:]))
        held.remove(index)
        moved.append(index)
    if not moved and archive_text is None:
        return text, None, []
    moved.sort(key=lambda i: int(release_number(blocks[i])[1:]), reverse=True)
    page = None
    if moved:
        page = join_text([ARCHIVE_TITLE, '', ARCHIVE_INTRO],
                         [blocks[index] for index in moved]
                         + (parts(archive_text)[1] if archive_text is not None else []))
    return (join_text(linked(header), rest(set(moved))), page,
            [release_number(blocks[index]) for index in moved])


def fold(changelog, released_changelog, released_fragments, current_fragments, tag, date,
         trim_to=2, corrected_fragments=()):
    """(text, names): the changelog with the release's fragments and bullets under a new heading.

    `released_fragments` is the `(name, text)` pairs `read` returned at the tag, and every emitted
    fragment entry is that name's text, never a reread of the working tree: `corrected_fragments`
    holds a commit on main's pairs, and `with_corrected` replaces the tag's text for each shipped
    name the set holds. `notes` still prints the tag's text. The fragments come first, in their
    order, then the bullets that were under the released `## Unreleased`, in file order: those
    bullets are the pre-migration remainder, and keeping them below leaves the ordered run
    unbroken. `names` is the shipped names, the newest `trim_to` released sections stay, and a
    changelog with nothing to ship comes back unchanged, byte for byte.
    """
    released = with_corrected(released_fragments, corrected_fragments)
    names = [name for name, _ in released]
    shipped = [entry for _, entry in released]
    before, entries, after = split(changelog)
    migrated = split(released_changelog)[1]
    moved = [entry for entry in entries if entry in migrated]
    kept = [entry for entry in entries if entry not in migrated]
    if not shipped and not moved:
        return changelog, names
    if kept:
        unreleased = '\n'.join(kept)
    else:
        # The line is a function of the names, held before the write: the shipped names are removed
        # from the current set, and the directory is read again only to delete.
        remaining = [name for name, _ in current_fragments if name not in names]
        unreleased = POINTER if remaining else EMPTY
    # A fragment is an entry of its own, so one blank line separates it from the next, the layout
    # `text <dir>` prints. The migration bullets keep the layout of the released Unreleased block,
    # which puts adjacent bullets on adjacent lines.
    body = '\n\n'.join(shipped)
    if moved:
        body = (body + '\n\n' if body else '') + '\n'.join(moved)
    block = [UNRELEASED, '', unreleased, '', f'## {tag} ({date})', '', body, '']
    return keep('\n'.join(before + block + after), trim_to), names


def baseline_failures(path, key_path, found, rows):
    """`[failure]` for one document's findings against the baseline rows under its name.

    The rules are `prose_caps.judge`'s: a finding with no row fails, a finding whose row records
    another number fails, and a row under this path that no finding used fails because the debt is
    paid. Rows for other documents are left alone, since the run that reads them judges them.
    """
    bad = []
    used = set()
    for cap, number, text in found:
        key = (key_path, cap)
        row = rows.get(key)
        if row is None:
            bad.append(f'{path}: {text}')
        elif row['measured'] != prose_caps.shown(cap, number):
            used.add(key)
            bad.append(f'{path}: {text}; its baseline row ({row["where"]}) records '
                       f'{row["measured"]}, so the row changes in a reviewed diff')
        else:
            used.add(key)
    for key in sorted(rows):
        if key[0] == key_path and key not in used:
            row = rows[key]
            bad.append(f'{row["where"]}: {key[0]} {key[1]}: a row of {row["measured"]} and no '
                       'such finding: the debt is paid: drop the row')
    return bad


def apply(changelog_path, released_changelog_path, released_fragments, current_fragments, tag,
          date, trim_to=2, archive_path=None, corrected_fragments=()):
    """0 with the changelog written, or 1 with one line naming what refused.

    The steps run in this order, and the first three write nothing. A changelog that already
    carries `## <tag> ` runs `shipped_left` first, so a run reports finished only with no shipped
    name left; with none left it prints `done:` and returns 0. A released name absent from
    `current_fragments` returns 1 naming it, because a hand deletion or a conflict resolution has
    removed a whole entry. A name in both whose bytes differ from the effective text returns 1
    naming it, because shipping it would release new text under the old entry and deleting it would
    drop the change; when `corrected_fragments` holds that name, the message names the corrected
    text the commit holds and asks for a commit whose text matches main. A corrected fragment's
    text replaces the tag's in the fold, and `notes` still prints the tag's text. `fold` and
    `keep` build the text, `place_history` moves the released sections the file cannot hold to
    `archive_path` (`CHANGELOG-archive.md` beside the changelog by default), the file the fold
    writes is judged by `prose_caps.check` and the page by its sentences alone with the repository's
    `.github/prose-caps-baseline` rows under the page's final name, the changelog and the page are
    written, the shipped names are deleted, and `shipped_left` is read again. A finding names the
    file it is in, and `folded <tag>:` prints each file's words before and after.
    """
    current_path = Path(changelog_path)
    changelog = current_path.read_text(encoding='utf-8')
    released = Path(released_changelog_path).read_text(encoding='utf-8')
    directory = current_path.parent / DIRECTORY
    names = [name for name, _ in released_fragments]
    if f'## {tag} ' in changelog:
        left = shipped_left(directory, names)
        if left:
            print(f'{left[0]}: {tag} already has a heading and this fragment is still in '
                  f'{DIRECTORY}; delete it', file=sys.stderr)
            return 1
        print(f'done: {tag} already has a heading in {changelog_path}')
        return 0
    current = {name: entry for name, entry in current_fragments}
    for name, _ in released_fragments:
        if name not in current:
            print(f'{name}: the released fragment is gone from {DIRECTORY}; restore it or take the '
                  f'release again', file=sys.stderr)
            return 1
    effective = with_corrected(released_fragments, corrected_fragments)
    corrected_names = {name for name, _ in corrected_fragments}
    for name, entry in effective:
        if name in current and current[name] != entry:
            if name in corrected_names:
                print(f'{name}: the fragment on main differs from the corrected text the named '
                      f'commit holds; name a commit whose text matches main, or take a new slug '
                      f'for the change', file=sys.stderr)
            else:
                print(f'{name}: the fragment changed after the tag, and {tag} releases the text it held '
                      f'then; take a new slug for the change', file=sys.stderr)
            return 1
    new_text, names = fold(changelog, released, released_fragments, current_fragments, tag, date,
                           trim_to, corrected_fragments)
    new_text = keep(new_text, trim_to)
    page_path = Path(archive_path) if archive_path else current_path.parent / ARCHIVE
    page_before = page_path.read_text(encoding='utf-8') if page_path.exists() else None
    live_text, page_text, moved = place_history(new_text, page_before)
    before = (words(changelog), words(page_before) if page_before is not None else 0)
    after = (words(live_text), words(page_text) if page_text is not None else before[1])
    found = []
    # The live file is the document the word cap judges; the page is a history, judged on its
    # sentences alone and held by the baseline rows under its final name. Each finding carries the
    # file it is in, so a writer opens one file.
    page_rows, page_problems = ({}, [])
    if page_text is not None:
        page_rows, page_problems = prose_caps.load_baseline(current_path.parent / BASELINE)
    for problem in page_problems:
        print(f'prose_caps: {problem}', file=sys.stderr)
    if page_problems:
        return 1
    for path, body, limits, rows in (
            (changelog_path, live_text, prose_caps.DEFAULTS, None),
            (page_path, page_text, dict(prose_caps.DEFAULTS, words=0), page_rows)):
        if body is None:
            continue
        with tempfile.NamedTemporaryFile('w', dir=str(current_path.parent), delete=False,
                                         encoding='utf-8', suffix='.md') as probe:
            probe.write(body)
            probe_path = probe.name
        try:
            _, document_found = prose_caps.findings(probe_path, limits)
        finally:
            os.unlink(probe_path)
        if rows is None:
            found.extend(f'{path}: {text}' for _, _, text in document_found)
        else:
            found.extend(baseline_failures(
                path, exemptions_file.normal_path(str(path)), document_found, rows))
    if found:
        for finding in found:
            print(finding, file=sys.stderr)
        return 1
    current_path.write_text(live_text, encoding='utf-8')
    if moved:
        page_path.write_text(page_text, encoding='utf-8')
    print(f'folded {tag}: {current_path.name} {before[0]} -> {after[0]} words; '
          f'{page_path.name} {before[1]} -> {after[1]} words, moved {len(moved)}'
          f'{"" if not moved else " (" + ", ".join(moved) + ")"}')
    for name in names:
        try:
            (directory / name).unlink()
        except OSError:
            pass
    left = shipped_left(directory, names)
    if left:
        print(f'{left[0]}: the deletion failed and this fragment is still in {DIRECTORY}',
              file=sys.stderr)
        return 1
    return 0


def cap_findings(dir):
    """The sentence-cap findings for each fragment in `dir`, in the order `read` gives.

    The cap and the count are the fold's: `prose_caps.DEFAULTS['longest']` (40) and
    `prose_caps.prose`. A fragment with no sentence has no finding, and an absent directory holds
    no fragment and returns [] through `read`.
    """
    limit = prose_caps.DEFAULTS['longest']
    found = []
    for name, entry in read(dir):
        counts = prose_caps.prose(entry)
        if counts and max(counts) > limit:
            longest = max(counts)
            found.append(f'{Path(dir) / name}: longest sentence {longest} words over the {limit} cap')
    return found


def selftest():
    import contextlib
    import io

    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def write(directory, name, body):
        (Path(directory) / name).write_text(body + '\n', encoding='utf-8')

    def fails(call):
        try:
            call()
        except FragmentsError as error:
            return str(error)
        return ''

    def captured(call, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = call(*args)
        return code, out.getvalue() + err.getvalue()

    def changelog_sections_check(path, count):
        return sections_check(path, {'released': count})[1]

    def tree(root, name):
        path = Path(root) / name
        path.mkdir(parents=True)
        (path / DIRECTORY).mkdir()
        return path, path / 'CHANGELOG.md', path / DIRECTORY

    def changelog(path, body):
        path.write_text(body, encoding='utf-8')
        return path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # 1. A good set: five fragments, one in the heading form, read in order and joined.
        one = root / 'one'
        one.mkdir()
        for name, body in (('272-alpha.md', '- first\n  more'),
                           ('260-beta.md', '### Fixed\n\n- one\n- two'),
                           ('181-old.md', '- third'),
                           ('+delta.md', '- fourth'),
                           ('+gamma.md', '- fifth')):
            write(one, name, body)
        pairs = read(str(one))
        expect('1 read returns the five in order', [name for name, _ in pairs],
               ['272-alpha.md', '260-beta.md', '181-old.md', '+delta.md', '+gamma.md'])
        expect('1 read keeps each text', [entry for _, entry in pairs],
               ['- first\n  more', '### Fixed\n\n- one\n- two', '- third', '- fourth', '- fifth'])
        expect('1 text joins the entries with a blank line', text(str(one)),
               '- first\n  more\n\n### Fixed\n\n- one\n- two\n\n- third\n\n- fourth\n\n- fifth')

        # 2. The compare: 1999 beside 2000 proves the integer compare, 1000 beside 1000 the byte
        # compare, and the + pair its own byte order. Both input orders answer the same list.
        six = ['1999-old.md', '2000-new.md', '1000-alpha.md', '1000-beta.md', '+alpha.md', '+beta.md']
        want = ['2000-new.md', '1999-old.md', '1000-alpha.md', '1000-beta.md', '+alpha.md', '+beta.md']
        for order_name, names in (('one', six), ('reverse', list(reversed(six)))):
            two = root / ('two-' + order_name)
            two.mkdir()
            for name in names:
                write(two, name, '- x')
            expect(f'2 six names written in {order_name} order', [n for n, _ in read(str(two))],
                   want)
        expect('2 order on the reverse input', order(list(reversed(six))), want)

        # 3. A name outside the grammar stops order and read with its name; the manual is no entry.
        for bad in ('Notes.md', '272_underscore.md', '272-alpha-.md'):
            directory = root / ('bad-' + bad.replace('.', '_'))
            directory.mkdir()
            write(directory, bad, '- one')
            expect(f'3 read stops on {bad}', bad in fails(lambda d=str(directory): read(d)), True)
            expect(f'3 order stops on {bad}', bad in fails(lambda n=bad: order([n])), True)
        manual = root / 'manual'
        manual.mkdir()
        write(manual, MANUAL, '# The directory manual')
        expect('3 the manual is no fragment', read(str(manual)), [])
        expect('3 the manual is never placed', order([MANUAL]), [])

        # 4. One body fault each, in the order the checks run, so each prints its one message.
        faults = (('a first line with no - ', 'a line with no marker\n  continuation',
                   'a first line has no - '),
                  ('a second - line', '- one\n- two', 'a fragment holds one entry'),
                  ('a continuation with no indent', '- one\nnot indented',
                   'a continuation begins with two spaces'),
                  ('an empty body', '', 'an entry is not empty'),
                  ('a first line of ## Fixed', '## Fixed\n\n- one', 'a heading entry is ###'),
                  ('a heading with no blank line', '### Fixed\n  - one',
                   'a heading entry has one blank line'))
        for index, (label, body, message) in enumerate(faults):
            directory = root / 'body' / str(index)
            directory.mkdir(parents=True)
            (directory / '272-alpha.md').write_text(body + '\n', encoding='utf-8')
            got = fails(lambda d=str(directory): read(d))
            expect(f'4 {label} prints its message', (message in got, '272-alpha.md' in got),
                   (True, True))

        # 5. The unit shapes, the one list changelog_fold.py owns, through this import.
        for label, shape, units in SPLIT_SHAPES:
            expect(f'5 {label}', split(shape)[1], units)
            expect(f'5 {label} drops no marker into an entry',
                   any('Nothing yet.' in unit for unit in split(shape)[1]), False)

        # 6. A fold with fragments: both released entries land in order, the unshipped two stay
        # untouched, the pointer line names the directory, and each entry's text is unchanged.
        six_path, six_changelog, six_dir = tree(root, 'six')
        for name in ('272-alpha.md', '260-beta.md', '181-old.md', '+delta.md'):
            write(six_dir, name, '- entry of ' + name)
        six_pairs = read(str(six_dir))
        changelog(six_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(six_changelog), str(six_changelog), six_pairs[:2], six_pairs, 'v26',
                     '2026-12-15')
        folded = six_changelog.read_text(encoding='utf-8')
        expect('6 apply writes', code, 0)
        expect('6 both entries under v26 in order',
               f'## v26 (2026-12-15)\n\n{six_pairs[0][1]}\n\n{six_pairs[1][1]}\n\n## v25' in folded,
               True)
        expect('6 the shipped files are gone',
               [name for name in ('272-alpha.md', '260-beta.md') if (six_dir / name).exists()], [])
        expect('6 the unshipped files stay',
               sorted(entry.name for entry in six_dir.iterdir()), ['+delta.md', '181-old.md'])
        expect('6 the unshipped bytes are unchanged',
               (six_dir / '181-old.md').read_text(encoding='utf-8'), '- entry of 181-old.md\n')
        expect('6 Unreleased reads the pointer line',
               '## Unreleased\n\nChanges for the next release are in changelog.d/.\n\n## v26'
               in folded, True)

        # 7. A heading entry lands whole: one heading with its two bullets, one unit when re-read.
        seven_path, seven_changelog, seven_dir = tree(root, 'seven')
        write(seven_dir, '272-alpha.md', '### Fixed\n\n- one\n- two')
        seven_pairs = read(str(seven_dir))
        changelog(seven_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(seven_changelog), str(seven_changelog), seven_pairs, seven_pairs, 'v26',
                     '2026-12-15')
        folded = seven_changelog.read_text(encoding='utf-8')
        expect('7 the heading lands whole',
               '## v26 (2026-12-15)\n\n### Fixed\n\n- one\n- two\n\n## v25' in folded, True)
        section = folded.split('## v26 (2026-12-15)\n\n', 1)[1].split('\n\n## v25', 1)[0]
        expect('7 the heading is one unit when re-split',
               split('## Unreleased\n\n' + section + '\n\n## v1\n')[1],
               ['### Fixed\n\n- one\n- two'])
        expect('7 apply writes', code, 0)

        # 8. The release that ships every fragment: `Nothing yet.` is chosen from the names left,
        # not from the directory before the deletion, and the second fold is the same text.
        eight_path, eight_changelog, eight_dir = tree(root, 'eight')
        write(eight_dir, MANUAL, '# The directory manual')
        for name in ('272-alpha.md', '260-beta.md', '181-old.md', '+delta.md'):
            write(eight_dir, name, '- entry of ' + name)
        eight_pairs = read(str(eight_dir))
        changelog(eight_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(eight_changelog), str(eight_changelog), eight_pairs, eight_pairs, 'v26',
                     '2026-12-15')
        folded = eight_changelog.read_text(encoding='utf-8')
        expect('8 apply writes', code, 0)
        expect('8 Unreleased reads Nothing yet.',
               '## Unreleased\n\nNothing yet.\n\n## v26' in folded, True)
        expect('8 the directory holds the manual only',
               sorted(entry.name for entry in eight_dir.iterdir()), [MANUAL])
        expect('8 the second fold is the same text',
               fold(folded, folded, [], [], 'v26', '2026-12-15'), (folded, []))

        # 9. fold deletes nothing; then a fragment directory with a subdirectory named like the
        # fragment makes the deletion fail under any user, and apply names it.
        nine_path, nine_changelog, nine_dir = tree(root, 'nine')
        write(nine_dir, '272-alpha.md', '- entry')
        nine_pairs = read(str(nine_dir))
        body = '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n'
        changelog(nine_changelog, body)
        _, names = fold(body, body, nine_pairs, nine_pairs, 'v26', '2026-12-15')
        expect('9 fold names the shipped fragment', names, ['272-alpha.md'])
        expect('9 fold deletes nothing', (nine_dir / '272-alpha.md').exists(), True)
        expect('9 shipped_left names it', shipped_left(str(nine_dir), names), ['272-alpha.md'])
        blocked_path, blocked_changelog, blocked_dir = tree(root, 'nine-blocked')
        (blocked_dir / '272-alpha.md').mkdir()
        changelog(blocked_changelog, body)
        pair = [('272-alpha.md', '- entry')]
        code, printed = captured(apply, str(blocked_changelog), str(blocked_changelog), pair, pair,
                                 'v26', '2026-12-15')
        expect('9 a deleted name that did not delete is reported',
               (code, '272-alpha.md' in printed), (1, True))

        # 10. `done:` runs the deletion check first: a leftover refuses, and only a clean directory
        # reaches `done:`.
        ten_path, ten_changelog, ten_dir = tree(root, 'ten')
        write(ten_dir, '272-alpha.md', '- entry')
        ten_pairs = read(str(ten_dir))
        changelog(ten_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v26 (2026-12-15)\n\n- entry\n\n'
                  '## v25 (2026-12-14)\n\n- old\n')
        code, printed = captured(apply, str(ten_changelog), str(ten_changelog), ten_pairs, ten_pairs,
                                 'v26', '2026-12-15')
        expect('10 a leftover refuses done', (code, '272-alpha.md' in printed), (1, True))
        (ten_dir / '272-alpha.md').unlink(missing_ok=True)
        code, printed = captured(apply, str(ten_changelog), str(ten_changelog), ten_pairs, ten_pairs,
                                 'v26', '2026-12-15')
        expect('10 done: once the directory is clean',
               (code, 'done: v26 already has a heading' in printed), (0, True))

        # 11. A released name whose bytes changed: refused and nothing written, and the same name
        # with the released text is shipped and deleted.
        eleven_path, eleven_changelog, eleven_dir = tree(root, 'eleven')
        write(eleven_dir, '272-alpha.md', '- released text')
        eleven_pairs = read(str(eleven_dir))
        write(eleven_dir, '272-alpha.md', '- changed text')
        changed_pairs = read(str(eleven_dir))
        changelog(eleven_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        before = eleven_changelog.read_text(encoding='utf-8')
        code, printed = captured(apply, str(eleven_changelog), str(eleven_changelog), eleven_pairs,
                                 changed_pairs, 'v26', '2026-12-15')
        expect('11 changed bytes stop apply', (code, '272-alpha.md' in printed), (1, True))
        expect('11 changed bytes write nothing', eleven_changelog.read_text(encoding='utf-8'), before)
        write(eleven_dir, '272-alpha.md', '- released text')
        code, _ = captured(apply, str(eleven_changelog), str(eleven_changelog), eleven_pairs,
                           read(str(eleven_dir)), 'v26', '2026-12-15')
        expect('11 the released bytes ship and delete', (code, (eleven_dir / '272-alpha.md').exists()),
               (0, False))

        # 12. A released set that is not the current set: a fragment added after the tag carries the
        # released entry's text under a name of its own, so a match on text would ship it and a
        # match on names leaves it.
        twelve_path, twelve_changelog, twelve_dir = tree(root, 'twelve')
        write(twelve_dir, '272-alpha.md', '- one')
        write(twelve_dir, '273-alpha.md', '- one')
        released = [('272-alpha.md', '- one')]
        changelog(twelve_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(twelve_changelog), str(twelve_changelog), released,
                     read(str(twelve_dir)), 'v26', '2026-12-15')
        folded = twelve_changelog.read_text(encoding='utf-8')
        expect('12 apply writes', code, 0)
        expect('12 the new name stays', (twelve_dir / '273-alpha.md').exists(), True)
        expect('12 the new name is in no section', ('273-alpha' in folded, folded.count('- one')),
               (False, 1))

        # 13. The migration release: the fragment first, then the released bullets in file order; a
        # current bullet that missed the tag stays, and a fragment added since stays in the
        # directory and in no section.
        thirteen_path, thirteen_changelog, thirteen_dir = tree(root, 'thirteen')
        write(thirteen_dir, '272-alpha.md', '- fragment entry')
        released_pairs = read(str(thirteen_dir))
        released_text = ('# C\n\n## Unreleased\n\n- first bullet\n  more of it\n- second bullet\n\n'
                         '## v25 (2026-12-14)\n\n- old\n')
        (thirteen_path / 'released.md').write_text(released_text, encoding='utf-8')
        write(thirteen_dir, '273-alpha.md', '- third fragment')
        changelog(thirteen_changelog, released_text.replace('## Unreleased\n\n',
                                                            '## Unreleased\n\n- third bullet\n'))
        code = apply(str(thirteen_changelog), str(thirteen_path / 'released.md'), released_pairs,
                     read(str(thirteen_dir)), 'v26', '2026-12-15')
        folded = thirteen_changelog.read_text(encoding='utf-8')
        expect('13 apply writes', code, 0)
        expect('13 the fragment comes before the bullets',
               '## v26 (2026-12-15)\n\n- fragment entry\n\n- first bullet\n  more of it\n'
               '- second bullet\n\n## v25' in folded, True)
        expect('13 the missed bullet stays under Unreleased',
               '## Unreleased\n\n- third bullet\n\n## v26' in folded, True)
        expect('13 the later fragment stays', (thirteen_dir / '273-alpha.md').exists(), True)
        expect('13 the later fragment is in no section', 'third fragment' in folded, False)

        # 14. The trim: at the default the third released section goes and the file passes the gate
        # at 2; at 3 all three stay, the gate passes at 3 and fails at 2.
        fourteen_path, fourteen_changelog, fourteen_dir = tree(root, 'fourteen')
        write(fourteen_dir, '272-alpha.md', '- new entry')
        fourteen_pairs = read(str(fourteen_dir))
        three_releases = ('# C\n\n## Unreleased\n\nNothing yet.\n\n'
                          '## v25 (2026-12-14)\n\n- five\n\n## v24 (2026-12-14)\n\n- four\n\n'
                          '## BUGS\n\n- bug\n')
        changelog(fourteen_changelog, three_releases)
        code = apply(str(fourteen_changelog), str(fourteen_changelog), fourteen_pairs,
                     fourteen_pairs, 'v26', '2026-12-15')
        folded = fourteen_changelog.read_text(encoding='utf-8')
        expect('14 apply writes', code, 0)
        expect('14 the oldest section is gone', ('## v24' in folded, '- four' in folded),
               (False, False))
        expect('14 the file passes the gate at 2',
               changelog_sections_check(fourteen_changelog, 2), [])
        kept_three, _ = fold(three_releases, three_releases, fourteen_pairs, fourteen_pairs, 'v26',
                             '2026-12-15', trim_to=3)
        expect('14 trim_to 3 keeps v24', '## v24' in kept_three, True)
        (fourteen_path / 'trim3.md').write_text(kept_three, encoding='utf-8')
        expect('14 trim_to 3 passes the gate at 3',
               changelog_sections_check(fourteen_path / 'trim3.md', 3), [])
        expect('14 trim_to 3 fails the gate at 2',
               len(changelog_sections_check(fourteen_path / 'trim3.md', 2)), 1)

        # 15. No fragments and nothing new: the file comes back byte for byte, so a caller's
        # `git diff --cached --quiet` skips.
        fifteen = root / 'fifteen'
        fifteen.mkdir()
        five_changelog = changelog(fifteen / 'CHANGELOG.md',
                                   '# C\n\n## Unreleased\n\nNothing yet.\n\n'
                                   '## v25 (2026-12-14)\n\n- old\n')
        before = five_changelog.read_text(encoding='utf-8')
        code = apply(str(five_changelog), str(five_changelog), [], [], 'v26', '2026-12-15')
        expect('15 apply writes', code, 0)
        expect('15 the file is unchanged byte for byte', five_changelog.read_text(encoding='utf-8'),
               before)

        # 16. An already-folded tag prints `done:` and writes nothing.
        sixteen_path, sixteen_changelog, sixteen_dir = tree(root, 'sixteen')
        changelog(sixteen_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v26 (2026-12-15)\n\n- entry\n\n'
                  '## v25 (2026-12-14)\n\n- old\n')
        before = sixteen_changelog.read_text(encoding='utf-8')
        code, printed = captured(apply, str(sixteen_changelog), str(sixteen_changelog), [], [],
                                 'v26', '2026-12-15')
        expect('16 done: and exit 0', (code, 'done: v26 already has a heading' in printed),
               (0, True))
        expect('16 nothing is written', sixteen_changelog.read_text(encoding='utf-8'), before)

        # 17. The directory's own file survives: the released set is the fragments, never every
        # `*.md`.
        seventeen_path, seventeen_changelog, seventeen_dir = tree(root, 'seventeen')
        write(seventeen_dir, MANUAL, '# The directory manual')
        write(seventeen_dir, '272-alpha.md', '- entry')
        seventeen_pairs = read(str(seventeen_dir))
        changelog(seventeen_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(seventeen_changelog), str(seventeen_changelog), seventeen_pairs,
                     seventeen_pairs, 'v26', '2026-12-15')
        expect('17 the manual survives', (code, (seventeen_dir / MANUAL).exists()), (0, True))
        expect('17 the fragment is gone', (seventeen_dir / '272-alpha.md').exists(), False)

        # 18. A released name gone from the directory: refused before the write, so a conflict
        # resolution that dropped a file cannot release a section missing its entry.
        eighteen_path, eighteen_changelog, eighteen_dir = tree(root, 'eighteen')
        changelog(eighteen_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        before = eighteen_changelog.read_text(encoding='utf-8')
        code, printed = captured(apply, str(eighteen_changelog), str(eighteen_changelog),
                                 [('272-alpha.md', '- entry')], [], 'v26', '2026-12-15')
        expect('18 a missing released name stops apply', (code, '272-alpha.md' in printed),
               (1, True))
        expect('18 nothing is written', eighteen_changelog.read_text(encoding='utf-8'), before)

        # 19. fits: a release whose file stays clear of the cap moves nothing, creates no page and
        # carries no link, so a short changelog is the file it always was.
        def section(tag, count):
            return f'## {tag} (2026-12-14)\n\n- ' + ' '.join(['A short entry sentence.'] * count)

        nineteen_path, nineteen_changelog, nineteen_dir = tree(root, 'nineteen')
        write(nineteen_dir, '272-alpha.md', '- ' + ' '.join(['A short entry sentence.'] * 25))
        nineteen_pairs = read(str(nineteen_dir))
        changelog(nineteen_changelog,
                  '# C\n\nIntro.\n\n## Unreleased\n\nNothing yet.\n\n' + section('v25', 50) + '\n')
        code = apply(str(nineteen_changelog), str(nineteen_changelog), nineteen_pairs,
                     nineteen_pairs, 'v26', '2026-12-15')
        folded = nineteen_changelog.read_text(encoding='utf-8')
        expect('19 fits: apply writes', code, 0)
        expect('19 fits: no page is written', (nineteen_path / ARCHIVE).exists(), False)
        expect('19 fits: no link line', (LINK in folded, '## v25' in folded), (False, True))
        expect('19 fits: the file is judged and passes',
               prose_caps.check(nineteen_changelog, prose_caps.DEFAULTS)[1], [])

        # 20. crosses by archiving: the file it would write is over the cap, so the oldest released
        # section moves to a page that already holds one, the section that fits stays, and the live
        # file links the page and passes the cap.
        twenty_path, twenty_changelog, twenty_dir = tree(root, 'twenty')
        write(twenty_dir, '272-alpha.md', '- ' + ' '.join(['A short entry sentence.'] * 600))
        twenty_pairs = read(str(twenty_dir))
        (twenty_path / ARCHIVE).write_text(
            ARCHIVE_TITLE + '\n\n' + ARCHIVE_INTRO + '\n\n' + section('v23', 50) + '\n',
            encoding='utf-8')
        changelog(twenty_changelog,
                  '# C\n\nIntro.\n\n## Unreleased\n\nNothing yet.\n\n' + section('v25', 50)
                  + '\n\n' + section('v24', 50) + '\n')
        code = apply(str(twenty_changelog), str(twenty_changelog), twenty_pairs, twenty_pairs,
                     'v26', '2026-12-15', trim_to=3)
        folded = twenty_changelog.read_text(encoding='utf-8')
        page = (twenty_path / ARCHIVE).read_text(encoding='utf-8')
        expect('20 crosses by archiving: apply writes', code, 0)
        expect('20 crosses by archiving: the oldest section leaves the live file',
               ('## v24' in folded, '## v25' in folded, '## v26' in folded),
               (False, True, True))
        expect('20 crosses by archiving: the link is at the top',
               folded.split('\n')[2], LINK)
        expect('20 crosses by archiving: the page takes the moved section above the one it held',
               (page.index('## v24') < page.index('## v23'), '## v24' in page), (True, True))
        expect('20 crosses by archiving: the live file passes the cap',
               prose_caps.check(twenty_changelog, prose_caps.DEFAULTS)[1], [])

        # 21. archive missing: the live file already carries the link and the page is gone, so the
        # fold writes the page it links to rather than a link to nothing, one link line only.
        twenty_one_path, twenty_one_changelog, twenty_one_dir = tree(root, 'twenty-one')
        write(twenty_one_dir, '272-alpha.md', '- ' + ' '.join(['A short entry sentence.'] * 800))
        twenty_one_pairs = read(str(twenty_one_dir))
        changelog(twenty_one_changelog,
                  '# C\n\n' + LINK + '\n\nIntro.\n\n## Unreleased\n\nNothing yet.\n\n'
                  + section('v25', 50) + '\n')
        expect('21 archive missing: the page is not there', (twenty_one_path / ARCHIVE).exists(),
               False)
        code = apply(str(twenty_one_changelog), str(twenty_one_changelog), twenty_one_pairs,
                     twenty_one_pairs, 'v26', '2026-12-15')
        folded = twenty_one_changelog.read_text(encoding='utf-8')
        page = (twenty_one_path / ARCHIVE).read_text(encoding='utf-8')
        expect('21 archive missing: apply writes', code, 0)
        expect('21 archive missing: the page is created',
               (page.startswith(ARCHIVE_TITLE), '## v26' in page, '## v25' in page),
               (True, True, True))
        expect('21 archive missing: the live file keeps one link line', folded.count(LINK), 1)
        expect('21 archive missing: the live file passes the cap',
               prose_caps.check(twenty_one_changelog, prose_caps.DEFAULTS)[1], [])

        # 22. A finding names the file it is in: the release text is long enough to move to the
        # page, and its one long sentence is found there, so the writer is sent to the page and
        # nothing is written.
        twenty_two_path, twenty_two_changelog, twenty_two_dir = tree(root, 'twenty-two')
        write(twenty_two_dir, '272-alpha.md',
              '- ' + ' '.join(['A short entry sentence.'] * 700) + ' ' + ' '.join(['word'] * 45)
              + '.')
        twenty_two_pairs = read(str(twenty_two_dir))
        changelog(twenty_two_changelog,
                  '# C\n\nIntro.\n\n## Unreleased\n\nNothing yet.\n\n' + section('v25', 50) + '\n')
        before = twenty_two_changelog.read_text(encoding='utf-8')
        code, printed = captured(apply, str(twenty_two_changelog), str(twenty_two_changelog),
                                 twenty_two_pairs, twenty_two_pairs, 'v26', '2026-12-15')
        expect('22 the finding names the page', (code, f'{twenty_two_path / ARCHIVE}: longest'
                                                    in printed), (1, True))
        expect('22 the finding does not name the live file',
               f'{twenty_two_changelog}: ' in printed, False)
        expect('22 nothing is written', twenty_two_changelog.read_text(encoding='utf-8'), before)
        expect('22 no page is written', (twenty_two_path / ARCHIVE).exists(), False)

        # 23 to 25. The page's findings carry the page's final name and meet the baseline rows
        # under it. A history whose median is 21 passes with a row that records 21; the same page
        # fails when the row records another number, and a row that matches no finding fails too.
        # The live file keeps its own full caps.
        long_sentence = ' '.join(['word'] * 21) + '.'
        short_sentence = 'A short entry sentence.'

        def page_fixture(name, row):
            path, changelog_file, directory = tree(root, name)
            (path / '.github').mkdir()
            write(directory, '272-alpha.md', '- ' + ' '.join([short_sentence] * 600))
            (path / ARCHIVE).write_text(
                ARCHIVE_TITLE + '\n\n' + ARCHIVE_INTRO + '\n\n## v23 (2026-12-14)\n\n- '
                + ' '.join([long_sentence] * 5) + '\n', encoding='utf-8')
            changelog(changelog_file,
                      '# C\n\nIntro.\n\n## Unreleased\n\nNothing yet.\n\n'
                      '## v25 (2026-12-14)\n\n- ' + ' '.join([short_sentence] * 50) + '\n\n'
                      '## v24 (2026-12-14)\n\n- ' + ' '.join([long_sentence] * 50) + '\n')
            (path / '.github' / 'prose-caps-baseline').write_text(row, encoding='utf-8')
            return path, changelog_file, read(str(directory))

        def fold_in_page_fixture(path, pairs):
            here = os.getcwd()
            os.chdir(path)
            try:
                return captured(apply, 'CHANGELOG.md', 'CHANGELOG.md', pairs, pairs, 'v26',
                                '2026-12-15', 3)
            finally:
                os.chdir(here)

        twenty_three_path, twenty_three_changelog, twenty_three_pairs = page_fixture(
            'twenty-three',
            'CHANGELOG-archive.md median 21 history written before the sentence caps\n')
        code, printed = fold_in_page_fixture(twenty_three_path, twenty_three_pairs)
        page = (twenty_three_path / ARCHIVE).read_text(encoding='utf-8')
        expect('23 a row holds the page median', code, 0)
        expect('23 the page took the long section', '## v24' in page, True)
        expect('23 the live file keeps its own full caps',
               prose_caps.check(twenty_three_changelog, prose_caps.DEFAULTS)[1], [])

        twenty_four_path, twenty_four_changelog, twenty_four_pairs = page_fixture(
            'twenty-four',
            'CHANGELOG-archive.md median 22 history written before the sentence caps\n')
        page_before = (twenty_four_path / ARCHIVE).read_text(encoding='utf-8')
        changelog_before = twenty_four_changelog.read_text(encoding='utf-8')
        code, printed = fold_in_page_fixture(twenty_four_path, twenty_four_pairs)
        expect('24 a row whose number differs fails', code, 1)
        expect('24 the finding names the page median',
               'CHANGELOG-archive.md: median sentence 21 words over the 20 cap' in printed, True)
        expect('24 the failure names the row it changes', 'records 22' in printed, True)
        expect('24 nothing is written', twenty_four_changelog.read_text(encoding='utf-8'),
               changelog_before)
        expect('24 the page is unchanged', (twenty_four_path / ARCHIVE).read_text(encoding='utf-8'),
               page_before)

        twenty_five_path, twenty_five_changelog, twenty_five_pairs = page_fixture(
            'twenty-five',
            'CHANGELOG-archive.md median 21 history written before the sentence caps\n'
            'CHANGELOG-archive.md longest 21 a row with no finding to hold\n')
        code, printed = fold_in_page_fixture(twenty_five_path, twenty_five_pairs)
        expect('25 a row that matches nothing fails', (code, 'drop the row' in printed),
               (1, True))

        # 26. with_corrected: the corrected set's text replaces a shipped name's, a name it holds
        # that the release did not ship is ignored, and a shipped name it lacks keeps the tag's.
        released_pairs = [('272-alpha.md', '- tag two'), ('271-beta.md', '- tag one')]
        corrected_pairs = [('272-alpha.md', '- corrected two'), ('299-later.md', '- later')]
        expect('26 with_corrected replaces, ignores and keeps',
               with_corrected(released_pairs, corrected_pairs),
               [('272-alpha.md', '- corrected two'), ('271-beta.md', '- tag one')])

        # 27. A fold with corrected pairs emits the corrected text and names the released names.
        twenty_six_path, twenty_six_changelog, twenty_six_dir = tree(root, 'twenty-six')
        for name, entry in (('272-alpha.md', '- tag two'), ('271-beta.md', '- tag one')):
            write(twenty_six_dir, name, entry)
        current_pairs = read(str(twenty_six_dir))
        corrected = [('272-alpha.md', '- corrected two')]
        folded, names = fold('# C\n\n## Unreleased\n\nNothing yet.\n\n## v25\n\n- old\n',
                             '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25\n\n- old\n',
                             current_pairs, current_pairs, 'v26', '2026-12-15',
                             corrected_fragments=corrected)
        expect('27 fold emits the corrected text',
               '## v26 (2026-12-15)\n\n- corrected two\n\n- tag one\n\n## v25' in folded, True)
        expect('27 fold names the released names', names, ['272-alpha.md', '271-beta.md'])

        # 28. apply with corrected pairs: the tag's text differs from main, the corrected text is
        # what ships, only the shipped names are deleted, and a later fragment stays.
        twenty_eight_path, twenty_eight_changelog, twenty_eight_dir = tree(root, 'twenty-eight')
        write(twenty_eight_dir, '272-alpha.md', '- corrected two')
        write(twenty_eight_dir, '271-beta.md', '- tag one')
        write(twenty_eight_dir, '299-later.md', '- later')
        current_pairs = read(str(twenty_eight_dir))
        released_only = [('272-alpha.md', '- tag two'), ('271-beta.md', '- tag one')]
        corrected = [('272-alpha.md', '- corrected two')]
        changelog(twenty_eight_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        code = apply(str(twenty_eight_changelog), str(twenty_eight_changelog), released_only,
                     current_pairs, 'v26', '2026-12-15', corrected_fragments=corrected)
        folded = twenty_eight_changelog.read_text(encoding='utf-8')
        expect('28 apply writes', code, 0)
        expect('28 the corrected text ships',
               '## v26 (2026-12-15)\n\n- corrected two\n\n- tag one\n\n## v25' in folded, True)
        expect('28 only the shipped names are deleted',
               sorted(entry.name for entry in twenty_eight_dir.iterdir()), ['299-later.md'])
        expect('28 Unreleased reads the pointer line',
               '## Unreleased\n\nChanges for the next release are in changelog.d/.\n\n## v26'
               in folded, True)

        # 29. apply's mismatch messages: main differs from the corrected text, so the corrected run
        # names the commit's text and writes nothing; with no corrected text, the same bytes take
        # the changed-after-tag message and write nothing.
        twenty_nine_path, twenty_nine_changelog, twenty_nine_dir = tree(root, 'twenty-nine')
        write(twenty_nine_dir, '272-alpha.md', '- main text')
        current_pairs = read(str(twenty_nine_dir))
        released_only = [('272-alpha.md', '- tag text')]
        corrected = [('272-alpha.md', '- corrected text')]
        changelog(twenty_nine_changelog,
                  '# C\n\n## Unreleased\n\nNothing yet.\n\n## v25 (2026-12-14)\n\n- old\n')
        before = twenty_nine_changelog.read_text(encoding='utf-8')
        code, printed = captured(apply, str(twenty_nine_changelog), str(twenty_nine_changelog),
                                 released_only, current_pairs, 'v26', '2026-12-15', 2, None,
                                 corrected)
        expect('29 the corrected mismatch is named',
               (code, 'differs from the corrected text the named commit holds' in printed),
               (1, True))
        expect('29 the corrected mismatch writes nothing',
               twenty_nine_changelog.read_text(encoding='utf-8'), before)
        code, printed = captured(apply, str(twenty_nine_changelog), str(twenty_nine_changelog),
                                 released_only, current_pairs, 'v26', '2026-12-15')
        expect('29 the changed-after-tag message without corrected text',
               (code, 'the fragment changed after the tag' in printed), (1, True))
        expect('29 the changed-after-tag refusal writes nothing',
               twenty_nine_changelog.read_text(encoding='utf-8'), before)

        # 30. caps: a 40-word sentence passes and a 41-word one is refused with its finding; a
        # heading entry is judged the same way, and an absent directory passes.
        thirty_path, thirty_changelog, thirty_dir = tree(root, 'thirty')
        write(thirty_dir, '272-at-cap.md', '- ' + ' '.join(['word'] * 40) + '.')
        expect('30 a 40-word sentence passes', captured(main, ['caps', str(thirty_dir)]),
               (0, ''))
        write(thirty_dir, '272-at-cap.md', '- ' + ' '.join(['word'] * 41) + '.')
        code, printed = captured(main, ['caps', str(thirty_dir)])
        expect('30 a 41-word sentence is refused', code, 1)
        expect('30 the finding names the fragment and the sentence',
               f'{thirty_dir / "272-at-cap.md"}: longest sentence 41 words over the 40 cap' in printed,
               True)
        write(thirty_dir, '272-at-cap.md', '### Fixed\n\n- ' + ' '.join(['word'] * 41) + '.')
        expect('30 a heading entry is judged',
               captured(main, ['caps', str(thirty_dir)])[0], 1)
        expect('30 an absent directory passes',
               captured(main, ['caps', str(root / 'thirty-absent')]), (0, ''))

    print('changelog_fragments selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    try:
        if argv == ['--selftest']:
            return selftest()
        if len(argv) == 2 and argv[0] == 'order':
            print('\n'.join(order([entry.name for entry in Path(argv[1]).glob('*.md')])))
            return 0
        if len(argv) == 2 and argv[0] == 'text':
            print(text(argv[1]))
            return 0
        if len(argv) == 2 and argv[0] == 'caps':
            found = cap_findings(argv[1])
            for finding in found:
                print(f'changelog_fragments: {finding}', file=sys.stderr)
            return 1 if found else 0
    except FragmentsError as error:
        print(f'changelog_fragments: {error}', file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
