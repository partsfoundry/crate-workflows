#!/usr/bin/env python3
"""Which armed app pull requests a push should cut again, and how (name provisional).

    python3 helpers/recut_pull_requests.py plan --repository OWNER/REPO
    python3 helpers/recut_pull_requests.py --selftest

`plan` reads the repository's open pull requests and changes nothing. It keeps a pull request when
both hold:

- our app armed it: the pull request's `auto_merge.enabled_by.login` is the repository owner's
  `{app_slug}[bot]` from `CRATE_WORKFLOWS_APP_SLUG` (`docs/organization-variables.md`, with the
  legacy settings fallback for a legacy organization); settings `owners` is no longer read;
- it is behind its base: `GET /repos/<owner>/<repo>/compare/<base>...<head sha>` answers
  `behind_by > 0`.

It reads the pull requests through `gh`, so `GH_TOKEN` must name a token that reads them. For each
kept pull request it prints one line:

    recut <number> <branch> <workflow> <input>=<value> behind=<n>

The caller dispatches `workflow` on the base branch with `input=value`, which cuts `branch` again
from the base as our app. It prints `nothing to re-cut` when it keeps none. The exit code is 0
whatever it prints, 1 when a pull request or its comparison cannot be read, 2 for bad usage.

A pull request a person armed, or disarmed, is left alone: its `auto_merge.enabled_by` is not one
of ours, or its `auto_merge` is null. So a person's commit on it is never overwritten.

`RECUTS` is the one table: each row names a branch this repository knows how to cut again, the
workflow that cuts it, and the dispatch input. A later app branch joins it in one line.
"""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import organization  # noqa: E402
import organization_variables  # noqa: E402

LIMIT = 500  # the most open pull requests one run reads

# (branch pattern, workflow, dispatch input, value from a match): one line per app branch.
RECUTS = (
    (r'^changelog-v([1-9][0-9]*)$', 'release-weekly.yml', 'refold', r'v\1'),
)


def gh(arguments):
    """gh's standard output; a failure raises."""
    return subprocess.run(['gh', *arguments], check=True, capture_output=True, text=True).stdout


def recut_for(branch):
    """(workflow, input name, input value) for a branch this repository can cut again, or None."""
    for pattern, workflow, name, value in RECUTS:
        match = re.fullmatch(pattern, branch)
        if match:
            return workflow, name, match.expand(value)
    return None


def open_pull_requests(repository, run=gh):
    """The open pull requests as gh lists them, with the fields `plan` reads."""
    return json.loads(run(['pr', 'list', '--repo', repository, '--state', 'open',
                           '--limit', str(LIMIT),
                           '--json', 'number,headRefName,isCrossRepository']))


def read_pull_request(repository, number, run=gh):
    """`GET /repos/<owner>/<repo>/pulls/<number>`: the head, the base and the arming."""
    return json.loads(run(['api', f'repos/{repository}/pulls/{number}']))


def behind_by(repository, base, head, run=gh):
    """How many commits the head is behind the base: `compare/<base>...<head>`'s `behind_by`."""
    answer = json.loads(run(['api', f'repos/{repository}/compare/{base}...{head}']))
    return int(answer['behind_by'])


def plan(repository, run=gh, apps=None, environ=None):
    """One `recut` line per armed app pull request that is behind its base, in list order."""
    if apps is None:
        facts = organization.facts_for(repository.split('/', 1)[0], environ=environ)
        apps = {facts['app_slug'] + '[bot]'}
    lines = []
    for listed in open_pull_requests(repository, run):
        if listed.get('isCrossRepository'):
            continue
        branch = listed['headRefName']
        cut = recut_for(branch)
        if cut is None:
            continue
        workflow, name, value = cut
        pull = read_pull_request(repository, listed['number'], run)
        auto_merge = pull.get('auto_merge')
        if not auto_merge:
            continue
        login = (auto_merge.get('enabled_by') or {}).get('login')
        if login not in apps:
            continue
        behind = behind_by(repository, pull['base']['ref'], pull['head']['sha'], run)
        if behind <= 0:
            continue
        lines.append(f'recut {listed["number"]} {branch} {workflow} {name}={value} '
                     f'behind={behind}')
    return lines


