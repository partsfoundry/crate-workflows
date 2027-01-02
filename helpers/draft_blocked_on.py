#!/usr/bin/env python3
"""A draft pull request says what it is blocked on.

    printf '%s' "$PR_BODY" | python3 draft_blocked_on.py --draft true
    python3 draft_blocked_on.py --selftest

Exit 0 when the pull request is not a draft, or when its body carries a `Blocked on:` line
naming something. Exit 1 when it is a draft and the body carries no such line, and the message
names the line to add. Exit 2 on bad usage or a body that cannot be read.

**The line.** A line that begins `Blocked on:` (leading whitespace, a quote marker or a bullet
allowed, case ignored) with at least one letter or digit after the colon. Any words count: the
check can tell whether a statement is there, not whether it is true, which is the reviewer's
question. So `Blocked on: nothing at all` passes.

**Where it is read.** In the body, on a visible line outside a fenced code block and outside an
HTML comment. One inside a fenced code block is a quoted example and not a statement, and one
inside an HTML comment is hidden; the check reads each as absent. A fenced block opens on a run of
three or more backticks or tildes, unless another backtick follows a backtick run on its line. It
closes only on a run of the same mark at least as long as the run that opened it, with nothing but
spaces or tabs after it. A body with no line at all is absent.

The helper reads the body it is given, on standard input or from `--body-file`, and never calls
the API, so its selftest needs no token.

Name: provisional, from the draft pull request lane (2026-12-15).
"""
import re
import sys

FENCE = re.compile(r'\s*(`{3,}(?!.*`)|~{3,})')
LINE = re.compile(r'^[>*\s-]*Blocked[ \t]+on[ \t]*:[ \t]*(.*)$', re.IGNORECASE)
CONTENT = re.compile(r'[A-Za-z0-9]')
CODE_OR_COMMENT = re.compile(r'`[^`]*`|<!--')


def visible_text(line, hidden):
    """(the text of `line` outside HTML comments, whether a comment is still open after it).

    `hidden` says whether a comment was open before the line. A `<!--` inside an inline code span
    opens nothing.
    """
    shown = ''
    while True:
        if hidden:
            _, closed, line = line.partition('-->')
            if not closed:
                return shown, True
        opening = next((m for m in CODE_OR_COMMENT.finditer(line) if m.group() == '<!--'), None)
        if opening is None:
            return shown + line, False
        shown += line[:opening.start()]
        line = line[opening.end():]
        hidden = True


def visible_lines(body):
    """Each line outside a fenced code block, with HTML comments stripped (provisional name)."""
    fence = None
    hidden = False
    for line in body.splitlines():
        mark = None if hidden else FENCE.match(line)
        if mark:
            if fence is None:
                fence = mark.group(1)
            elif (mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence)
                  and not line[mark.end():].strip(' \t')):
                fence = None
            continue
        if fence:
            continue
        shown, hidden = visible_text(line, hidden)
        yield shown


def blocked_on(body):
    """The words after the first visible `Blocked on:` line outside a fence, or None."""
    for shown in visible_lines(body):
        match = LINE.match(shown)
        if match and CONTENT.search(match.group(1)):
            return match.group(1).strip()
    return None


def verdict(body, draft):
    """(exit code, message). A pull request that is not a draft always passes."""
    if not draft:
        return 0, ''
    if blocked_on(body) is not None:
        return 0, ''
    return 1, (
        'draft pull request: the body names nothing it is blocked on. '
        'Add a visible line saying what has not happened yet, for example:\n'
        '  Blocked on: waiting for #123\n'
        'A quoted example inside a code block or a line inside an HTML comment does not count. '
        'When the thing has happened, mark the pull request ready.')


