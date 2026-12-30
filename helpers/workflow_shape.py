#!/usr/bin/env python3
"""The template's workflows keep their shape: reusable ones declare permissions, the
per-pull-request, weekly and mutation workflows start with the lag check, one job loses no budget,
and a failure keeps its status.

    python3 workflow_shape.py [--workflows-dir .github/workflows] [--callers DIR ...] [--selftest]

This is the rung-two gate for the invariants the lag check and the budget check each depend
on. The lag check is "the first job of every reusable workflow": a workflow reordered so some
other job runs first lets a stale pin burn twenty minutes of runner before it finds out. The
budget lint (helpers/job_budget.py) is the other half and runs beside this one.

A reusable workflow declares its permissions at the top, or else on every job but the ones
INHERITS_CALLER names, each with its reason. Such a job holds exactly what the caller grants: a
job that asked by name for a permission the caller had not granted would fail the caller's whole
run at startup, so a job whose permission is the caller's choice can only inherit it.

The swallow rule judges every workflow file, the template's and a caller's. A job that calls a
reusable workflow may not set `continue-on-error: true`, because that silences a required check in
a run GitHub does not associate with the pull request. A pipeline into `tee` keeps its status:
the step names `shell: bash`, the workflow or job defaults to it, or the step sets `-o pipefail`.
"""

import re
import sys
from pathlib import Path

# Which files are reusable at all, and which must open with the lag job.
LAG_FIRST = ('check.yml', 'proofs.yml', 'weekly.yml', 'fuzz.yml', 'mutation.yml')
REUSABLE = LAG_FIRST + ('release.yml', 'label.yml', 'hold.yml', 'ruled.yml', 'arm.yml',
                        'stale-pull-requests.yml', 'agent-review.yml')

# {workflow: {job: reason}}: the jobs that take the caller's token as granted.
INHERITS_CALLER = {
    'hold.yml': {
        'rerun': 'reruns hold runs with actions: write on the scheduled event only; a caller on an '
                 'older scaffold grants no such scope and never schedules it, so asking by name would '
                 'fail its required check at startup',
    },
    'weekly.yml': {
        'compared-crates': 'files the crate\'s compared-crates issue with issues: write when the caller '
                           'grants it, and warns when it does not, without failing the run',
        'weekly-issue': 'files the crate\'s issue for a red weekly with issues: write when the caller '
                        'grants it, and warns when it does not, without failing the run',
    },
    'label.yml': {
        'label': 'reruns the newest hold run with actions: write after it removes a needs-architect '
                 'no rule supports; a caller on an older scaffold grants no such scope, so asking by '
                 'name would fail its label run at startup',
    },
    'mutation.yml': {
        'mutation-issue': 'files the crate\'s issue with issues: write when the caller grants it, '
                          'and warns when it does not, without failing the run',
    },
    'stale-pull-requests.yml': {
        'stale': 'labels and comments with issues: write and pull-requests: write when the caller '
                 'sweeps; the dry run of selftest.yml grants read only, so asking by name would '
                 'fail it at startup',
    },
    'agent-review.yml': {
        'report': 'it takes the caller\'s grant; the dry-run selftest grants read only and names no '
                  'write permission, so a job asking for statuses: write by name would fail it at '
                  'startup',
    },
}


def jobs_of(text):
    """[job keys] in file order, top-level `jobs:` only, by indentation."""
    out, in_jobs = [], False
    for line in text.splitlines():
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if in_jobs and re.match(r'^\S', line) and not line.startswith('#'):
            break
        if in_jobs:
            m = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
            if m:
                out.append(m.group(1))
    return out


def has_workflow_call(text):
    return bool(re.search(r'^\s*workflow_call:\s*$', text, re.M)) or \
        'workflow_call: {}' in text


def has_permissions(text):
    return bool(re.search(r'^permissions:', text, re.M))


def jobs_without_permissions(text):
    """[job keys] whose block has no `permissions:` of its own, in file order."""
    out, in_jobs, job, seen = [], False, None, False
    for line in text.splitlines() + ['end:']:
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        top = re.match(r'^\S', line) and not line.startswith('#')
        m = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
        if (m or top) and job is not None and not seen:
            out.append(job)
        if top:
            break
        if m:
            job, seen = m.group(1), False
        elif re.match(r'^    permissions:', line):
            seen = True
    return out


# A job that can upload to crates.io carries the name gate before its first cargo command. The
# order is the rule: a gate after the publish has judged nothing, and a job naming the step in a
# comment has not run it.
PUBLISHES = re.compile(r'\bcargo\s+(?:publish|package)\b')
GATE = 'name_block.py'
GATE_MODE = '--ratified'