def selftest():
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    os.environ['CRATE_WORKFLOWS_APP_SLUG'] = 'partsfoundry-smelter'
    our_app = organization.facts_for('o')['app_slug'] + '[bot]'
    other_app = 'nife-smelter[bot]'
    head, base = 'a' * 40, 'b' * 40

    def listed(number, branch, fork=False):
        return {'number': number, 'headRefName': branch, 'isCrossRepository': fork}

    def pull(login=None, behind_head=head, base_ref='main'):
        return {'head': {'sha': behind_head}, 'base': {'ref': base_ref},
                'auto_merge': None if login is None else {'enabled_by': {'login': login}}}

    def world(entries, arms, behinds):
        """A stub `run` over the three gh calls: the list, each pull request, each comparison."""
        def run(arguments):
            if arguments[:2] == ['pr', 'list']:
                return json.dumps(entries)
            if arguments[0] == 'api' and '/pulls/' in arguments[1]:
                return json.dumps(arms[arguments[1]])
            if arguments[0] == 'api' and '/compare/' in arguments[1]:
                return json.dumps({'behind_by': behinds[arguments[1]]})
            raise AssertionError(f'unexpected gh call {arguments!r}')
        return run

    def keys(number, pull_request):
        """The two gh paths a kept pull request's judgment reads."""
        return {'pull': f'repos/o/r/pulls/{number}',
                'compare': f'repos/o/r/compare/{pull_request["base"]["ref"]}...'
                           f'{pull_request["head"]["sha"]}'}

    def case(entry, pull_request, behind):
        """(arguments, world) for one pull request list entry."""
        paths = keys(entry['number'], pull_request)
        return paths, world([entry], {paths['pull']: pull_request},
                            {paths['compare']: behind})

    # The branch table matches only a changelog fold of a numbered release.
    check('a changelog branch', recut_for('changelog-v24'),
          ('release-weekly.yml', 'refold', 'v24'))
    for branch in ('changelog-v0', 'changelog-v024', 'changelog-vnext', 'changelog-v24x',
                   'canary-adopt', ''):
        check(f'{branch!r} is not a table row', recut_for(branch), None)

    # An armed app pull request that is behind is kept.
    armed = pull(our_app)
    paths, kept = case(listed(1, 'changelog-v24'), armed, 2)
    got = plan('o/r', kept)
    check('armed by our app and behind', got,
          ['recut 1 changelog-v24 release-weekly.yml refold=v24 behind=2'])

    # Another App is not ours: left alone, and the comparison is never read.
    armed_other = pull(other_app)
    _, got = case(listed(2, 'changelog-v24'), armed_other, 1)
    check('armed by the other app', plan('o/r', got), [])
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        status = main(['recut_pull_requests.py', 'plan', '--repository=o/r'], got)
    check('main leaves a pull request armed by the other app', status, 0)
    check('main prints nothing to re-cut for the other app', printed.getvalue(),
          'nothing to re-cut\n')

    # A person armed it: left alone, and the comparison is never read.
    person = pull('calef')
    person_paths = keys(3, person)

    def no_compare(arguments):
        if '/compare/' in arguments[1]:
            raise AssertionError('a person-armed pull request was compared')
        return world([listed(3, 'changelog-v24')],
                     {person_paths['pull']: person}, {})(arguments)

    check('armed by a person', plan('o/r', no_compare), [])
    _, disarmed = case(listed(4, 'changelog-v24'), pull(None), 4)
    check('disarmed', plan('o/r', disarmed), [])

    # Not behind: left alone.
    level = pull(our_app)
    _, level_world = case(listed(5, 'changelog-v24'), level, 0)
    check('armed but level with its base', plan('o/r', level_world), [])

    # A branch the table does not name is never read.
    def no_read(arguments):
        if '/pulls/' in arguments[1] or '/compare/' in arguments[1]:
            raise AssertionError(f'a branch outside the table was read: {arguments!r}')
        return json.dumps([listed(6, 'canary-adopt')])

    check('a branch outside the table', plan('o/r', no_read), [])

    # A fork's pull request is never read, even with a table branch's name.
    def list_only(arguments):
        if arguments[:2] == ['pr', 'list']:
            return json.dumps([listed(7, 'changelog-v24', fork=True)])
        if '/pulls/' in arguments[1]:
            return json.dumps(pull(our_app))
        return json.dumps({'behind_by': 3})

    check('a fork', plan('o/r', list_only), [])

    # Two kept pull requests keep their list order.
    two = [listed(8, 'changelog-v24'), listed(9, 'changelog-v25')]
    eight, nine = pull(our_app, 'c' * 40), pull(our_app, 'd' * 40)
    eight_paths, nine_paths = keys(8, eight), keys(9, nine)
    arms = {eight_paths['pull']: eight, nine_paths['pull']: nine}
    behinds = {eight_paths['compare']: 1, nine_paths['compare']: 4}
    check('two kept, in list order', plan('o/r', world(two, arms, behinds)),
          ['recut 8 changelog-v24 release-weekly.yml refold=v24 behind=1',
           'recut 9 changelog-v25 release-weekly.yml refold=v25 behind=4'])

    # Unreadable answers fail the command; main prints nothing and exits 1.
    def unreadable(arguments):
        raise subprocess.CalledProcessError(1, ['gh'], output='', stderr='HTTP 500')

    printed, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
        status = main(['recut_pull_requests.py', 'plan', '--repository=o/r'], unreadable)
    check('an unreadable list exits 1', status, 1)
    check('an unreadable list prints nothing to stdout', printed.getvalue(), '')
    check('an unreadable list names the failure',
          errors.getvalue().startswith('recut_pull_requests: cannot read'), True)

    # The command line, down to the lines printed.
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        status = main(['recut_pull_requests.py', 'plan', '--repository=o/r'], kept)
    check('main exits 0', status, 0)
    check('main prints the recut line',
          printed.getvalue(), 'recut 1 changelog-v24 release-weekly.yml refold=v24 behind=2\n')
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        main(['recut_pull_requests.py', 'plan', '--repository=o/r'], no_read)
    check('main prints nothing to re-cut when it keeps none', printed.getvalue(),
          'nothing to re-cut\n')

    printed, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
        status = main(['recut_pull_requests.py', 'plan', '--repository=example/x'], no_read,
                      environ={})
    check('a missing variable exits 2', status, 2)
    check('a missing variable prints nothing to stdout', printed.getvalue(), '')
    check('a missing variable names the variable, organization and page',
          'CRATE_WORKFLOWS_APP_SLUG is not set for organization example' in errors.getvalue()
          and 'docs/organization-variables.md' in errors.getvalue(), True)

    print('recut_pull_requests selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv, run=gh, environ=None):
    environ = os.environ if environ is None else environ
    if argv[1:] == ['--selftest']:
        return selftest()
    parser = argparse.ArgumentParser(prog='recut_pull_requests.py', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    planning = commands.add_parser('plan')
    planning.add_argument('--repository', required=True)
    arguments = parser.parse_args(argv[1:])
    try:
        facts = organization.facts_for(arguments.repository.split('/', 1)[0], environ=environ)
        apps = {facts['app_slug'] + '[bot]'}
    except (organization.OrganizationError, organization_variables.VariableError) as error:
        print(f'recut_pull_requests: {error}', file=sys.stderr)
        return 2
    try:
        lines = plan(arguments.repository, run, apps, environ)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
        detail = getattr(error, 'stderr', '') or error
        print(f'recut_pull_requests: cannot read the pull requests: {detail}', file=sys.stderr)
        return 1
    if lines:
        for line in lines:
            print(line)
    else:
        print('nothing to re-cut')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
