#!/usr/bin/env python3
"""Move a caller workflow to a new release without losing the inputs the caller set.

    python3 adopt_callers.py TEMPLATE CALLER WORKFLOWS_DIR
    python3 adopt_callers.py --selftest

TEMPLATE is a release's `scaffold/caller-workflows/<file>` with its placeholders filled. CALLER is
the repository's own copy of that file, which may not exist yet. WORKFLOWS_DIR is the release's
`.github/workflows`, which holds each reusable workflow the caller calls. The merged file goes to
standard output, and each input it keeps or drops is reported on standard error.

The template supplies the file. Within each job's `with:` block:

- an input the caller set keeps the caller's value. When that value differs from the template's,
  the caller's comment lines above it stay too, since they explain the caller's choice;
- an input the template adds and the caller lacks arrives with the template's default;
- an input only the caller sets stays when the called workflow still declares it under
  `workflow_call.inputs`, and is dropped (and reported) when the release removed it.

A plain copy of the template would drop every input the template does not list, such as
`allow-unpublished: true` on a fixture crate, and the adopting pull request would then fail the
checks that input relaxes. Exit 0 merged, 1 a called workflow is missing from WORKFLOWS_DIR, 2 bad
usage.
"""

import re
import sys
from pathlib import Path

JOB = re.compile(r'^  ([A-Za-z0-9_-]+):\s*$')
USES = re.compile(r'^    uses:\s*\S*/\.github/workflows/([A-Za-z0-9_.-]+\.ya?ml)@')
WITH = re.compile(r'^    with:\s*$')
KEY = re.compile(r'^      ([A-Za-z0-9_-]+):')
COMMENT = re.compile(r'^      #')


def indent(line):
    return len(line) - len(line.lstrip(' '))


def job_spans(lines):
    """{job: (start, end)} for the top-level `jobs:` map, by line index."""
    spans, current, start, in_jobs, end = {}, None, 0, False, len(lines)
    for i, line in enumerate(lines):
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if line.strip() and indent(line) == 0 and not line.startswith('#'):
            end = i
            break
        m = JOB.match(line)
        if m:
            if current:
                spans[current] = (start, i)
            current, start = m.group(1), i
    if current:
        spans[current] = (start, end)
    return spans


def with_block(lines, start, end):
    """(with_line, block_end, [entries]) for a job's `with:` block, or None when it has none.

    An entry is (key, comment_lines, value_lines): the comment lines directly above the key at the
    entry's indentation, the key line and any deeper continuation lines.
    """
    for i in range(start, end):
        if WITH.match(lines[i]):
            break
    else:
        return None
    entries, pending, j = [], [], i + 1
    while j < end:
        line = lines[j]
        if not line.strip():
            j += 1
            continue
        if indent(line) < 6:
            break
        if COMMENT.match(line):
            pending.append(line)
            j += 1
            continue
        m = KEY.match(line)
        if not m:
            break
        value = [line]
        j += 1
        while j < end and (not lines[j].strip() or indent(lines[j]) > 6):
            value.append(lines[j])
            j += 1
        while value and not value[-1].strip():
            value.pop()
            j -= 1
        entries.append((m.group(1), pending, value))
        pending = []
    block_end = j - len(pending)
    return i, block_end, entries


def called(lines, start, end):
    for i in range(start, end):
        m = USES.match(lines[i])
        if m:
            return i, m.group(1)
    return None, None


