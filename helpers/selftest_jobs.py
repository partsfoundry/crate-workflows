#!/usr/bin/env python3
"""Which jobs of selftest.yml a run needs, and whether they all passed (name provisional).

    python3 helpers/selftest_jobs.py select       # in the lint job: prints jobs=,<id>,<id>,
    python3 helpers/selftest_jobs.py verdict      # in the release job: reads NEEDS
    python3 helpers/selftest_jobs.py --selftest

Name: provisional, like every name here.

# SELECT

`select` reads GITHUB_EVENT_NAME, GITHUB_REF, GITHUB_SHA and GITHUB_REPOSITORY. It prints one line
for each reason, then `jobs=,<id>,<id>,`, and appends that last line to GITHUB_OUTPUT when set. The
ids are in file order and never include `lint` or a `-not-selected` twin. The value is `,` when
nothing is selected.

- `pull_request`: the jobs that the diff of the merge ref touches, and `release`. A HEAD that is
  not a merge of two parents, a git failure, an empty diff or a path with no placement selects
  everything.
- `push` to main: nothing when a `merge_group` run of selftest.yml at this commit passed, else
  everything. The merge queue moves main to the commit it tested, so the same commit is the same
  tree. A failed read is not proof.
- any other event, and a push to another ref: everything.

# PLACEMENT

`Tree.place` holds the table. A helper is named by its file name, or by its stem for a `.py` file,
as a whole word: no word character or `-` on either side. Comment lines and a job's own `name:`
line are dropped before a job is read, because prose links nothing. job_budget.py links nothing:
every job names it, and script/lint runs its selftest.

# VERDICT

`verdict` reads NEEDS (`toJSON(needs)`) and GITHUB_EVENT_NAME, and exits 1 naming each job that
is selected and did not succeed, or is not selected and was not skipped. Outside a pull request it
also refuses a selection that is not everything.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from job_budget import jobs_of, steps_of  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = '.github/workflows/selftest.yml'
NOT_SELECTED = '.github/workflows/selftest-not-selected.yml'
EVERYTHING = (WORKFLOW, NOT_SELECTED, 'helpers/selftest_jobs.py')
LINKS_NOTHING = 'job_budget.py'
TWIN = '-not-selected'
TWIN_WORKFLOWS = ('check.yml', 'proofs.yml', 'mutation.yml')

# Runs of the characters a name can hold.
CHUNK = re.compile(r'[\w./-]+')

# The contexts main requires. The ruleset of this repository is the source; the selftest checks
# that each one reports whether or not its job is selected.
REQUIRED_CONTEXTS = (
    'lint (this repository)',
    'selftest (check) / fmt',
    'selftest (check) / clippy',
    'selftest (check) / tests',
    'selftest (check) / coverage',
    'selftest (check) / standalone',
    'selftest (check) / supply-chain',
    'selftest (proofs) / kani',
    'selftest (proofs) / falsify',
    'selftest (release gate refuses a red commit)',
    'selftest (check) / mutation-diff',
    'selftest (check, workspace, publishable crate) / mutation-diff',
    'selftest (check, workspace, unpublished crate) / mutation-diff',
    'selftest (mutation) / mutation',
    'selftest (mutation, workspace, publishable crate) / mutation',
    'selftest (mutation, workspace, unpublished crate) / mutation',
    'selftest (mutation of changed lines)',
    'selftest (mutation plan reads earlier runs)',
    'selftest (loom fails on a broken ordering and on a model that checks nothing)',
    'selftest (proofs, a crate that uses loom) / loom',
)


# `release` judges a cancelled merge group too, and runs on a push only when everything is selected.
RELEASE_IF = ("    if: ${{ (github.event_name == 'merge_group' || !cancelled()) && "
              "(github.event_name != 'push' || "
              "contains(needs.lint.outputs.jobs, ',release,')) }}")
# The lines of a step that must be in a job, and run whenever the job does.
VERDICT_STEP = (
    '          NEEDS: ${{ toJSON(needs) }}',
    '        run: python3 helpers/selftest_jobs.py verdict',
)
# The one condition of the draft step is part of what it must hold.
DRAFT_STEP = (
    "        if: github.event_name == 'pull_request'",
    '          PR_DRAFT: ${{ github.event.pull_request.draft }}',
    '          PR_BODY: ${{ github.event.pull_request.body }}',
    '        run: printf \'%s\' "$PR_BODY" | python3 helpers/draft_blocked_on.py --draft "$PR_DRAFT"',
)


def words_of(text):
    """Every whole word of `text` that a name can equal. A name may hold `.` and `/`, so each
    piece of a run that starts and ends at one of those is a word too."""
    words = set()
    for chunk in set(CHUNK.findall(text)):
        edges = [m.start() for m in re.finditer(r'[./]', chunk)]
        starts = [0] + [edge + 1 for edge in edges]
        ends = edges + [len(chunk)]
        words.update(chunk[start:end] for start in starts for end in ends if start < end)
    return words


def names_of_helper(file):
    return {file, file[:-len('.py')]} if file.endswith('.py') else {file}


def read(root, path):
    with open(os.path.join(root, path), encoding='utf-8') as handle:
        return handle.read()


def field(body, key):
    """The value of a job's own `key:` line, or None."""
    for line in body:
        match = re.match(rf'^    {key}:\s*(.*?)\s*$', line)
        if match:
            return match.group(1)
    return None