def job_spans(text):
    """`[(job, start, end)]`, top-level `jobs:` entries only, as line indexes."""
    spans, in_jobs, job, start = [], False, None, 0
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if re.match(r'^\S', line) and not line.startswith('#'):
            break
        found = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
        if found:
            if job is not None:
                spans.append((job, start, index))
            job, start = found.group(1), index
    if job is not None:
        spans.append((job, start, len(lines)))
    return spans


def command_body(body):
    """`[(index, line)]` with comments and YAML keys that only name a command dropped."""
    keys = ('#', '- name:', 'name:', 'description:', 'if:', 'with:')
    return [(index, line) for index, line in enumerate(body)
            if not line.lstrip().startswith(keys)]


def unguarded_publish_jobs(text):
    """`[job]` that runs cargo publish or package without the name gate above its first command."""
    out = []
    lines = text.splitlines()
    for job, start, end in job_spans(text):
        body = command_body(lines[start:end])
        first = next((position for position, (_index, line) in enumerate(body)
                      if PUBLISHES.search(line)), None)
        if first is None:
            continue
        before = [line for _index, line in body[:first]]
        if not (any(GATE in line for line in before) and
                any(GATE_MODE in line for line in before)):
            out.append(job)
    return out


# The swallow rule, taken from nife's helpers/workflow_swallows.py. A job that calls a reusable
# workflow may not silence it at the call site, and a pipeline into `tee` keeps the status of the
# command before it.
TEE = re.compile(r'\|\s*(sudo\s+)?tee\b')
HARMLESS_HEAD = re.compile(r'^\s*(echo|printf)\b')
STEP_START = re.compile(r'^(\s*)-\s+\S')
KEY = re.compile(r'^(\s*)([A-Za-z_][\w-]*):')


def indent(line):
    return len(line) - len(line.lstrip(' '))


def significant(line):
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith('#')


def steps_of(lines):
    """`[(start, end, dash_indent, job_start, job_end)]` for each `- ` item under a `steps:`."""
    out = []
    index = 0
    count = len(lines)
    while index < count:
        found = KEY.match(lines[index])
        if found and found.group(2) == 'steps' and lines[index].rstrip().endswith(':'):
            key_indent = len(found.group(1))
            above = index - 1
            while above >= 0 and not (significant(lines[above]) and indent(lines[above]) < key_indent
                                      and KEY.match(lines[above])):
                above -= 1
            job_start = max(above, 0)
            job_indent = indent(lines[job_start])
            end = index + 1
            while end < count and (not significant(lines[end]) or indent(lines[end]) > job_indent):
                end += 1
            dash = None
            starts = []
            for at in range(index + 1, end):
                match = STEP_START.match(lines[at])
                if not match or not significant(lines[at]):
                    continue
                if dash is None:
                    dash = len(match.group(1))
                if len(match.group(1)) == dash:
                    starts.append(at)
            for position, start in enumerate(starts):
                stop = starts[position + 1] if position + 1 < len(starts) else end
                while stop > start + 1 and not significant(lines[stop - 1]):
                    stop -= 1
                out.append((start, stop, dash, job_start, end))
            index = end
            continue
        index += 1
    return out


def step_key(lines, start, end, dash, key):
    """The value of `key` at this step's own key level, or None."""
    for at in range(start, end):
        line = lines[at]
        text = line[dash + 2:] if at == start else line
        if at != start and indent(line) != dash + 2:
            continue
        match = re.match(r'\s*%s:\s*(.*?)\s*(#.*)?$' % re.escape(key), text)
        if match:
            return match.group(1)
    return None


def defaults_shell(lines, start, end, key_indent):
    """The `shell:` a `defaults: run:` block names at `key_indent`, or ''."""
    prefix = ' ' * key_indent
    for at in range(start, end):
        if re.match(r'^' + re.escape(prefix) + r'defaults:\s*$', lines[at]):
            for item in range(at + 1, end):
                line = lines[item]
                if significant(line) and indent(line) <= key_indent:
                    break
                match = re.match(r'^\s+shell:\s*([^#\s]+)\s*(#.*)?$', line)
                if match:
                    return match.group(1)
    return ''


def job_calls_reusable(lines, start, end):
    return any(re.match(r'^    uses:\s*\S', line) for line in lines[start + 1:end])


def job_continue_on_error(lines, start, end):
    for line in lines[start + 1:end]:
        match = re.match(r'^    continue-on-error:\s*([^#\s][^#]*?)?\s*(#.*)?$', line)
        if match:
            value = (match.group(1) or '').strip()
            if value and value != 'false':
                return value
    return None


