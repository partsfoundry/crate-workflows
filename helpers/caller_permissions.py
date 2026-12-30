#!/usr/bin/env python3
"""Every caller grants each permission its called workflow names by name.

    python3 caller_permissions.py [--workflows-dir .github/workflows]
                                  [--callers DIR ...] [--workflow NAME ...] [--selftest]

A called workflow's job asks for a permission by name: a job holds exactly what its `permissions:`
grants, narrowed by the calling job's grant. A calling job that grants less than the called job
asks for fails the caller's whole run at startup, before any step runs. The failure is deferred:
nothing notices until a release is cut, and then every caller of the same stub fails at once.

So the reusable workflow is the authority. This reads each job's `permissions:` and the
top-level block from the reusable workflow, then requires the calling job to grant at least that
level. A caller that grants `contents: read` where the workflow asks `contents: write` is a
finding, and so is one that names the permission nowhere.

A job that takes the caller's token as granted names no permission, so the workflow cannot say what
it needs: INHERITED does. A caller that grants less than that does not fail at startup; the job's
write is refused, and most of these writes end in a warning nobody reads. The cases are the issue
jobs of weekly.yml and mutation.yml, the job of hold.yml that reruns a hold check, the job of
label.yml that writes the pull request's labels and reruns a hold check, and the job of
stale-pull-requests.yml that labels and comments.

The scaffold callers are the source a crate repository copies, so they are checked here by
default. A crate repository can run the same command against its own `.github/workflows`.

`check / supply-chain` in `.github/workflows/check.yml` runs this helper for `release.yml` against
the caller's `.github/workflows`, with the called workflow at the caller's pinned commit in
`.crate-workflows/.github/workflows`, and a missing permission fails the caller's pull request,
naming the caller file, job and permission. This caller step judges `release.yml` only, and the
permissions a job inherits stay out of it. `script/lint` runs the helper over the template's
`scaffold/` callers.
"""

import re
import sys
from pathlib import Path

LEVEL = {'none': 0, 'read': 1, 'write': 2}

# The workflows a caller must grant enough for. A new permission a job in one of them names needs no
# change here or anywhere else: the requirement is read from the workflow itself.
CHECKED = ('release.yml', 'weekly.yml', 'mutation.yml', 'hold.yml', 'label.yml',
           'stale-pull-requests.yml', 'agent-review.yml')

# {workflow: {permission: level}}: what the jobs that name no permission need from the caller's
# grant (helpers/workflow_shape.py, INHERITS_CALLER, lists those jobs).
INHERITED = {
    'agent-review.yml': {'contents': 'read', 'pull-requests': 'read', 'statuses': 'write'},
    'hold.yml': {'actions': 'write'},
    'label.yml': {'actions': 'write', 'pull-requests': 'write'},
    'mutation.yml': {'issues': 'write'},
    'stale-pull-requests.yml': {'contents': 'read', 'issues': 'write', 'pull-requests': 'write'},
    'weekly.yml': {'issues': 'write'},
}

# The caller shapes the scaffold ships. Both are copied into a crate repository, one crate or
# several, so both must grant what the called workflow asks.
CALLERS = ('scaffold/caller-workflows', 'scaffold-workspace')


def indent_of(line):
    return len(line) - len(line.lstrip(' '))