def needs_of(body):
    value = field(body, 'needs') or ''
    if value.startswith('['):
        # A long list runs over several lines.
        value = re.search(r'^    needs:\s*\[([^]]*)\]', '\n'.join(body), re.M).group(1)
    return [name.strip() for name in value.split(',') if name.strip()]


def called_by(body):
    """The file name of the reusable workflow of this repository that a job calls, or None."""
    value = field(body, 'uses') or ''
    prefix = './.github/workflows/'
    return value[len(prefix):] if value.startswith(prefix) else None


def lint_holds(path):
    """A path whose every check is in script/lint, so no other job reads it."""
    if path.startswith(('docs/', 'changelog.d/', 'script/', 'settings/',
                        '.github/ISSUE_TEMPLATE/')):
        return True
    directory, name = os.path.split(path)
    if name.endswith('.md') and directory in ('', '.github'):
        return True
    if not directory and name.startswith('LICENSE-'):
        return True
    return path in ('CODEOWNERS', 'Dockerfile', '_typos.toml', '.gitignore',
                    '.github/prose-caps-baseline')


class Tree:
    """selftest.yml and the helpers of one checkout, each read once."""

    def __init__(self, root=ROOT):
        self.jobs = jobs_of(read(root, WORKFLOW))
        self.selectable = [job for job in self.jobs if job != 'lint' and not job.endswith(TWIN)]
        self.words = {}
        for job, body in self.jobs.items():
            kept = [line for line in body
                    if not line.lstrip().startswith('#') and not line.startswith('    name:')]
            self.words[job] = words_of('\n'.join(kept))
        self.helpers = {}
        directory = os.path.join(root, 'helpers')
        for file in sorted(os.listdir(directory)):
            if file.endswith(('.py', '.sh', '.jq')) and file != LINKS_NOTHING:
                self.helpers[file] = words_of(read(root, f'helpers/{file}'))

    def naming(self, names):
        """The jobs that name one of `names`."""
        return {job for job in self.selectable if self.words[job] & names}

    def reaching(self, names):
        """The jobs that name one of `names`, or a helper that names one, transitively."""
        all_names, found, frontier = set(names), set(), set(names)
        while frontier:
            new = [file for file, words in self.helpers.items()
                   if file not in found and words & frontier]
            found.update(new)
            frontier = set().union(*(names_of_helper(file) for file in new))
            all_names |= frontier
        return self.naming(all_names)

    def place(self, path):
        """The jobs one changed path touches, or None for everything. The first match wins."""
        parts = path.split('/')
        if path in EVERYTHING:
            return None
        if path.startswith('.github/workflows/') and path.endswith('.yml') and len(parts) == 3:
            return {job for job in self.selectable if called_by(self.jobs[job]) == parts[2]}
        if len(parts) > 1 and parts[0] in ('sample', 'sample-workspace'):
            return self.naming({parts[0]})
        if len(parts) > 1 and parts[0] == 'helpers':
            if parts[-1] == LINKS_NOTHING:
                return set()
            return self.reaching(names_of_helper(parts[-1]))
        if len(parts) > 2 and parts[0] == 'fixtures':
            return self.reaching({f'fixtures/{parts[1]}'})
        if len(parts) > 1 and parts[0] in ('scaffold', 'scaffold-workspace'):
            return self.reaching({path})
        if lint_holds(path):
            return set()
        return None

    def for_paths(self, paths):
        """(ids in file order, one reason a line) for the paths of a pull request's diff."""
        matched, reasons = set(), []
        for path in paths:
            jobs = self.place(path)
            if jobs is None:
                reasons.append(f'{path}: every job')
                return list(self.selectable), reasons
            listed = ', '.join(job for job in self.selectable if job in jobs)
            reasons.append(f'{path}: {listed or "no job of its own"}')
            matched |= jobs
        # `release` is in every run of a pull request and needs every job, so its own needs are
        # not followed.
        pending = list(matched - {'release'})
        while pending:
            for need in needs_of(self.jobs[pending.pop()]):
                if need != 'lint' and need not in matched:
                    matched.add(need)
                    pending.append(need)
        matched.add('release')
        return [job for job in self.selectable if job in matched], reasons