def selftest():
    cases = [
        # (label, body, draft, wanted exit)
        ('a draft names its blocker', 'Blocked on: waiting for #123\n', True, 0),
        ('a draft with nothing after the colon', 'Blocked on:\n', True, 1),
        ('a draft with no line', 'Ready for review.\n', True, 1),
        ('a ready pull request needs no line', 'Ready for review.\n', False, 0),
        ('a quoted example is not a statement',
         'Example:\n```\nBlocked on: waiting for #123\n```\n', True, 1),
        ('a line hidden in a comment does not count', '<!-- Blocked on: waiting for #123 -->\n', True, 1),
        ('a multi-line comment does not count', '<!--\nBlocked on: waiting for #123\n-->\n', True, 1),
        ('a visible line with a trailing comment counts', 'Blocked on: waiting for #123 <!-- note -->\n', True, 0),
        ('words only in a comment do not count', 'Blocked on: <!-- waiting for #123 -->\n', True, 1),
        ('a comment mark in a code span hides nothing',
         'Drop the `<!--` mark.\n\nBlocked on: waiting for #123\n', True, 0),
        ('a comment mark in a fence hides nothing',
         '```\n<!--\n```\nBlocked on: waiting for #123\n', True, 0),
        ('a fence mark in a comment opens no fence',
         '<!--\n```\n-->\nBlocked on: waiting for #123\n', True, 0),
        ('an empty hidden line does not', '<!-- Blocked on: -->\n', True, 1),
        ('nothing at all is a statement', 'Blocked on: nothing at all\n', True, 0),
        ('mid-line prose is not a statement', 'We were blocked on: it once.\n', True, 1),
        ('a CRLF body', 'Blocked on: waiting for #123\r\n', True, 0),
        ('a four-backtick fence quotes three-backtick fences and a line after it counts',
         '````\n```text\nBlocked on: inside the fence\n```\n````\nBlocked on: waiting for #570\n',
         True, 0),
        ('a quoted example inside a four-backtick fence is absent',
         '````\n```text\nBlocked on: waiting for #123\n```\n````\n',
         True, 1),
        ('an odd number of shorter runs inside a longer fence hides no line after it',
         '````\n```\n````\nBlocked on: waiting for #570\n', True, 0),
        ('a run of the other mark inside a fence closes nothing',
         '```\n~~~\nBlocked on: waiting for #123\n```\n', True, 1),
        ('a run longer than the opener closes the fence',
         '```\ntext\n````\nBlocked on: waiting for #123\n', True, 0),
        ('a fence that opens with a language name closes no open fence',
         '```text\n```sh\n```\nBlocked on: waiting for #123\n', True, 0),
        ('a closing fence followed only by spaces closes the fence',
         '```\nBlocked on: inside the fence\n```   \nBlocked on: waiting for #123\n', True, 0),
        ('a closing fence followed only by a tab closes the fence',
         '```\nBlocked on: inside the fence\n```\t\nBlocked on: waiting for #123\n', True, 0),
        ('a code span of three backticks on its own line opens no fence',
         '```make```\n\n```make test```\n\nBlocked on: waiting for #123\n', True, 0),
        ('a line of sixty thousand dashes is not a blocker', '-' * 60000, True, 1),
    ]
    failed = 0
    for label, body, draft, want in cases:
        code, _ = verdict(body, draft)
        if code != want:
            failed += 1
            print(f'FAIL {label}: exit {code}, wanted {want}', file=sys.stderr)
    code, message = verdict('Ready for review.\n', True)
    if (code != 1 or 'Blocked on: waiting for #123' not in message
            or 'visible' not in message or 'HTML comment' not in message):
        failed += 1
        print(f'FAIL the failure does not name the line to add: {message!r}', file=sys.stderr)
    quoted = '````\n```text\nBlocked on: inside the fence\n```\n````\nBlocked on: waiting for #570\n'
    if blocked_on(quoted) != 'waiting for #570':
        failed += 1
        print(f'FAIL a four-backtick fence returned {blocked_on(quoted)!r}', file=sys.stderr)
    print('draft_blocked_on selftest: %s' % ('FAILED' if failed else 'ok'))
    return 1 if failed else 0


def main(argv):
    if '--selftest' in argv:
        return selftest()
    draft = None
    body_path = None
    i = 1
    while i < len(argv):
        if argv[i] == '--draft' and i + 1 < len(argv):
            draft = argv[i + 1].strip().lower()
            i += 2
        elif argv[i] == '--body-file' and i + 1 < len(argv):
            body_path = argv[i + 1]
            i += 2
        else:
            print(__doc__, file=sys.stderr)
            return 2
    if draft in ('true', '1', 'yes'):
        is_draft = True
    elif draft in ('false', '0', 'no'):
        is_draft = False
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        if body_path is None:
            body = sys.stdin.read()
        else:
            with open(body_path, encoding='utf-8') as f:
                body = f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f'draft_blocked_on: could not read the body: {e}', file=sys.stderr)
        return 2
    code, message = verdict(body, is_draft)
    if message:
        print(message, file=sys.stderr)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv))