def declared_inputs(text):
    """The input names a reusable workflow declares under `on.workflow_call.inputs`."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.match(r'^\s*workflow_call:\s*$', line):
            base = indent(line)
            break
    else:
        return set()
    names, inputs_indent = set(), None
    for line in lines[i + 1:]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if indent(line) <= base:
            break
        if inputs_indent is None:
            if re.match(r'^\s*inputs:\s*$', line):
                inputs_indent = indent(line)
            continue
        if indent(line) <= inputs_indent:
            break
        m = re.match(r'^\s*([A-Za-z0-9_-]+):', line)
        if m and indent(line) == inputs_indent + 2:
            names.add(m.group(1))
    return names


def merge(template, caller, declared_for, report):
    """The template's text with the caller's inputs carried over.

    declared_for(workflow file name) returns the inputs that workflow declares, or None when the
    release has no such workflow. report(line) receives one line for each input kept or dropped.
    """
    if caller is None:
        return template
    t_lines, c_lines = template.splitlines(), caller.splitlines()
    t_jobs, c_jobs = job_spans(t_lines), job_spans(c_lines)
    out, cursor = [], 0
    for job, (start, end) in sorted(t_jobs.items(), key=lambda kv: kv[1][0]):
        if job not in c_jobs:
            continue
        c_block = with_block(c_lines, *c_jobs[job])
        if not c_block or not c_block[2]:
            continue
        uses_at, workflow = called(t_lines, start, end)
        if workflow is None:
            continue
        declared = declared_for(workflow)
        if declared is None:
            raise LookupError('%s calls %s, which the release does not have' % (job, workflow))
        caller_entries = {key: (comments, value) for key, comments, value in c_block[2]}
        t_block = with_block(t_lines, start, end)
        template_keys = set()
        merged = []
        for key, comments, value in (t_block[2] if t_block else []):
            template_keys.add(key)
            if key in caller_entries:
                c_comments, c_value = caller_entries[key]
                if [v.strip() for v in c_value] != [v.strip() for v in value]:
                    report('%s: kept the caller\'s %s' % (job, key))
                    merged.append(c_comments + c_value)
                    continue
            merged.append(comments + value)
        for key, comments, value in c_block[2]:
            if key in template_keys:
                continue
            if key in declared:
                report('%s: kept the caller\'s %s, which the template does not list' % (job, key))
                merged.append(comments + value)
            else:
                report('%s: dropped %s, which %s no longer declares' % (job, key, workflow))
        body = [line for entry in merged for line in entry]
        if t_block:
            out.extend(t_lines[cursor:t_block[0] + 1])
            out.extend(body)
            cursor = t_block[1]
        elif body:
            out.extend(t_lines[cursor:uses_at + 1])
            out.append('    with:')
            out.extend(body)
            cursor = uses_at + 1
    out.extend(t_lines[cursor:])
    return '\n'.join(out) + ('\n' if template.endswith('\n') else '')


def main(argv):
    if '--selftest' in argv:
        return selftest()
    if len(argv) != 3:
        print('usage: adopt_callers.py TEMPLATE CALLER WORKFLOWS_DIR', file=sys.stderr)
        return 2
    template_path, caller_path, workflows = (Path(a) for a in argv)
    caller = caller_path.read_text(encoding='utf-8') if caller_path.is_file() else None

    def declared_for(name):
        path = workflows / name
        return declared_inputs(path.read_text(encoding='utf-8')) if path.is_file() else None

    def report(line):
        print('%s: %s' % (caller_path.name, line), file=sys.stderr)

    try:
        sys.stdout.write(merge(template_path.read_text(encoding='utf-8'), caller, declared_for, report))
    except LookupError as error:
        print('adopt_callers: %s: %s' % (caller_path.name, error), file=sys.stderr)
        return 1
    return 0


CHECK_WORKFLOW = """on:
  workflow_call:
    inputs:
      targets:
        type: string
        default: ''
      exclude-features:
        description: >-
          Features left out of the all-features pass.
        type: string
        default: ''
      allow-unpublished:
        type: boolean
        default: false
jobs:
  lag:
    runs-on: ubuntu-latest
"""

PROOFS_WORKFLOW = """on:
  workflow_call:
    inputs:
      loom-max-preemptions:
        type: string
        default: ''
"""

CHECK_TEMPLATE = """name: check
permissions:
  contents: read