def git(root, *arguments):
    """git's standard output in `root`; a failure raises."""
    # A hook's GIT_DIR would point every call at the repository that runs the hook.
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    return subprocess.run(['git', '-C', root, *arguments], check=True, capture_output=True,
                          env=env).stdout.decode('utf-8', 'surrogateescape')


def changed_paths(root):
    """The paths a merge ref changes on its first parent, or None when that cannot be read."""
    try:
        if len(git(root, 'rev-list', '--parents', '-n', '1', 'HEAD').split()) != 3:
            return None
        out = git(root, 'diff', '--name-only', '--no-renames', '-z', 'HEAD^1', 'HEAD')
    except (OSError, subprocess.CalledProcessError):
        return None
    return [path for path in out.split('\0') if path] or None


def gh(arguments):
    """gh's standard output; a failure raises."""
    return subprocess.run(['gh', *arguments], check=True, capture_output=True, text=True).stdout


def proven(repository, sha, run=gh):
    """Whether a merge_group run of selftest.yml passed at this commit."""
    try:
        answer = json.loads(run([
            'api', f'repos/{repository}/actions/workflows/selftest.yml/runs'
                   f'?event=merge_group&head_sha={sha}&per_page=20']))
        return any(
            found['event'] == 'merge_group'
            and found['head_sha'] == sha
            and found['head_branch'].startswith('gh-readonly-queue/main/')
            and found['path'] == WORKFLOW
            and found['status'] == 'completed'
            and found['conclusion'] == 'success'
            for found in answer['workflow_runs'])
    except Exception as error:  # every unreadable answer means "not shown"
        print(f'the runs of this commit cannot be read: {error!r}')
        return False


def select(env, tree, root=ROOT, run=gh):
    """(ids, reasons) for the event that `env` describes."""
    event = env.get('GITHUB_EVENT_NAME', '')
    everything = list(tree.selectable)
    if event == 'pull_request':
        paths = changed_paths(root)
        if paths is None:
            return everything, ['the diff of the merge ref cannot be read: every job']
        return tree.for_paths(paths)
    if event == 'push' and env.get('GITHUB_REF') == 'refs/heads/main':
        sha = env.get('GITHUB_SHA', '')
        if proven(env.get('GITHUB_REPOSITORY', ''), sha, run):
            return [], [f'the merge queue ran every job at {sha} and passed: lint alone']
        return everything, [f'no passed merge_group run is shown for {sha}: every job']
    return everything, [f'{event or "an unnamed event"}: every job']


def output_line(ids):
    return 'jobs=,' + ''.join(f'{job},' for job in ids)