def swallow_problems(path, text):
    """Findings for the two swallow rules in one workflow file."""
    out = []
    lines = text.splitlines()
    for job, start, end in job_spans(text):
        if not job_calls_reusable(lines, start, end):
            continue
        value = job_continue_on_error(lines, start, end)
        if value is not None:
            out.append(f'{path}: the job {job!r} calls a reusable workflow and sets '
                       f'continue-on-error: {value}; a caller may not silence a shared gate, '
                       'because GitHub does not associate that required check with the pull '
                       'request')
    workflow_shell = defaults_shell(lines, 0, len(lines), 0)
    for start, end, dash, job_start, job_end in steps_of(lines):
        body = '\n'.join(lines[start:end])
        if not TEE.search(body):
            continue
        shell = (step_key(lines, start, end, dash, 'shell') or '').strip()
        if not shell:
            shell = defaults_shell(lines, job_start, job_end, 4) or workflow_shell
        pipefail = shell == 'bash' or bool(
            re.search(r'set\s+-[a-z]*o\s+pipefail|set\s+-o\s+pipefail', body))
        for at in range(start, end):
            line = lines[at]
            if line.lstrip().startswith('#') or not TEE.search(line):
                continue
            head = TEE.split(line)[0]
            head = re.sub(r'^\s*(-\s*)?run:\s*\|?\s*', '', head)
            if HARMLESS_HEAD.match(head):
                continue
            if not pipefail:
                out.append(f'{path}:{at + 1}: a pipeline into `tee` without pipefail exits with '
                           '`tee`\'s status, which is success. Give the step `shell: bash` or '
                           '`set -o pipefail`.')
    return out


def workflow_names(directory):
    root = Path(directory)
    if not root.is_dir():
        return []
    return sorted(path.name for path in root.iterdir()
                  if path.is_file() and path.suffix in ('.yml', '.yaml'))