jobs:
  check:
    permissions:
      contents: read
    uses: partsfoundry/crate-workflows/.github/workflows/check.yml@%s
    with:
      # Bare-metal targets the crate builds for.
      targets: ''
      # Features that cannot be combined.
      exclude-features: ''
"""

# The canary's caller before v11: its own allow-unpublished, an input v11 no longer declares, and a
# target list of its own.
CHECK_CALLER = """name: check
permissions:
  contents: read
jobs:
  check:
    permissions:
      contents: read
    uses: partsfoundry/crate-workflows/.github/workflows/check.yml@%s
    with:
      # The crate's own boards.
      targets: 'riscv64gc-unknown-none-elf'
      # A fixture that nobody publishes, so the manifest carries publish = false.
      allow-unpublished: true
      # An input the release removed.
      retired-input: 'x'
"""

CHECK_MERGED = """name: check
permissions:
  contents: read
jobs:
  check:
    permissions:
      contents: read
    uses: partsfoundry/crate-workflows/.github/workflows/check.yml@%s
    with:
      # The crate's own boards.
      targets: 'riscv64gc-unknown-none-elf'
      # Features that cannot be combined.
      exclude-features: ''
      # A fixture that nobody publishes, so the manifest carries publish = false.
      allow-unpublished: true
"""

PROOFS_TEMPLATE = """name: proofs
jobs:
  proofs:
    uses: partsfoundry/crate-workflows/.github/workflows/proofs.yml@%s
"""

PROOFS_CALLER = """name: proofs
jobs:
  proofs:
    uses: partsfoundry/crate-workflows/.github/workflows/proofs.yml@%s
    with:
      # The models need a bound.
      loom-max-preemptions: '3'
"""


def selftest():
    new, old = 'b' * 40, 'a' * 40
    workflows = {'check.yml': declared_inputs(CHECK_WORKFLOW),
                 'proofs.yml': declared_inputs(PROOFS_WORKFLOW)}
    failures, reports = [], []

    def expect(label, got, want):
        if got != want:
            failures.append('%s:\n got %r\nwant %r' % (label, got, want))

    expect('declared inputs are read from workflow_call',
           workflows['check.yml'], {'targets', 'exclude-features', 'allow-unpublished'})
    merged = merge(CHECK_TEMPLATE % new, CHECK_CALLER % old, workflows.get, reports.append)
    # A plain copy, the behavior this helper replaces, loses allow-unpublished and fails here.
    expect('a plain copy is not the merge', merged != CHECK_TEMPLATE % new, True)
    expect('caller values kept, new input added, removed input dropped', merged, CHECK_MERGED % new)
    expect('each kept and dropped input is reported', reports, [
        "check: kept the caller's targets",
        "check: kept the caller's allow-unpublished, which the template does not list",
        'check: dropped retired-input, which check.yml no longer declares',
    ])
    reports.clear()
    same = merge(CHECK_TEMPLATE % new, CHECK_TEMPLATE % old, workflows.get, reports.append)
    expect('a caller that set only the defaults becomes the template', same, CHECK_TEMPLATE % new)
    expect('and nothing is reported', reports, [])
    expect('a caller that does not exist yet becomes the template',
           merge(CHECK_TEMPLATE % new, None, workflows.get, reports.append), CHECK_TEMPLATE % new)
    expect('a with: block the template lacks is added after uses:',
           merge(PROOFS_TEMPLATE % new, PROOFS_CALLER % old, workflows.get, reports.append),
           PROOFS_CALLER % new)
    try:
        merge(CHECK_TEMPLATE % new, CHECK_CALLER % old, {}.get, reports.append)
        failures.append('a called workflow missing from the release was not refused')
    except LookupError:
        pass
    for line in failures:
        print('FAIL ' + line, file=sys.stderr)
    if failures:
        return 1
    print('adopt_callers selftest ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