def verdict(needs, event):
    """One line for each reason to refuse the run; none when it passed."""
    lint = needs.get('lint') or {}
    output = (lint.get('outputs') or {}).get('jobs') or ''
    problems = []
    if lint.get('result') != 'success':
        problems.append(f'lint: {lint.get("result")}, and every job waits for it')
    if not output:
        return problems + ['lint gave no selection']
    selected = {job for job in output.split(',') if job}
    for job, answer in needs.items():
        if job == 'lint':
            continue
        result = answer.get('result')
        if job in selected:
            if result != 'success':
                problems.append(f'{job}: selected, and its result is {result}')
            continue
        if result != 'skipped':
            problems.append(f'{job}: not selected, and its result is {result}')
        if event != 'pull_request':
            problems.append(f'{job}: not selected, and a {event} run selects every job')
    return problems


def selection_problems(tree):
    """The placement table, over the real selftest.yml."""
    problems = []

    def jobs(*paths):
        return set(tree.for_paths(list(paths))[0])

    def check(label, passed):
        if not passed:
            problems.append(label)

    everything = set(tree.selectable)
    arm = {'arm-ours', 'arm-person', 'arm-dependabot', 'arm-fold', 'arm-fold-archive'}
    exact = (
        ('README.md', {'release'}),
        ('docs/x.md', {'release'}),
        ('.github/workflows/check.yml',
         {'check', 'check-contract', 'check-fixture', 'release'}),
        ('.github/workflows/arm.yml', arm | {'release'}),
        ('.github/workflows/hold.yml', {'release'}),
        ('.github/workflows/agent-review.yml', {'agent-review-dry-run', 'release'}),
    )
    for path, want in exact:
        check(f'{path} selects {sorted(want)}', jobs(path) == want)
    includes = (
        ('sample/src/lib.rs', {'check', 'proofs', 'proofs-shards', 'weekly', 'mutation'}),
        ('fixtures/loom-mailbox/x', {'proofs-loom', 'loom-broken'}),
        ('helpers/tests-32-bit.sh', {'tests-32-bit-broken'}),
        ('helpers/mutation-diff.sh', {'mutation-diff'}),
        ('helpers/unsafe_scan.py', {'fuzz-crash'}),
        ('scaffold/deny.toml', {'semver-rule'}),
    )
    for path, want in includes:
        check(f'{path} selects at least {sorted(want)}', want <= jobs(path))
    for path in ('.github/workflows/selftest.yml', 'helpers/selftest_jobs.py', 'rustfmt.toml',
                 'new-directory/x'):
        check(f'{path} selects everything', jobs(path) == everything)
    check('a document beside an unplaced path selects everything',
          jobs('README.md', 'new-directory/x') == everything)
    return problems


def bound_problems(tree, root=ROOT):
    """A helper or a document starts at most 9 plain jobs and no call."""
    problems = []
    helpers = []
    for directory, subdirectories, files in os.walk(os.path.join(root, 'helpers')):
        subdirectories[:] = [name for name in subdirectories if name != '__pycache__']
        for file in files:
            path = os.path.relpath(os.path.join(directory, file), root)
            if path != 'helpers/selftest_jobs.py':
                helpers.append(path)
    for path in sorted(helpers) + ['README.md']:
        ids = tree.for_paths([path])[0]
        calls = [job for job in ids if called_by(tree.jobs[job])]
        if calls or len(ids) > 9:
            problems.append(f'{path} is over the bound: {len(ids)} jobs, calls {calls}')
    return problems