def strip_comment(line):
    """The line before a `#` comment that starts the line or follows a space outside quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in ('\'', '"'):
            quote = ch
        elif ch == '#' and (i == 0 or line[i - 1] == ' '):
            return line[:i].rstrip()
    return line


def mapping(lines, start, indent):
    """The `key: value` pairs of the mapping that follows lines[start], at indent + 2."""
    out = {}
    i = start + 1
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            i += 1
            continue
        if indent_of(line) <= indent:
            break
        m = re.match(r'^\s*([A-Za-z0-9_-]+):\s*(\S+)\s*$', line)
        if m and indent_of(line) == indent + 2:
            out[m.group(1)] = m.group(2).strip('"\'')
        i += 1
    return out


def normalize(value):
    """A permissions mapping as {name: level}; `write-all` grants every name at write."""
    if isinstance(value, str):
        if value == 'write-all':
            return {'*': 'write'}
        if value == 'read-all':
            return {'*': 'read'}
        if value in ('{}', ''):
            return {}
        stripped = value.strip()
        if stripped.startswith('{') and stripped.endswith('}'):
            out = {}
            for entry in stripped[1:-1].split(','):
                name, sep, level = entry.partition(':')
                if not sep:
                    continue
                name = name.strip().strip('"\'')
                level = level.strip().strip('"\'')
                if level in LEVEL:
                    out[name] = level
            return out
        return {}
    return {k: v for k, v in value.items() if v in LEVEL}


def block_after(lines, key, indent):
    """(found, value): the `permissions:` at indent, as written or as a bare word."""
    for i, line in enumerate(lines):
        if indent_of(line) != indent:
            continue
        m = re.match(r'^\s*' + key + r':\s*(.*)$', line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest:
            return True, rest
        return True, mapping(lines, i, indent)
    return False, None


def jobs(text):
    """[{'name', 'uses', 'permissions'}] in file order, from the top-level `jobs:` block."""
    lines = [strip_comment(line) for line in text.splitlines()]
    out, inside, current = [], False, None
    for i, line in enumerate(lines):
        if re.match(r'^jobs:\s*$', line):
            inside = True
            continue
        if not inside:
            continue
        if re.match(r'^\S', line) and not line.startswith('#'):
            break
        m = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
        if m:
            current = {'name': m.group(1), 'uses': None, 'permissions': None}
            out.append(current)
            continue
        if current is None:
            continue
        if indent_of(line) != 4:
            continue
        mu = re.match(r'^    uses:\s*(.+?)\s*$', line)
        if mu:
            current['uses'] = mu.group(1).strip().strip('"\'')
            continue
        mp = re.match(r'^    permissions:\s*(.*)$', line)
        if mp:
            rest = mp.group(1).strip()
            current['permissions'] = normalize(rest) if rest else normalize(mapping(lines, i, 4))
    return out


def parse(text):
    lines = [strip_comment(line) for line in text.splitlines()]
    found, value = block_after(lines, 'permissions', 0)
    return {'top': normalize(value) if found else None, 'jobs': jobs(text)}


def required(text):
    """{permission: level} every job of this reusable workflow asks for."""
    parsed = parse(text)
    out = {}
    for grant in [parsed['top']] + [j['permissions'] for j in parsed['jobs']]:
        for name, level in (grant or {}).items():
            if LEVEL.get(level, 0) >= LEVEL.get(out.get(name, 'none'), 0):
                out[name] = level
    return out


def workflow_of(uses, checked):
    """The checked workflow name a `uses:` line calls, or None."""
    for name in checked:
        if re.search(r'/\.github/workflows/' + re.escape(name) + r'@', uses or ''):
            return name
    return None


def granted(caller, job):
    found = job['permissions'] if job['permissions'] is not None else caller['top']
    return normalize(found) if found is not None else {}


def check(callers, workflows_dir, checked=CHECKED):
    """Findings for every caller job that grants less than its called workflow asks for."""
    root = Path(workflows_dir)
    needs = {}
    for name in checked:
        path = root / name
        if not path.is_file():
            needs[name] = None
            continue
        needs[name] = {**required(path.read_text()), **INHERITED.get(name, {})}

    findings = []
    for directory in callers:
        for path in sorted(list(Path(directory).glob('*.yml'))
                           + list(Path(directory).glob('*.yaml'))):
            text = path.read_text()
            caller = parse(text)
            for job in caller['jobs']:
                name = workflow_of(job['uses'], checked)
                if name is None:
                    continue
                need = needs[name]
                if need is None:
                    findings.append(f'{path}: {job["name"]!r} calls {name}, which is missing')
                    continue
                grant = granted(caller, job)
                for permission, level in sorted(need.items()):
                    got = grant.get(permission, grant.get('*'))
                    if got is None or LEVEL[got] < LEVEL[level]:
                        findings.append(
                            f'{path}: the {job["name"]!r} job grants '
                            f'{permission}: {got or "nothing"}, but {name} asks for '
                            f'{permission}: {level}')
    return findings


def selftest():
    import contextlib
    import io
    import tempfile

    ok = True

    def expect(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: got {got!r} want {want!r}', file=sys.stderr)

    def write(root, name, text):
        (root / name).write_text(text)

    workflow = ('on:\n  workflow_call:\npermissions:\n  contents: read\njobs:\n'
                '  gate:\n    permissions:\n      contents: read\n      actions: write\n'
                '  publish:\n    permissions:\n      contents: read\n      id-token: write\n')
    uses = 'partsfoundry/crate-workflows/.github/workflows/release.yml@' + '0' * 40
    good = ('name: release\non:\n  workflow_dispatch:\npermissions:\n  contents: read\n'
            'jobs:\n  release:\n    permissions:\n      contents: read\n      actions: write\n'
            '      id-token: write\n    uses: ' + uses + '\n')
    bad = good.replace('      actions: write\n', '')
    readonly = good.replace('actions: write', 'actions: read')
    file_level = ('name: release\non:\n  workflow_dispatch:\npermissions:\n  contents: read\n'
                  '  actions: write\n  id-token: write\njobs:\n  release:\n    uses: '
                  + uses + '\n')
    other = ('name: check\non:\n  workflow_call:\npermissions: {}\njobs:\n'
             '  release:\n    uses: partsfoundry/crate-workflows/.github/workflows/check.yml@'
             + '0' * 40 + '\n')

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        wf = root / 'workflows'
        callers = root / 'callers'
        wf.mkdir()
        callers.mkdir()
        write(wf, 'release.yml', workflow)
        write(callers, 'good.yml', good)
        write(callers, 'bad.yml', bad)
        write(callers, 'readonly.yml', readonly)
        write(callers, 'file-level.yml', file_level)
        write(callers, 'other.yml', other)

        found = check((str(callers),), wf)
        expect('the bare caller and the read grant are the only findings', len(found), 2)
        got = [f for f in found if 'bad.yml' in f]
        expect('a caller that omits the permission fails', len(got), 1)
        expect('the finding names the file', bool(got) and 'bad.yml' in got[0], True)
        expect('the finding names the permission', bool(got) and 'actions: write' in got[0], True)
        got = [f for f in found if 'readonly.yml' in f]
        expect('a read grant does not satisfy write', len(got), 1)
        expect('a caller that grants every permission passes',
               [f for f in found if 'good.yml' in f], [])
        expect('a file-level grant counts',
               [f for f in found if 'file-level.yml' in f], [])
        expect('a workflow not being checked is ignored',
               [f for f in found if 'other.yml' in f], [])

        # The requirement is read from the workflow, not written into this file: remove
        # actions: write there and the same caller passes.
        write(wf, 'release.yml', workflow.replace('      actions: write\n', ''))
        expect('the requirement comes from the workflow',
               [f for f in check((str(callers),), wf) if 'bad.yml' in f], [])

        # A job that inherits the caller's token names no permission; INHERITED states its need.
        weekly = good.replace('release.yml@', 'weekly.yml@').replace(
            '      actions: write\n      id-token: write\n', '      issues: write\n')
        write(wf, 'weekly.yml', 'on:\n  workflow_call:\njobs:\n  lag:\n    permissions:\n'
              '      contents: read\n  weekly-issue:\n    runs-on: x\n')
        write(callers, 'weekly.yml', weekly + weekly.split('jobs:\n')[1].replace(
            '  release:\n', '  second:\n').replace('      issues: write\n', ''))
        got = [f for f in check((str(callers),), wf) if '/weekly.yml' in f]
        expect('one of two weekly callers grants no issues: write', len(got), 1)
        expect('the finding names the job and the permission',
               bool(got) and "'second'" in got[0] and 'issues: nothing' in got[0], True)

        # The label job writes labels and reruns hold checks with the caller's inherited token.
        label_uses = 'partsfoundry/crate-workflows/.github/workflows/label.yml@' + '0' * 40
        label_good = ('name: label\non:\n  pull_request:\npermissions:\n  contents: read\n'
                      '  pull-requests: write\n  actions: write\njobs:\n  label:\n    uses: '
                      + label_uses + '\n')
        label_bad = label_good.replace('  pull-requests: write\n', '')
        label_callers = root / 'label-callers'
        label_callers.mkdir()
        write(label_callers, 'good.yml', label_good)
        write(label_callers, 'bad.yml', label_bad)
        write(wf, 'label.yml', 'on:\n  workflow_call:\njobs:\n  label:\n    runs-on: x\n')
        label_found = check((str(label_callers),), wf)
        expect('a label caller that grants pull-requests: write passes',
               [f for f in label_found if 'good.yml' in f], [])
        got = [f for f in label_found if 'bad.yml' in f]
        expect('a label caller that omits pull-requests: write fails', len(got), 1)
        expect('the label finding names the job and the permission',
               bool(got) and "the 'label' job grants pull-requests: nothing" in got[0], True)

        # The agent review job posts the `agent review` commit status with the caller's inherited
        # token.
        review_uses = ('partsfoundry/crate-workflows/.github/workflows/agent-review.yml@'
                       + '0' * 40)
        review_good = ('name: agent review\non:\n  pull_request:\npermissions:\n  contents: read\n'
                       '  pull-requests: read\n  statuses: write\njobs:\n  agent-review:\n'
                       '    uses: ' + review_uses + '\n')
        review_bad = review_good.replace('  statuses: write\n', '')
        review_callers = root / 'review-callers'
        review_callers.mkdir()
        write(review_callers, 'good.yml', review_good)
        write(review_callers, 'bad.yml', review_bad)
        write(wf, 'agent-review.yml', 'on:\n  workflow_call:\njobs:\n  report:\n    runs-on: x\n')
        review_found = check((str(review_callers),), wf)
        expect('an agent-review caller that grants statuses: write passes',
               [f for f in review_found if 'good.yml' in f], [])
        got = [f for f in review_found if 'bad.yml' in f]
        expect('an agent-review caller that omits statuses: write fails', len(got), 1)
        expect('the agent-review finding names the job and the permission',
               bool(got) and "the 'agent-review' job grants statuses: nothing" in got[0], True)

        # The stale sweep labels and comments with the caller's inherited token.
        stale_uses = 'partsfoundry/crate-workflows/.github/workflows/stale-pull-requests.yml@' + '0' * 40
        stale_good = ('name: stale\non:\n  workflow_dispatch:\npermissions: {}\njobs:\n  stale:\n'
                      '    permissions:\n      contents: read\n      issues: write\n'
                      '      pull-requests: write\n    uses: ' + stale_uses + '\n')
        stale_callers = root / 'stale-callers'
        stale_callers.mkdir()
        write(stale_callers, 'good.yml', stale_good)
        write(stale_callers, 'bad.yml', stale_good.replace('      issues: write\n', ''))
        write(wf, 'stale-pull-requests.yml', 'on:\n  workflow_call:\njobs:\n  stale:\n    runs-on: x\n')
        stale_found = check((str(stale_callers),), wf)
        expect('a stale caller that grants the three permissions passes',
               [f for f in stale_found if 'good.yml' in f], [])
        got = [f for f in stale_found if 'bad.yml' in f]
        expect('a stale caller that omits issues: write fails', len(got), 1)
        expect('the stale finding names the job and the permission',
               bool(got) and "the 'stale' job grants issues: nothing" in got[0], True)

        # The real template files: the template's release caller passes, and a copy without
        # actions: write fails naming the permission, the caller file and the release job.
        template = Path(__file__).resolve().parent.parent
        good_callers = template / 'scaffold' / 'caller-workflows'
        template_workflows = template / '.github' / 'workflows'
        expect('the template release caller passes',
               check((str(good_callers),), template_workflows, ('release.yml',)), [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['caller_permissions.py', '--workflow', 'release.yml',
                         '--workflows-dir', str(template_workflows),
                         '--callers', str(good_callers)])
        expect('the template release caller passes on the command line', code, 0)
        expect('the template release caller prints nothing on standard output', out.getvalue(), '')
        expect('the template release caller prints nothing on standard error', err.getvalue(), '')

        good_text = (good_callers / 'release.yml').read_text()
        bad_text = good_text.replace('      actions: write\n', '')
        expect('the template release caller names actions: write', bad_text != good_text, True)
        bad_callers = root / 'bad-release-callers'
        bad_callers.mkdir()
        write(bad_callers, 'release.yml', bad_text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['caller_permissions.py', '--workflow', 'release.yml',
                         '--workflows-dir', str(template_workflows),
                         '--callers', str(bad_callers)])
        expect('a release caller without actions: write fails', code, 1)
        expect('the refusal names actions: write', 'actions: write' in err.getvalue(), True)
        expect('the refusal names the caller file',
               str(bad_callers / 'release.yml') in err.getvalue(), True)
        expect('the refusal names the release job', "'release'" in err.getvalue(), True)

        # YAML spellings a hand-written caller may use: a trailing comment on a grant or the job
        # key, an inline permissions mapping, and a .yaml caller file.
        grant_comment = good_text.replace(
            '      actions: write\n',
            '      actions: write # the gate job starts mutation.yml\n')
        expect('the grant comment changed the text', grant_comment != good_text, True)
        grant_comment_callers = root / 'grant-comment-callers'
        grant_comment_callers.mkdir()
        write(grant_comment_callers, 'release.yml', grant_comment)
        expect('a trailing comment on a grant passes',
               check((str(grant_comment_callers),), template_workflows, ('release.yml',)), [])

        mapping_block = (
            '    permissions:\n'
            '      contents: read\n'
            '      # The release gate dispatches mutation.yml when the tagged commit has no run of '
            'it, and waits\n'
            '      # for that run; the dispatch is an Actions write on this repository.\n'
            '      actions: write\n'
            '      id-token: write\n')
        inline = good_text.replace(
            mapping_block,
            '    permissions: { contents: read, actions: write, id-token: write }\n')
        expect('the inline mapping changed the text', inline != good_text, True)
        inline_callers = root / 'inline-callers'
        inline_callers.mkdir()
        write(inline_callers, 'release.yml', inline)
        expect('an inline permissions mapping passes',
               check((str(inline_callers),), template_workflows, ('release.yml',)), [])

        job_comment = bad_text.replace('  release:\n', '  release: # cuts the tag\n')
        expect('the job comment changed the text', job_comment != bad_text, True)
        job_comment_callers = root / 'job-comment-callers'
        job_comment_callers.mkdir()
        write(job_comment_callers, 'release.yml', job_comment)
        found = check((str(job_comment_callers),), template_workflows, ('release.yml',))
        expect('a caller whose job key has a trailing comment is refused', len(found), 1)
        expect('the job-comment refusal names the file, job and permission',
               bool(found) and str(job_comment_callers / 'release.yml') in found[0]
               and "'release'" in found[0] and 'actions: write' in found[0], True)

        yaml_callers = root / 'yaml-callers'
        yaml_callers.mkdir()
        write(yaml_callers, 'release.yaml', bad_text)
        found = check((str(yaml_callers),), template_workflows, ('release.yml',))
        expect('a .yaml caller file is refused', len(found), 1)
        expect('the .yaml refusal names the file, job and permission',
               bool(found) and str(yaml_callers / 'release.yaml') in found[0]
               and "'release'" in found[0] and 'actions: write' in found[0], True)

    print('caller_permissions selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if '--selftest' in args:
        return selftest()
    callers = []
    checked = []
    workflows_dir = '.github/workflows'
    i = 0
    while i < len(args):
        if args[i] == '--workflows-dir':
            workflows_dir = args[i + 1]
            i += 2
        elif args[i] == '--callers':
            callers.append(args[i + 1])
            i += 2
        elif args[i] == '--workflow':
            checked.append(args[i + 1])
            i += 2
        else:
            print(f'caller_permissions: unknown argument {args[i]!r}', file=sys.stderr)
            return 2
    findings = check(tuple(callers) or CALLERS, workflows_dir, tuple(checked) or CHECKED)
    for finding in findings:
        print(f'caller_permissions: {finding}', file=sys.stderr)
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
