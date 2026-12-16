#!/usr/bin/env python3
"""The template's workflows keep their shape: reusable ones declare permissions, the
per-pull-request, weekly and mutation workflows start with the lag check, and no job loses its budget.

    python3 workflow_shape.py [--workflows-dir .github/workflows] [--selftest]

This is the rung-two gate for the two invariants the lag check and the budget check each depend
on. The lag check is "the first job of every reusable workflow": a workflow reordered so some
other job runs first lets a stale pin burn twenty minutes of runner before it finds out. The
budget lint (helpers/job_budget.py) is the other half and runs beside this one.

A reusable workflow declares its permissions at the top, or else on every job but the ones
INHERITS_CALLER names, each with its reason. Such a job holds exactly what the caller grants: a
job that asked by name for a permission the caller had not granted would fail the caller's whole
run at startup, so a job whose permission is the caller's choice can only inherit it.
"""

import re
import sys
from pathlib import Path

# Which files are reusable at all, and which must open with the lag job.
LAG_FIRST = ('check.yml', 'proofs.yml', 'weekly.yml', 'fuzz.yml', 'mutation.yml')
REUSABLE = LAG_FIRST + ('release.yml', 'label.yml', 'hold.yml', 'ruled.yml', 'arm.yml', 'stale-pull-requests.yml')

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
        'label': 'reruns the hold runs it failed with actions: write after it removes a needs-architect '
                 'no rule supports; a caller on an older scaffold grants no such scope, so asking by '
                 'name would fail its label run at startup',
    },
    'mutation.yml': {
        'mutation-issue': 'files the crate\'s issue with issues: write when the caller grants it, '
                          'and warns when it does not, without failing the run',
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


def problems(dirpath, subset=None):
    out = []
    root = Path(dirpath)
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
    print('workflow_shape selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if '--selftest' in args:
        return selftest()
    directory = args[args.index('--workflows-dir') + 1] if '--workflows-dir' in args else '.github/workflows'
    found = problems(directory)
    for p in found:
        print(f'workflow_shape: {p}', file=sys.stderr)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