def event_problems(tree):
    """What each event selects, with a stand-in for the API and a throwaway repository."""
    problems = []

    def check(label, passed):
        if not passed:
            problems.append(label)

    everything = list(tree.selectable)
    sha = 'a' * 40
    env = {'GITHUB_REF': 'refs/heads/main', 'GITHUB_SHA': sha, 'GITHUB_REPOSITORY': 'o/r'}
    good = {'event': 'merge_group', 'head_sha': sha, 'path': WORKFLOW, 'status': 'completed',
            'head_branch': f'gh-readonly-queue/main/pr-1-{sha}', 'conclusion': 'success'}

    def push(answer, **more):
        def run(arguments):
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, str) else json.dumps(answer)
        with contextlib.redirect_stdout(io.StringIO()):
            return select({**env, 'GITHUB_EVENT_NAME': 'push', **more}, tree, run=run)[0]

    for event in ('merge_group', 'schedule', 'workflow_dispatch', 'unknown_event'):
        check(f'{event} selects everything',
              select({**env, 'GITHUB_EVENT_NAME': event}, tree)[0] == everything)
    matching = {'workflow_runs': [good]}
    check('a push that the queue proved selects nothing', push(matching) == [])
    check('a push to another ref selects everything',
          push(matching, GITHUB_REF='refs/heads/x') == everything)
    unproven = [(f'{key} {value}', {'workflow_runs': [{**good, key: value}]}) for key, value in (
        ('conclusion', 'failure'), ('status', 'in_progress'), ('head_sha', 'b' * 40),
        ('event', 'pull_request'), ('head_branch', 'gh-readonly-queue/other/pr-1'),
        ('path', '.github/workflows/other.yml'))]
    unproven += [('no runs', {'workflow_runs': []}), ('a malformed answer', {'workflow_runs': 1}),
                 ('not JSON', 'no'),
                 ('a failed read', subprocess.CalledProcessError(1, 'gh'))]
    for label, answer in unproven:
        check(f'a push with {label} selects everything', push(answer) == everything)

    with tempfile.TemporaryDirectory() as repository:
        def commit(message):
            git(repository, 'add', '-A')
            git(repository, '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
                'commit', '-q', '-m', message)

        def write(name, text):
            with open(os.path.join(repository, name), 'w', encoding='utf-8') as handle:
                handle.write(text)

        git(repository, 'init', '-q', '-b', 'main')
        write('old.md', 'one\n')
        commit('base')
        check('a HEAD with no parent selects everything', changed_paths(repository) is None)
        git(repository, 'checkout', '-q', '-b', 'branch')
        os.rename(os.path.join(repository, 'old.md'), os.path.join(repository, 'new.md'))
        commit('rename')
        check('a HEAD with one parent has no diff to read', changed_paths(repository) is None)
        pull = {**env, 'GITHUB_EVENT_NAME': 'pull_request'}
        check('a HEAD with one parent selects everything',
              select(pull, tree, root=repository)[0] == everything)
        git(repository, 'checkout', '-q', 'main')
        git(repository, '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
            'merge', '-q', '--no-ff', '-m', 'merge', 'branch')
        check('a merge commit gives both paths of a rename',
              sorted(changed_paths(repository) or []) == ['new.md', 'old.md'])
        check('a pull request of documents selects release alone',
              select(pull, tree, root=repository)[0] == ['release'])
    return problems


def verdict_problems():
    problems = []

    def needs(output=',a,', lint='success', a='success', b='skipped'):
        return {'lint': {'result': lint, 'outputs': {'jobs': output}},
                'a': {'result': a}, 'b': {'result': b}}

    def check(label, found, named):
        """`named` is what each problem line starts with, and no line is one too many."""
        if [line.split(':')[0] for line in found] != named:
            problems.append(f'{label}: {found}')

    check('all success passes', verdict(needs(output=',a,b,', b='success'), 'merge_group'), [])
    for result in ('failure', 'cancelled', 'skipped'):
        check(f'a selected job that is {result} is refused',
              verdict(needs(a=result), 'pull_request'), ['a'])
    check('a job not selected passes on a pull request', verdict(needs(), 'pull_request'), [])
    check('a job not selected is refused in a merge group', verdict(needs(), 'merge_group'), ['b'])
    check('a job not selected that ran is refused',
          verdict(needs(b='failure'), 'pull_request'), ['b'])
    check('a red lint is refused', verdict(needs(lint='failure'), 'pull_request'), ['lint'])
    check('an empty output is refused', verdict(needs(output=''), 'pull_request'),
          ['lint gave no selection'])
    return problems


def holds_step(body, wanted):
    """Whether one step of a job has every `wanted` line, and no `if:` or `continue-on-error` that
    is not among them."""
    for step in steps_of(body) or []:
        guards = [line for line in step
                  if re.match(r'^      [- ] (if|continue-on-error):', line)]
        if all(line in step for line in wanted) and all(line in wanted for line in guards):
            return True
    return False