def problems(dirpath, subset=None, callers=False):
    out = []
    root = Path(dirpath)
    if callers:
        for name in (subset or workflow_names(dirpath)):
            path = root / name
            if not path.is_file():
                out.append(f'{path}: missing')
                continue
            out.extend(swallow_problems(path, path.read_text()))
        return out
    for name in (subset or REUSABLE):
        path = root / name
        if not path.is_file():
            out.append(f'{path}: missing')
            continue
        text = path.read_text()
        if not has_workflow_call(text):
            out.append(f'{name}: no workflow_call; callers cannot reach it')
        if not has_permissions(text):
            allowed = INHERITS_CALLER.get(name, {})
            bare = [j for j in jobs_without_permissions(text) if j not in allowed]
            if bare:
                out.append(f'{name}: no top-level permissions, and {", ".join(bare)} name none; '
                           'those jobs inherit the caller token\'s full reach')
        for job in unguarded_publish_jobs(text):
            out.append(f'{name}: the job {job!r} runs cargo publish or package with no '
                       'name_block.py --ratified step before it; a release must refuse an '
                       'unratified public name before it uploads')
        if name in LAG_FIRST:
            jobs = jobs_of(text)
            if not jobs or jobs[0] != 'lag':
                out.append(f'{name}: the first job is {jobs[0] if jobs else "none"!r}; the lag check goes first, '
                           'so a stale pin fails before anything burns runner time')
    for name in (subset or workflow_names(dirpath)):
        path = root / name
        if path.is_file():
            out.extend(swallow_problems(path, path.read_text()))
    return out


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
        (root / 'check.yml').write_text('name: check\non:\n  workflow_call:\npermissions: {}\njobs:\n'
                                        '  lag:\n    runs-on: x\n  fmt:\n    runs-on: x\n')
        (root / 'release.yml').write_text('on: workflow_call: {}\npermissions: {}\njobs:\n'
                                          '  gate:\n    steps: []\n')
        expect('clean', problems(root, ('check.yml', 'release.yml')), [])
        (root / 'check.yml').write_text('on:\n  workflow_call:\njobs:\n  fmt:\n    steps: []\n  lag:\n    steps: []\n')
        got = problems(root, ('check.yml',))
        expect('two findings when lag is not first and permissions are gone', len(got), 2)
        expect('the finding names the job', any('fmt' in g for g in got), True)

        # No top-level block: every job names its own, but a job INHERITS_CALLER lists.
        each = ('on:\n  workflow_call:\njobs:\n  lag:\n    runs-on: x\n    permissions:\n'
                '      contents: read\n  mutation-issue:\n    runs-on: x\n')
        (root / 'mutation.yml').write_text(each)
        expect('a listed job inherits', problems(root, ('mutation.yml',)), [])
        (root / 'mutation.yml').write_text(each + '  other:\n    runs-on: x\n')
        got = problems(root, ('mutation.yml',))
        expect('an unlisted job may not', (len(got), 'other' in got[0]), (1, True))
        (root / 'check.yml').write_text(each.replace('mutation-issue', 'fmt'))
        got = problems(root, ('check.yml',))
        expect('the list is per workflow', (len(got), 'fmt' in got[0]), (1, True))

        # A job that can upload carries the name gate before its first cargo command.
        publishing = ('on: workflow_call: {}\npermissions: {}\njobs:\n'
                      '  publish:\n    steps:\n      - run: cargo publish --dry-run\n')
        (root / 'release.yml').write_text(publishing)
        got = problems(root, ('release.yml',))
        expect('a publish without the gate', (len(got), 'publish' in got[0]), (1, True))
        (root / 'release.yml').write_text(publishing.replace(
            '      - run: cargo publish --dry-run\n',
            '      - run: python3 helpers/name_block.py check --ratified x.rs\n'
            '      - run: cargo publish --dry-run\n'))
        expect('a gate before the publish', problems(root, ('release.yml',)), [])
        (root / 'release.yml').write_text(publishing.replace(
            '      - run: cargo publish --dry-run\n',
            '      - run: cargo publish --dry-run\n'
            '      - run: python3 helpers/name_block.py check --ratified x.rs\n'))
        got = problems(root, ('release.yml',))
        expect('a gate after the publish', (len(got), 'publish' in got[0]), (1, True))

        # A caller may not put continue-on-error on the job that calls a reusable workflow.
        caller = ('name: ci\non:\n  pull_request:\npermissions:\n  contents: read\njobs:\n'
                  '  check:\n    uses: partsfoundry/crate-workflows/.github/workflows/check.yml@'
                  + '0' * 40 + '\n')
        (root / 'caller.yml').write_text(caller)
        expect('a caller job with no swallow passes',
               problems(root, ('caller.yml',), callers=True), [])
        (root / 'caller.yml').write_text(caller.replace(
            '  check:\n', '  check:\n    continue-on-error: true\n'))
        got = problems(root, ('caller.yml',), callers=True)
        expect('continue-on-error on a reusable-workflow job',
               (len(got), bool(got) and 'check' in got[0]), (1, True))
        (root / 'caller.yml').write_text(caller.replace(
            '  check:\n', '  check:\n    continue-on-error: false\n'))
        expect('continue-on-error: false is not a swallow',
               problems(root, ('caller.yml',), callers=True), [])

        # A pipeline into tee keeps its status: shell: bash, a defaults block or pipefail.
        tee = ('name: x\non: push\njobs:\n  j:\n    runs-on: x\n    steps:\n'
               '      - name: build\n        run: |\n          script/x | tee out.txt\n')
        (root / 'tee.yml').write_text(tee)
        got = problems(root, ('tee.yml',), callers=True)
        expect('a tee pipeline without pipefail fails',
               (len(got), bool(got) and 'tee' in got[0]), (1, True))
        (root / 'tee.yml').write_text(tee.replace(
            '      - name: build\n', '      - name: build\n        shell: bash\n'))
        expect('a tee pipeline under shell: bash passes',
               problems(root, ('tee.yml',), callers=True), [])
        (root / 'tee.yml').write_text(tee.replace(
            'jobs:\n', 'defaults:\n  run:\n    shell: bash\njobs:\n'))
        expect('a tee pipeline under a workflow default passes',
               problems(root, ('tee.yml',), callers=True), [])
        (root / 'tee.yml').write_text(tee.replace(
            'run: |\n', 'run: |\n          set -o pipefail\n'))
        expect('a tee pipeline with set -o pipefail passes',
               problems(root, ('tee.yml',), callers=True), [])
        ordinary = ('name: x\non: push\njobs:\n  j:\n    runs-on: x\n'
                    '    continue-on-error: true\n    steps:\n      - run: true\n')
        (root / 'ordinary.yml').write_text(ordinary)
        expect('a job that calls no reusable workflow is not this rule',
               problems(root, ('ordinary.yml',), callers=True), [])
    print('workflow_shape selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if '--selftest' in args:
        return selftest()
    directory = '.github/workflows'
    callers = []
    index = 0
    while index < len(args):
        if args[index] == '--workflows-dir':
            directory = args[index + 1]
            index += 2
        elif args[index] == '--callers':
            callers.append(args[index + 1])
            index += 2
        else:
            print(f'workflow_shape: unknown argument {args[index]!r}', file=sys.stderr)
            return 2
    found = []
    for caller in callers:
        found.extend(problems(caller, callers=True))
    if not callers:
        found.extend(problems(directory))
    for problem in found:
        print(f'workflow_shape: {problem}', file=sys.stderr)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