def structure_problems(tree, root=ROOT):
    """selftest.yml and selftest-not-selected.yml hold the shape that `select` relies on."""
    problems = []
    twins = [job for job in tree.jobs if job.endswith(TWIN)]

    def conditions(body):
        return [line for line in body if line.startswith('    if:')]

    for job in tree.selectable:
        if job == 'release':
            continue
        want = f"    if: contains(needs.lint.outputs.jobs, ',{job},')"
        if conditions(tree.jobs[job]) != [want]:
            problems.append(f'{job} does not carry exactly the if: with its own id')
        if 'lint' not in needs_of(tree.jobs[job]):
            problems.append(f'{job} does not need lint, whose output its if: reads')
    if conditions(tree.jobs['release']) != [RELEASE_IF]:
        problems.append('release does not carry exactly its if:')
    if not holds_step(tree.jobs['release'], VERDICT_STEP):
        problems.append('release has no verdict step that always runs and reads NEEDS')
    if not holds_step(tree.jobs['lint'], DRAFT_STEP):
        problems.append('lint has no step that refuses a draft with no Blocked on: line')
    for job, body in tree.jobs.items():
        for line in (line for step in steps_of(body) or [] for line in step):
            for named in re.findall(r"contains\(needs\.lint\.outputs\.jobs, ',([^']*),'\)", line):
                if named not in tree.selectable:
                    problems.append(f'a step of {job} waits for {named}, which is not a job')
    others = [job for job in tree.jobs if job != 'release' and not job.endswith(TWIN)]
    if sorted(needs_of(tree.jobs['release'])) != sorted(others):
        missing = sorted(set(others) ^ set(needs_of(tree.jobs['release'])))
        problems.append(f'release does not need every job but itself and the twins: {missing}')

    inner = [field(body, 'name') for body in jobs_of(read(root, NOT_SELECTED)).values()]
    called = {field(body, 'name') for workflow in TWIN_WORKFLOWS
              for body in jobs_of(read(root, f'.github/workflows/{workflow}')).values()}
    for name in inner:
        if name not in called:
            problems.append(f'selftest-not-selected.yml names {name}, which no called workflow has')
    for twin in twins:
        job = twin[:-len(TWIN)]
        body = tree.jobs[twin]
        call = tree.jobs.get(job, [])
        want = (f"    if: needs.lint.outputs.jobs != '' && "
                f"!contains(needs.lint.outputs.jobs, ',{job},')")
        if field(body, 'name') != field(call, 'name'):
            problems.append(f'{twin} does not have the name of {job}')
        if conditions(body) != [want]:
            problems.append(f'{twin} does not carry the opposite condition of {job}')
        if needs_of(body) != ['lint'] or field(body, 'permissions') != '{}':
            problems.append(f'{twin} needs more than lint, or holds a permission')
        if called_by(body) != os.path.basename(NOT_SELECTED):
            problems.append(f'{twin} does not call selftest-not-selected.yml')
        if called_by(call) not in TWIN_WORKFLOWS:
            problems.append(f'{job} has a twin and calls none of {TWIN_WORKFLOWS}')

    reported = {field(body, 'name') for job, body in tree.jobs.items()
                if not called_by(body) and not job.endswith(TWIN)}
    reported |= {f'{field(tree.jobs[twin], "name")} / {name}' for twin in twins for name in inner}
    for context in REQUIRED_CONTEXTS:
        if context not in reported:
            problems.append(f'the required context {context!r} does not always report')
    return problems


def selftest():
    tree = Tree()
    problems = (selection_problems(tree) + bound_problems(tree) + event_problems(tree)
                + verdict_problems() + structure_problems(tree))
    for problem in problems:
        print(f'FAIL {problem}')
    if not problems:
        print('selftest_jobs selftest: ok')
    return 1 if problems else 0


def main(argv):
    if argv == ['--selftest']:
        return selftest()
    if argv == ['select']:
        ids, reasons = select(os.environ, Tree())
        line = output_line(ids)
        print('\n'.join(reasons + [line]))
        if os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as handle:
                handle.write(line + '\n')
        return 0
    if argv == ['verdict']:
        problems = verdict(json.loads(os.environ['NEEDS']), os.environ['GITHUB_EVENT_NAME'])
        for problem in problems:
            print(f'::error::{problem}')
        if not problems:
            print('==> every selected job passed')
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
