#!/usr/bin/env python3
"""List each repository's settings differences at the release it pins.

    python3 helpers/settings_list.py --selftest

This helper holds the list logic, its command-line entry point and its selftest. The manual is
`script/settings-list`. Every new name here is provisional until calef's naming pass:
`settings_list.py`, the `--from`, `--members` and `--output` options, the JSON keys and the marker.
"""

import ast
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organization  # noqa: E402
import repository_settings  # noqa: E402
import settings_members  # noqa: E402
import settings_owner  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / 'settings' / 'repository-settings.json'
REPOSITORY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$')
PIN = re.compile(r'[0-9a-fA-F]{40}')
ROOT_KEY = ('__settings_list_root__',)
TAG = re.compile(r'^v([1-9][0-9]*)$')


class ApiError(Exception):
    """One failed GitHub read or call."""


def is_404(message):
    """True when `message` is a GitHub 404."""
    text = str(message)
    return 'HTTP 404' in text or 'Not Found' in text


class GitHub:
    """The only class that calls `gh`. `run` is the process runner, so a selftest can answer."""

    def __init__(self, run=subprocess.run):
        self.run = run

    def json(self, path):
        result = self.run(['gh', 'api', path], capture_output=True, text=True)
        if result.returncode != 0:
            why = (result.stderr or '').strip() or f'exit {result.returncode}'
            raise ApiError(why)
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as e:
            raise ApiError(f'gh api {path}: invalid JSON: {e}') from e

    def raw(self, path):
        result = self.run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw', path],
                          capture_output=True, text=True)
        if result.returncode != 0:
            why = (result.stderr or '').strip() or f'exit {result.returncode}'
            raise ApiError(why)
        return result.stdout

    def default_branch(self, repo):
        return self.json(f'repos/{repo}')['default_branch']

    def dispatch(self, repo, workflow):
        result = self.run(['gh', 'workflow', 'run', workflow, '--repo', repo],
                          capture_output=True, text=True)
        if result.returncode != 0:
            why = (result.stderr or '').strip() or f'exit {result.returncode}'
            raise ApiError(why)

    def workflow_files(self, repo, branch):
        try:
            listing = self.json(f'repos/{repo}/contents/.github/workflows?ref={branch}')
        except ApiError as e:
            if is_404(e):
                return []
            raise
        out = []
        for item in listing:
            name = item.get('name') if isinstance(item, dict) else None
            if not name or not (name.endswith('.yml') or name.endswith('.yaml')):
                continue
            out.append((name, self.raw(
                f'repos/{repo}/contents/.github/workflows/{name}?ref={branch}')))
        return out

    def tags(self, template):
        result = self.run(
            ['gh', 'api', '--paginate', '--slurp',
             f'repos/{template}/git/matching-refs/tags/v?per_page=100'],
            capture_output=True, text=True)
        if result.returncode != 0:
            why = (result.stderr or '').strip() or f'exit {result.returncode}'
            raise ApiError(why)
        try:
            pages = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            raise ApiError(f'repos/{template}: invalid tags JSON: {e}') from e
        refs = []
        if isinstance(pages, list):
            for page in pages:
                if isinstance(page, list):
                    refs.extend(page)
                else:
                    refs.append(page)
        elif isinstance(pages, dict):
            refs.append(pages)
        out = {}
        for item in refs:
            if not isinstance(item, dict):
                continue
            ref = item.get('ref') or ''
            if not re.fullmatch(r'refs/tags/v[1-9][0-9]*', ref):
                continue
            sha = (item.get('object') or {}).get('sha')
            if isinstance(sha, str):
                out[ref[len('refs/tags/'):]] = sha
        return out

    def last_run_jobs(self, repo, branch, workflow_key):
        try:
            answer = self.json(f'repos/{repo}/actions/workflows?per_page=100')
            workflows = answer.get('workflows') or []
            by_name, by_stem = {}, {}
            for item in workflows:
                name = item.get('name')
                if name:
                    by_name.setdefault(name.lower(), item)
                path = item.get('path')
                if path:
                    stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
                    by_stem.setdefault(stem.lower(), item)
            found = by_name.get(workflow_key.lower()) or by_stem.get(workflow_key.lower())
            if found is None:
                return None, (f'no workflow named {workflow_key!r} was found on branch '
                              f'{branch!r} of {repo}')
            encoded = urllib.parse.quote(branch, safe='')
            runs = self.json(
                f'repos/{repo}/actions/workflows/{found["id"]}/runs'
                f'?branch={encoded}&status=completed&per_page=100')
            items = runs.get('workflow_runs') or []
            chosen = None
            for run in items:
                head = run.get('head_repository') or {}
                full = (head.get('full_name') or '').lower()
                if full == repo.lower() and run.get('event') in (
                        'push', 'schedule', 'workflow_dispatch'):
                    chosen = run
                    break
            if chosen is None:
                return None, (f'no completed run of workflow {workflow_key!r} on branch '
                              f'{branch!r} of {repo} counts as a run of {repo}')
            run_id = chosen.get('id')
            jobs = []
            seen = 0
            page = 1
            while True:
                answer = self.json(
                    f'repos/{repo}/actions/runs/{run_id}/jobs?per_page=100&page={page}')
                batch = answer.get('jobs') or []
                seen += len(batch)
                jobs += [{'name': job.get('name'), 'conclusion': job.get('conclusion')}
                         for job in batch if job.get('name')]
                total = answer.get('total_count')
                if len(batch) < 100 or (total is not None and seen >= total):
                    return jobs, None
                page += 1
        except ApiError as e:
            return None, str(e)


def fetch_release(template, tag, sha, dest):
    """Clone `template` at `tag` into `dest`, and refuse a checkout whose HEAD is not `sha`."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    clone = subprocess.run(
        ['git', 'clone', '--depth', '1', '--branch', tag,
         f'https://github.com/{template}.git', str(dest)],
        capture_output=True, text=True, env=env)
    if clone.returncode != 0:
        lines = [line for line in (clone.stderr or '').splitlines() if line.strip()]
        raise RuntimeError(lines[-1] if lines else f'git clone exited {clone.returncode}')
    head = subprocess.run(['git', '-C', str(dest), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, env=env)
    if head.returncode != 0:
        lines = [line for line in (head.stderr or '').splitlines() if line.strip()]
        raise RuntimeError(lines[-1] if lines else f'git rev-parse exited {head.returncode}')
    got = head.stdout.strip()
    if got != sha:
        raise RuntimeError(f'{dest}: HEAD is {got}, not the pinned {sha}')


def run_release_check(release_dir, repo, members):
    """Run the pinned release's own `script/check-settings` for `repo` and `members`."""
    args = []
    for member in members:
        args += ['--member', member]
    result = subprocess.run(
        [sys.executable, str(Path(release_dir) / 'script' / 'check-settings'), repo, *args],
        capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def parse_differences(stdout):
    """The differences in a `check-settings` run's standard output."""
    lines = stdout.splitlines()
    header = None
    for index, line in enumerate(lines):
        match = re.match(r'^check-settings: (\d+) difference\(s\) between the template and ', line)
        if match:
            header = (index, int(match.group(1)))
            break
    if header is None:
        raise ValueError('check-settings output has no difference header')
    index, count = header
    differences = [line[4:] for line in lines[index + 1:] if line.startswith('  - ')]
    if len(differences) != count:
        raise ValueError(
            f'check-settings reported {count} difference(s), and {len(differences)} were read')
    return differences


def manifest_members(gh, repo):
    """`(names, has_glob)` for the root `Cargo.toml` of `repo`."""
    try:
        text = gh.raw(f'repos/{repo}/contents/Cargo.toml')
    except ApiError as e:
        if is_404(e):
            return [], False
        raise
    names = list(settings_members.workspace_members(text))
    try:
        doc = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, TypeError):
        doc = {}
    package = doc.get('package')
    workspace = doc.get('workspace')
    if isinstance(package, dict) and isinstance(workspace, dict):
        name = package.get('name')
        if isinstance(name, str) and name not in names:
            names.append(name)
    has_glob = any(any(mark in name for mark in '*?[') for name in names)
    return names, has_glob


def release_required_contexts(release_dir, repo, gh, members):
    """`{ruleset name: [context, ...]}` from the release's own settings file."""
    try:
        raw = json.loads((Path(release_dir) / 'settings' /
                          'repository-settings.json').read_text(encoding='utf-8'))

        def fetch_file(where):
            try:
                return gh.raw(f'repos/{where}/contents/.github/repository-settings.toml')
            except ApiError as e:
                if 'HTTP 404' in str(e):
                    raise repository_settings.Missing(where) from e
                raise repository_settings.Unreadable(str(e)) from e

        resolution = repository_settings.load(raw, repo, fetch_fn=fetch_file)
        settings = settings_owner.for_owner(resolution.settings, repo.split('/')[0])
        settings = settings_members.expand(settings, members)
        out = {}
        for ruleset in settings.get('rulesets') or []:
            checks = ((ruleset.get('rules') or {}).get('required_status_checks') or {})
            contexts = []
            for entry in checks.get('required_status_checks') or []:
                context = entry.get('context')
                if context is not None:
                    contexts.append(context)
            out[ruleset.get('name')] = contexts
        return out
    except Exception as e:
        raise ValueError(f'release required contexts for {repo}: {e}') from e


def new_required_contexts(differences, release_dir, repo, gh, members):
    """Every new required check context, or one whose ruleset is not yet right, in order."""
    out = []
    required_map = None
    for difference in differences:
        match = re.match(
            r'^ruleset ".*": required checks differ; missing (\[.*\]), extra (\[.*\])$',
            difference)
        if match:
            try:
                missing = ast.literal_eval(match.group(1))
            except (ValueError, SyntaxError) as e:
                raise ValueError(f'cannot read missing required checks from {difference!r}: {e}') from e
            for context in missing:
                if context not in out:
                    out.append(context)
            continue
        match = re.match(
            r'^ruleset "(?P<name>.*)": (?:missing|rule required_status_checks missing|'
            r'enforcement is )', difference)
        if match:
            if required_map is None:
                required_map = release_required_contexts(release_dir, repo, gh, members)
            for context in required_map.get(match.group('name'), []):
                if context not in out:
                    out.append(context)
    return out


def unrepairable(difference):
    """A reason sentence when applying the release's settings does not repair `difference`."""
    if re.match(r'^rulesets unreadable: environment .*\(HTTP 404\)$', difference):
        return None
    if difference.startswith('metadata.description: '):
        if difference.startswith('metadata.description: file says '):
            return None
        return f'applying does not repair: {difference}'
    if re.match(r'^label .*: not in the palette$', difference):
        return f'applying does not repair: {difference}'
    if re.match(r'^environment .*: the profile says this repository has none; remove it$',
                difference):
        return f'applying does not repair: {difference}'
    if difference.startswith('profile '):
        return f'applying does not repair: {difference}'
    if difference.startswith('security/code_scanning'):
        return f'applying does not repair: {difference}'
    if any(part in difference for part in (
            'reading the rulesets needs', 'unreadable', 'could not read',
            'unverifiable by read')):
        return f'applying does not repair: {difference}'
    if (difference.startswith("required check '") and
            ': no job in the most recent run of workflow ' in difference):
        return f'applying does not repair: {difference}'
    return None


def workflow_for_context(context):
    """The workflow key that supplies one required check."""
    job = context.split(' / ', 1)[0]
    return job.split('-', 1)[0]


def _uses_value(rest):
    """The value of a `uses:` line after `uses:`, with quotes and any trailing comment removed."""
    rest = rest.strip()
    if rest[:1] in ('"', "'"):
        quote = rest[0]
        end = rest.find(quote, 1)
        return rest[1:end] if end != -1 else None
    return re.split(r'[\s#]', rest, maxsplit=1)[0] if rest else None


def check_repository(repo, gh, template, cache, members_override=None,
                     fetch_release=fetch_release):
    """The comparison for one repository."""
    result = {
        'repo': repo,
        'tag': None,
        'sha': None,
        'members': [],
        'workflow_files': [],
        'differences': [],
        'reasons': [],
        'state': 'apart',
    }
    try:
        branch = gh.default_branch(repo)
        files = gh.workflow_files(repo, branch)
    except ApiError as e:
        result['reasons'] = [str(e)]
        return result
    prefix = f'{template}/.github/workflows/weekly.yml@'
    calls = []
    for name, text in files:
        for line in text.splitlines():
            if line.lstrip().startswith('#'):
                continue
            match = re.match(r'^\s*(?:-\s+)?uses:\s*(.*)$', line)
            if not match:
                continue
            value = _uses_value(match.group(1))
            if value is None or not value.startswith(prefix):
                continue
            rest = value[len(prefix):]
            if PIN.fullmatch(rest):
                calls.append((Path(name).name, rest))
    if not calls:
        result['reasons'] = [f'no call to {template}/.github/workflows/weekly.yml pins a release']
        return result
    shas = []
    for _, sha in calls:
        if sha not in shas:
            shas.append(sha)
    if len(shas) > 1:
        result['reasons'] = [f'more than one release is pinned: {", ".join(shas)}']
        return result
    sha = shas[0]
    workflow_files = []
    for name, _ in calls:
        if name not in workflow_files:
            workflow_files.append(name)
    result['workflow_files'] = workflow_files
    result['sha'] = sha
    try:
        if template not in cache:
            cache[template] = gh.tags(template)
        tags = cache[template]
    except ApiError as e:
        result['reasons'] = [str(e)]
        return result
    matching = [tag for tag, tag_sha in tags.items() if tag_sha.lower() == sha.lower()]
    if not matching:
        result['reasons'] = [f'pins {sha}, which is not a release tag of {template}']
        return result

    def tag_number(tag):
        match = TAG.fullmatch(tag)
        return int(match.group(1)) if match else -1

    tag = max(matching, key=tag_number)
    result['tag'] = tag
    if members_override is not None:
        members = list(members_override)
    else:
        try:
            names, has_glob = manifest_members(gh, repo)
        except ApiError as e:
            result['reasons'] = [str(e)]
            return result
        if has_glob:
            globs = [name for name in names if any(mark in name for mark in '*?[')]
            result['reasons'] = [
                f'{repo}: workspace member {", ".join(globs)} is a glob; pass the packages with '
                f'--members {repo}=PACKAGE[,PACKAGE...]']
            return result
        members = names if len(names) >= 2 else []
    result['members'] = members
    try:
        key = (tag, sha)
        if key not in cache:
            root = cache.get(ROOT_KEY)
            if root is None:
                root = Path(tempfile.mkdtemp(prefix='settings-list-'))
                cache[ROOT_KEY] = root
            dest = Path(root) / f'{tag}-{sha}'
            fetch_release(template, tag, sha, dest)
            cache[key] = dest
        release_dir = cache[key]
    except Exception as e:
        result['reasons'] = [str(e)]
        return result
    try:
        returncode, stdout, stderr = run_release_check(release_dir, repo, members)
    except Exception as e:
        result['reasons'] = [str(e)]
        return result
    if returncode == 0:
        result['state'] = 'clean'
        result['differences'] = []
        result['reasons'] = []
        return result
    if returncode == 1:
        try:
            differences = parse_differences(stdout)
        except ValueError as e:
            result['reasons'] = [str(e)]
            return result
        result['differences'] = differences
        reasons = []
        try:
            contexts = new_required_contexts(differences, release_dir, repo, gh, members)
        except ValueError as e:
            reasons.append(str(e))
            contexts = []
        lookups = {}
        for context in contexts:
            key = workflow_for_context(context)
            if key not in lookups:
                lookups[key] = gh.last_run_jobs(repo, branch, key)
            jobs, why = lookups[key]
            if jobs is None:
                reasons.append(
                    f"new required check '{context}': the last run of workflow '{key}' on "
                    f"'{branch}' did not report it ({why})")
                continue
            job = next((item for item in jobs if item.get('name') == context), None)
            if job is None:
                reasons.append(
                    f"new required check '{context}': the last run of workflow '{key}' on "
                    f"'{branch}' did not report it")
            elif job.get('conclusion') not in ('success', 'skipped'):
                reasons.append(
                    f"new required check '{context}': the last run of workflow '{key}' on "
                    f"'{branch}' reported it {job.get('conclusion')}")
        for difference in differences:
            reason = unrepairable(difference)
            if reason is not None:
                reasons.append(reason)
        deduped = []
        for reason in reasons:
            if reason not in deduped:
                deduped.append(reason)
        result['reasons'] = deduped
        result['state'] = 'list' if not deduped else 'apart'
        return result
    text = stderr if (stderr or '').strip() else stdout
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    last = lines[-1] if lines else ''
    result['reasons'] = [f'check-settings exited {returncode}: {last}']
    return result


class _Document(dict):
    """A dict that carries the total number of named repositories without serializing it."""

    total = 0


def build_list(results, template, now):
    """The approved-list JSON object for `results`."""
    document = _Document(
        version=1,
        generated_at=now.strftime('%Y-%m-%dT%H:%M:%SZ'),
        template=template,
        repositories=[],
        apart=[],
    )
    document.total = len(results)
    for result in results:
        if result.get('state') == 'list':
            document['repositories'].append({
                'repo': result['repo'],
                'tag': result.get('tag'),
                'sha': result.get('sha'),
                'members': list(result.get('members') or []),
                'differences': list(result.get('differences') or []),
            })
        elif result.get('state') == 'apart':
            document['apart'].append({
                'repo': result['repo'],
                'tag': result.get('tag'),
                'sha': result.get('sha'),
                'members': list(result.get('members') or []),
                'reasons': list(result.get('reasons') or []),
                'differences': list(result.get('differences') or []),
            })
    return document


def render_text(document, digest=None):
    """The text the consumer's tools put on the one open issue."""
    repositories = document.get('repositories') or []
    apart = document.get('apart') or []
    lines = [f'<!-- settings-list: {document.get("template")} -->']
    if repositories:
        lines += ['', f'Settings to approve ({len(repositories)}):', '']
        for entry in repositories:
            tag = entry.get('tag') or 'no release'
            sha = (entry.get('sha') or '')[:12]
            lines.append(f'- {entry["repo"]} ({tag}, {sha}):')
            for difference in entry.get('differences') or []:
                lines.append(f'  - {difference}')
    if apart:
        lines += ['', f'Apart, do not apply yet ({len(apart)}):', '']
        for entry in apart:
            tag = entry.get('tag') or 'no release'
            sha = (entry.get('sha') or '')[:12]
            reasons = '; '.join(entry.get('reasons') or [])
            lines.append(f'- {entry["repo"]} ({tag}, {sha}): {reasons}')
            for difference in entry.get('differences') or []:
                lines.append(f'  - {difference}')
    if repositories:
        lines.append(
            '\nQuestion for calef: approve applying these settings? The approved list records '
            "each repository's pinned release and its differences; the apply command refuses a "
            'repository that has changed since.')
        if digest is not None:
            lines.append(f'\nApproved list: sha256 {digest}')
        else:
            lines.append(
                '\nApproved list: not written; pass --output FILE to write the list the apply '
                'command takes')
    if not repositories and not apart:
        total = getattr(document, 'total', len(repositories) + len(apart))
        lines.append(f'settings-list: no differences in {total} repository(ies)')
    return '\n'.join(lines)


def usage():
    return ('usage: script/settings-list <owner/name>... [--from FILE] '
            '[--members OWNER/NAME=CRATE[,CRATE...]]... [--output FILE]\n'
            '       script/settings-list --selftest')


def main(argv, gh=None, fetch_release=fetch_release):
    args = list(argv[1:])
    if args == ['--selftest']:
        return selftest()
    repos = []
    seen = set()
    members_map = {}
    output = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--from':
            if index + 1 >= len(args):
                print('settings-list: --from wants a file', file=sys.stderr)
                return 2
            path = args[index + 1]
            index += 2
            try:
                text = Path(path).read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError) as e:
                print(f'settings-list: cannot read {path}: {e}', file=sys.stderr)
                return 2
            for lineno, line in enumerate(text.splitlines(), 1):
                stripped = line.strip()
                if not stripped or stripped.startswith('#'):
                    continue
                if not REPOSITORY.fullmatch(stripped):
                    print(f'settings-list: {path}:{lineno}: malformed repository line: '
                          f'{stripped}', file=sys.stderr)
                    return 2
                if stripped not in seen:
                    seen.add(stripped)
                    repos.append(stripped)
        elif arg == '--members':
            if index + 1 >= len(args):
                print('settings-list: --members wants OWNER/NAME=CRATE[,CRATE...]',
                      file=sys.stderr)
                return 2
            spec = args[index + 1]
            index += 2
            if '=' not in spec:
                print(f'settings-list: --members wants OWNER/NAME=CRATE[,CRATE...], got {spec!r}',
                      file=sys.stderr)
                return 2
            repo_name, crates_text = spec.split('=', 1)
            crates = crates_text.split(',')
            if (not REPOSITORY.fullmatch(repo_name) or not crates_text or
                    any(not crate for crate in crates)):
                print(f'settings-list: --members wants OWNER/NAME=CRATE[,CRATE...], got {spec!r}',
                      file=sys.stderr)
                return 2
            members_map[repo_name] = crates
        elif arg == '--output':
            if index + 1 >= len(args):
                print('settings-list: --output wants a file', file=sys.stderr)
                return 2
            output = args[index + 1]
            index += 2
        elif arg.startswith('-'):
            print(f'settings-list: unknown option {arg}', file=sys.stderr)
            return 2
        else:
            if not REPOSITORY.fullmatch(arg):
                print(f'settings-list: malformed repository {arg!r}', file=sys.stderr)
                return 2
            if arg not in seen:
                seen.add(arg)
                repos.append(arg)
            index += 1
    if not repos:
        print(usage(), file=sys.stderr)
        return 2
    for name in members_map:
        if name not in seen:
            print(f'settings-list: --members names {name}, which is not among the named '
                  f'repositories', file=sys.stderr)
            return 2
    try:
        template = organization.load()['repository']
    except organization.OrganizationError as e:
        print(f'settings-list: {e}', file=sys.stderr)
        return 2
    github = gh if gh is not None else GitHub()
    now = datetime.datetime.now(datetime.timezone.utc)
    with tempfile.TemporaryDirectory() as tmp:
        cache = {ROOT_KEY: Path(tmp)}
        results = []
        for repo in repos:
            print(f'settings-list: checking {repo}', file=sys.stderr)
            results.append(check_repository(
                repo, github, template, cache,
                members_override=members_map.get(repo), fetch_release=fetch_release))
    document = build_list(results, template, now)
    digest = None
    if output is not None:
        data = (json.dumps(document, indent=2) + '\n').encode('utf-8')
        try:
            Path(output).write_bytes(data)
        except OSError as e:
            print(f'settings-list: cannot write {output}: {e}', file=sys.stderr)
            return 2
        digest = hashlib.sha256(data).hexdigest()
    print(render_text(document, digest))
    return 0


def selftest():
    """The offline selftest, with fake GitHub answers and fixture releases."""
    ok = True

    def check(condition, name, detail=''):
        nonlocal ok
        if not condition:
            ok = False
            print(f'FAIL {name}' + (f': {detail}' if detail else ''))

    class FakeGitHub:
        def __init__(self, branch='main', workflow_files=None, tags=None, manifests=None,
                     runs=None, settings_files=None, defaults=None):
            self.branch = branch
            self.workflow_files_map = workflow_files or {}
            self.tags_map = tags or {}
            self.manifest_map = manifests or {}
            self.runs_map = runs or {}
            self.settings_file_map = settings_files or {}
            self.defaults = defaults or {}

        def default_branch(self, repo):
            value = self.defaults.get(repo)
            if isinstance(value, Exception):
                raise value
            return value or self.branch

        def workflow_files(self, repo, branch):
            value = self.workflow_files_map.get(repo, [])
            if isinstance(value, Exception):
                raise value
            return value

        def tags(self, template):
            value = self.tags_map.get(template, {})
            if isinstance(value, Exception):
                raise value
            return value

        def raw(self, path):
            if path.endswith('/contents/Cargo.toml'):
                repo = path[len('repos/'):-len('/contents/Cargo.toml')]
                value = self.manifest_map.get(repo, ApiError('gh: Not Found (HTTP 404)'))
            elif path.endswith('/contents/.github/repository-settings.toml'):
                repo = path[len('repos/'):-len('/contents/.github/repository-settings.toml')]
                value = self.settings_file_map.get(repo, 'profile = "published-crate"\n')
            else:
                value = ApiError('gh: Not Found (HTTP 404)')
            if isinstance(value, Exception):
                raise value
            return value

        def last_run_jobs(self, repo, branch, workflow_key):
            value = self.runs_map.get((repo, branch, workflow_key),
                                      (None, f'no run of workflow {workflow_key!r}'))
            if isinstance(value, Exception):
                raise value
            return value

    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        logs = scratch / 'logs'
        logs.mkdir()
        releases = {}

        def make_release(name, settings, responses):
            directory = scratch / 'releases' / name
            (directory / 'script').mkdir(parents=True)
            (directory / 'settings').mkdir()
            log = logs / f'{name}.log'
            script = (
                '#!/usr/bin/env python3\n'
                'import json, sys\n'
                'from pathlib import Path\n'
                f'log = Path({str(log)!r})\n'
                'with log.open("a") as f:\n'
                '    f.write(json.dumps(sys.argv[1:]) + "\\n")\n'
                f'responses = json.loads({json.dumps(responses)!r})\n'
                'repo = sys.argv[1]\n'
                'entry = responses.get(repo, responses.get("*", {"rc": 0}))\n'
                'sys.stdout.write(entry.get("stdout", ""))\n'
                'sys.stderr.write(entry.get("stderr", ""))\n'
                'sys.exit(entry.get("rc", 0))\n')
            path = directory / 'script' / 'check-settings'
            path.write_text(script, encoding='utf-8')
            path.chmod(0o755)
            (directory / 'settings' / 'repository-settings.json').write_text(
                json.dumps(settings), encoding='utf-8')
            releases[name] = directory
            return directory

        def base_settings(main_contexts, tags_name='tags'):
            return {
                'template': {'organization': 'partsfoundry',
                             'repository': 'partsfoundry/crate-workflows',
                             'repositories_elsewhere': []},
                'metadata': {'topics': []},
                'actions': {'patterns_allowed': []},
                'environment': {'name': 'crates-io', 'reviewers': ['someone']},
                'rulesets': [
                    {'name': 'main', 'enforcement': 'active',
                     'rules': {'required_status_checks': {
                         'required_status_checks': [
                             {'context': context} for context in main_contexts]}}},
                    {'name': tags_name, 'enforcement': 'active',
                     'rules': {'creation': True}},
                ],
                'profiles': {'published-crate': {}},
            }

        def header(repo, differences):
            lines = [f'check-settings: {len(differences)} difference(s) between the template and '
                     f'{repo}:']
            lines += [f'  - {difference}' for difference in differences]
            return '\n'.join(lines) + '\n'

        settings_v38 = base_settings(['check / fmt'])
        settings_v41 = base_settings(['check / fmt'])
        sha38 = 'a' * 40
        sha41 = 'b' * 40
        sha39 = 'c' * 40
        sha_other = 'd' * 40
        template = 'partsfoundry/crate-workflows'
        pin38 = f'{template}/.github/workflows/weekly.yml@{sha38}'
        pin41 = f'{template}/.github/workflows/weekly.yml@{sha41}'
        pin39 = f'{template}/.github/workflows/weekly.yml@{sha39}'

        def weekly_text(pin, comment=''):
            suffix = f' {comment}' if comment else ''
            return f'jobs:\n  weekly:\n    uses: {pin}{suffix}\n'

        make_release('v38', settings_v38, {
            'o/old': {'rc': 1, 'stdout': header(
                'o/old', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/clean': {'rc': 0, 'stdout': '==> check-settings: o/clean matches the template\n'},
            'o/notreported': {'rc': 1, 'stdout': header(
                'o/notreported',
                ["ruleset \"main\": required checks differ; missing ['check / tests (32-bit)'], "
                 'extra []'])},
            'o/failure': {'rc': 1, 'stdout': header(
                'o/failure',
                ["ruleset \"main\": required checks differ; missing ['check / fmt'], extra []"])},
            'o/success': {'rc': 1, 'stdout': header(
                'o/success',
                ["ruleset \"main\": required checks differ; missing ['check / fmt'], extra []"])},
            'o/skipped': {'rc': 1, 'stdout': header(
                'o/skipped',
                ["ruleset \"main\": required checks differ; missing ['check / fmt'], extra []"])},
            'o/ruleset-rule-missing': {'rc': 1, 'stdout': header(
                'o/ruleset-rule-missing',
                ['ruleset "main": rule required_status_checks missing'])},
            'o/ruleset-missing': {'rc': 1, 'stdout': header(
                'o/ruleset-missing', ['ruleset "main": missing'])},
            'o/ruleset-off': {'rc': 1, 'stdout': header(
                'o/ruleset-off', ['ruleset "main": enforcement is disabled'])},
            'o/tags-missing': {'rc': 1, 'stdout': header(
                'o/tags-missing', ['ruleset "tags": missing'])},
            'o/env404': {'rc': 1, 'stdout': (
                'check-settings: 2 difference(s) between the template and o/env404:\n'
                '  - rulesets unreadable: environment crates-io: gh: Not Found (HTTP 404)\n'
                '\n'
                "  - metadata.description: file says 'a', repository has 'b'\n")},
            'o/ws-two': {'rc': 1, 'stdout': header(
                'o/ws-two', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/virtual-one': {'rc': 1, 'stdout': header(
                'o/virtual-one', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/override': {'rc': 1, 'stdout': header(
                'o/override', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/fork': {'rc': 1, 'stdout': header(
                'o/fork', ["ruleset \"main\": required checks differ; missing ['check / fmt'], "
                 'extra []'])},
            'o/pr': {'rc': 1, 'stdout': header(
                'o/pr', ["ruleset \"main\": required checks differ; missing ['check / fmt'], "
                 'extra []'])},
            'o/norun': {'rc': 1, 'stdout': header(
                'o/norun', ["ruleset \"main\": required checks differ; missing ['check / fmt'], "
                 'extra []'])},
            'o/a': {'rc': 1, 'stdout': header(
                'o/a', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/b': {'rc': 1, 'stdout': header(
                'o/b', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/head-mismatch': {'rc': 1, 'stdout': header(
                'o/head-mismatch', ["metadata.description: file says 'a', repository has 'b'"])},
            'o/mismatch': {'rc': 1, 'stdout': (
                'check-settings: 2 difference(s) between the template and o/mismatch:\n'
                "  - metadata.description: file says 'a', repository has 'b'\n")},
        })
        make_release('v41', settings_v41, {
            'o/old': {'rc': 1, 'stdout': header(
                'o/old', ["metadata.description: file says 'newest', repository has 'b'"])},
        })
        make_release('v39', settings_v38, {
            'o/commented': {'rc': 1, 'stdout': header(
                'o/commented', ["metadata.description: file says 'a', repository has 'b'"])},
        })

        def fake_fetch(template_name, tag, sha, dest):
            source = releases.get(tag)
            if source is None:
                raise RuntimeError(f'no fixture release {tag}')
            import shutil
            shutil.copytree(source, dest)

        def workflow_map(pins):
            return {repo: [('weekly.yml', weekly_text(pin))] for repo, pin in pins.items()}

        # Case 1: an older release is compared with that release, and a wrong HEAD is apart.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/old': pin38}),
            tags={template: {'v38': sha38, 'v41': sha41}},
        )
        (scratch / 'cache1').mkdir()
        cache1 = {ROOT_KEY: scratch / 'cache1'}
        result = check_repository('o/old', gh, template, cache1, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['tag'] == 'v38' and
              result['differences'] == ["metadata.description: file says 'a', repository has 'b'"],
              'a repository on an older release is compared with that release and not with the '
              'newest', repr(result))
        check(not (logs / 'v41.log').exists(),
              'a repository on an older release never runs the newest release script')

        # fetch_release refuses a HEAD that is not the pinned SHA.
        saved_run = subprocess.run
        calls_seen = []

        class FakeRun:
            def __init__(self, answers):
                self.answers = answers

            def __call__(self, cmd, **kwargs):
                calls_seen.append(cmd)
                if cmd[:2] == ['git', 'clone']:
                    return type('R', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
                return type('R', (), {'returncode': 0, 'stdout': sha_other + '\n',
                                      'stderr': ''})()

        subprocess.run = FakeRun(None)
        try:
            try:
                fetch_release(template, 'v38', sha38, scratch / 'head-mismatch')
                check(False, 'a fixture whose checked-out HEAD is not the pinned SHA gives apart',
                      'fetch_release accepted a wrong HEAD')
            except RuntimeError as e:
                check('HEAD' in str(e) and sha_other in str(e),
                      'a fixture whose checked-out HEAD is not the pinned SHA gives apart', str(e))
        finally:
            subprocess.run = saved_run

        def wrong_head(template_name, tag, sha, dest):
            raise RuntimeError(f'{dest}: HEAD is {sha_other}, not the pinned {sha}')

        gh = FakeGitHub(
            workflow_files=workflow_map({'o/head-mismatch': pin38}),
            tags={template: {'v38': sha38}},
        )
        (scratch / 'cache-head').mkdir()
        result = check_repository('o/head-mismatch', gh, template,
                                  {ROOT_KEY: scratch / 'cache-head'}, fetch_release=wrong_head)
        check(result['state'] == 'apart' and any('HEAD' in r for r in result['reasons']),
              'a fixture whose checked-out HEAD is not the pinned SHA gives apart', repr(result))

        # Case 2: exit 0 is clean and in neither list.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/clean': pin38}),
            tags={template: {'v38': sha38}},
        )
        clean = check_repository('o/clean', gh, template,
                                 cache1, fetch_release=fake_fetch)
        check(clean['state'] == 'clean' and clean['differences'] == [] and clean['reasons'] == [],
              'exit 0 from check-settings gives clean', repr(clean))
        doc = build_list([clean], template, datetime.datetime(2026, 12, 30, 11, 30,
                                                             tzinfo=datetime.timezone.utc))
        check(doc['repositories'] == [] and doc['apart'] == [],
              'a repository without differences is not on the list', repr(doc))

        # Case 3: a required check that is not reported puts the repository apart.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/notreported': pin38}),
            tags={template: {'v38': sha38}},
            runs={('o/notreported', 'main', 'check'): (
                [{'name': 'check / fmt', 'conclusion': 'success'}], None)},
        )
        result = check_repository('o/notreported', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and
              any("new required check 'check / tests (32-bit)'" in r and 'check' in r
                  for r in result['reasons']),
              'a required check that is not reported puts a repository apart', repr(result))

        # Case 4: failure is apart; success and skipped are list.
        for conclusion, state in (('failure', 'apart'), ('success', 'list'),
                                  ('skipped', 'list')):
            repo_name = f'o/{conclusion}'
            gh = FakeGitHub(
                workflow_files=workflow_map({repo_name: pin38}),
                tags={template: {'v38': sha38}},
                runs={(repo_name, 'main', 'check'): (
                    [{'name': 'check / fmt', 'conclusion': conclusion}], None)},
            )
            result = check_repository(repo_name, gh, template,
                                      cache1, fetch_release=fake_fetch)
            check(result['state'] == state and
                  result['differences'] == [
                      "ruleset \"main\": required checks differ; missing ['check / fmt'], extra []"],
                  f'a job conclusion {conclusion} gives {state}', repr(result))

        # Case 5: missing ruleset, missing rule and disabled enforcement look up the release's
        # required contexts; a tags ruleset with no required check gives list.
        for repo_name in ('o/ruleset-rule-missing', 'o/ruleset-missing', 'o/ruleset-off'):
            gh = FakeGitHub(
                workflow_files=workflow_map({repo_name: pin38}),
                tags={template: {'v38': sha38}},
                runs={(repo_name, 'main', 'check'): (
                    [{'name': 'check / fmt', 'conclusion': 'failure'}], None)},
            )
            result = check_repository(repo_name, gh, template,
                                      cache1, fetch_release=fake_fetch)
            check(result['state'] == 'apart' and
                  any("new required check 'check / fmt'" in r and 'failure' in r
                      for r in result['reasons']),
                  f'{repo_name} looks up the release required context', repr(result))
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/tags-missing': pin38}),
            tags={template: {'v38': sha38}},
        )
        result = check_repository('o/tags-missing', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['differences'] == ['ruleset "tags": missing'],
              'a missing tags ruleset with no required check is list', repr(result))

        # Case 6: unrepairable differences, and blank lines in the output.
        for difference in (
                'label batching: not in the palette',
                'environment crates-io: the profile says this repository has none; remove it',
                'profile not-rust: the root Cargo.toml exists, but the not-rust profile requires '
                'no Rust at the root',
                'labels unreadable: HTTP 500',
                'metadata.description: x has no description: add description',
                "required check 'check / fmt': no job in the most recent run of workflow 'check' "
                'reports it',
                'o/r: reading the rulesets needs repository Administration read-only, which the '
                'GITHUB_TOKEN cannot be granted',
                'security/code_scanning: file says True, repository has False',
                'security/code_scanning unread on o/r: HTTP 403; this is not a statement that '
                'code scanning is on or off'):
            check(unrepairable(difference) is not None,
                  f'unrepairable: {difference[:40]}', repr(unrepairable(difference)))
        for difference in (
                "metadata.description: file says 'a', repository has 'b'",
                'rulesets unreadable: environment crates-io: gh: Not Found (HTTP 404)'):
            check(unrepairable(difference) is None, f'repairable: {difference[:40]}',
                  repr(unrepairable(difference)))
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/env404': pin38}),
            tags={template: {'v38': sha38}},
        )
        result = check_repository('o/env404', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['differences'] == [
            'rulesets unreadable: environment crates-io: gh: Not Found (HTTP 404)',
            "metadata.description: file says 'a', repository has 'b'"],
            'an environment 404 followed by a blank line and another difference reads both',
            repr(result))

        # Case 7: no call, no tag, a commented pin, and a commented-out uses line.
        gh = FakeGitHub(
            workflow_files={'o/nocall': [('weekly.yml', 'jobs:\n  x:\n    uses: o/other/.github/workflows/check.yml@' + sha38 + '\n')]},
            tags={template: {'v38': sha38}},
        )
        result = check_repository('o/nocall', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and result['reasons'] == [
            f'no call to {template}/.github/workflows/weekly.yml pins a release'],
            'no weekly.yml call gives apart', repr(result))
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/notag': f'{template}/.github/workflows/weekly.yml@{sha_other}'}),
            tags={template: {'v38': sha38}},
        )
        result = check_repository('o/notag', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and
              result['reasons'] == [f'pins {sha_other}, which is not a release tag of {template}'],
              'a pin that matches no release tag gives apart', repr(result))
        commented = (
            'jobs:\n'
            f'  weekly:\n'
            f'    uses: {pin39} # 2026-12-26 main\n'
            f'  other:\n'
            f'    # - uses: {template}/.github/workflows/weekly.yml@{sha_other}\n'
            f'    uses: {template}/.github/workflows/check.yml@{sha38}\n')
        gh = FakeGitHub(
            workflow_files={'o/commented': [('weekly.yml', commented)]},
            tags={template: {'v38': sha38, 'v39': sha39}},
        )
        result = check_repository('o/commented', gh, template,
                                  {ROOT_KEY: scratch / 'cache1'}, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['tag'] == 'v39' and
              result['workflow_files'] == ['weekly.yml'],
              'a commented pin reads its release and a commented-out uses line is ignored',
              repr(result))

        # Case 8: workspace members and the manifest read.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/ws-two': pin38, 'o/virtual-one': pin38,
                                         'o/glob': pin38, 'o/override': pin38,
                                         'o/manifest-fail': pin38}),
            tags={template: {'v38': sha38}},
            manifests={
                'o/ws-two': '[package]\nname = "a"\n[workspace]\nmembers = ["oracle"]\n',
                'o/virtual-one': '[workspace]\nmembers = ["one"]\n',
                'o/glob': '[workspace]\nmembers = ["crates/*"]\n',
                'o/manifest-fail': ApiError('gh: HTTP 500'),
            },
        )
        result = check_repository('o/ws-two', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['members'] == ['oracle', 'a'],
              'a root package and one member pass two --member arguments', repr(result))
        check(json.loads((logs / 'v38.log').read_text().splitlines()[-1]) ==
              ['o/ws-two', '--member', 'oracle', '--member', 'a'],
              'the two --member arguments reach check-settings',
              (logs / 'v38.log').read_text())
        result = check_repository('o/virtual-one', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['members'] == [],
              'a virtual workspace with one member passes no --member', repr(result))
        check(json.loads((logs / 'v38.log').read_text().splitlines()[-1]) == ['o/virtual-one'],
              'the virtual workspace passes none to check-settings',
              (logs / 'v38.log').read_text())
        result = check_repository('o/glob', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and any(
            'crates/*' in r and '--members o/glob=PACKAGE[,PACKAGE...]' in r and '<' not in r
            for r in result['reasons']),
            'a glob member gives apart asking for --members', repr(result))
        result = check_repository('o/override', gh, template,
                                  cache1, members_override=['pkg_b', 'pkg_a'],
                                  fetch_release=fake_fetch)
        check(result['state'] == 'list' and result['members'] == ['pkg_b', 'pkg_a'],
              'a --members value is passed as given', repr(result))
        check(json.loads((logs / 'v38.log').read_text().splitlines()[-1]) ==
              ['o/override', '--member', 'pkg_b', '--member', 'pkg_a'],
              'the --members value reaches check-settings as given',
              (logs / 'v38.log').read_text())
        result = check_repository('o/manifest-fail', gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and any('HTTP 500' in r for r in result['reasons']),
              'a root Cargo.toml read failing other than with a 404 gives apart', repr(result))

        # Case 9: --from combines without repeats, and a malformed line exits 2.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/a': pin38, 'o/b': pin38}),
            tags={template: {'v38': sha38}},
        )
        from_file = scratch / 'repos.txt'
        from_file.write_text('# a comment\n\no/a\n  # another comment\n o/b \n', encoding='utf-8')
        out_file = scratch / 'approved.json'
        import io
        import contextlib
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(['settings-list', 'o/a', '--from', str(from_file), 'o/b',
                         '--output', str(out_file)], gh=gh, fetch_release=fake_fetch)
        check(code == 0, '--from and positional repositories combine with exit 0',
              f'code {code}: {stderr.getvalue()}')
        approved = json.loads(out_file.read_text(encoding='utf-8'))
        check([entry['repo'] for entry in approved['repositories']] == ['o/a', 'o/b'],
              '--from combines with positional repositories without repeats', repr(approved))
        bad_file = scratch / 'bad.txt'
        bad_file.write_text('not-a-repository\n', encoding='utf-8')
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(['settings-list', '--from', str(bad_file)], gh=gh,
                        fetch_release=fake_fetch)
        check(code == 2 and 'malformed' in stderr.getvalue(),
              'a malformed --from line exits 2', f'code {code}: {stderr.getvalue()}')

        # Case 10: build_list, render_text, the digest line and the no-differences line.
        list_result = {
            'repo': 'o/list', 'tag': 'v38', 'sha': sha38, 'members': [],
            'differences': ['metadata.description: file says \'a\', repository has \'b\''],
            'reasons': [], 'state': 'list'}
        apart_result = {
            'repo': 'o/apart', 'tag': 'v38', 'sha': sha38, 'members': [],
            'differences': [], 'reasons': ['applying does not repair: label x: not in the palette'],
            'state': 'apart'}
        clean_result = {
            'repo': 'o/clean', 'tag': 'v38', 'sha': sha38, 'members': [],
            'differences': [], 'reasons': [], 'state': 'clean'}
        now = datetime.datetime(2026, 12, 30, 11, 30, tzinfo=datetime.timezone.utc)
        document = build_list([list_result, apart_result, clean_result], template, now)
        check([entry['repo'] for entry in document['repositories']] == ['o/list'] and
              [entry['repo'] for entry in document['apart']] == ['o/apart'] and
              'o/clean' not in json.dumps(document),
              'build_list keeps list and apart separate and leaves clean out', repr(document))
        text = render_text(document)
        check(text.startswith(f'<!-- settings-list: {template} -->'),
              'render_text starts with the marker', repr(text))
        check('o/list' in text and 'o/apart' in text and
              list_result['differences'][0] in text and apart_result['reasons'][0] in text,
              'render_text names every repository and difference', repr(text))
        check('Question for calef:' in text, 'render_text prints the question when repositories '
              'is non-empty', repr(text))
        apart_only = build_list([apart_result], template, now)
        check('Question for calef:' not in render_text(apart_only),
              'render_text omits the question when repositories is empty')
        empty = build_list([clean_result], template, now)
        empty_text = render_text(empty)
        check(empty_text.splitlines()[0] == f'<!-- settings-list: {template} -->' and
              'settings-list: no differences in 1 repository(ies)' in empty_text,
              'render_text prints the no-differences line when both are empty', repr(empty_text))
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/a': pin38}),
            tags={template: {'v38': sha38}},
        )
        out_file = scratch / 'digest.json'
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(['settings-list', 'o/a', '--output', str(out_file)], gh=gh,
                        fetch_release=fake_fetch)
        written = out_file.read_bytes()
        want_digest = hashlib.sha256(written).hexdigest()
        check(code == 0 and f'Approved list: sha256 {want_digest}' in stdout.getvalue(),
              'a list that has changed since the approval is refused: the exact differences and '
              'their digest are recorded (the refusal is in partsfoundry/crate-workflows#652)',
              f'code {code}, stdout {stdout.getvalue()!r}')
        check(f'Approved list: sha256 {want_digest}' in
              render_text(document, want_digest),
              'render_text prints the digest line when given a digest')
        check('Approved list: not written; pass --output FILE to write the list the apply '
              'command takes' in render_text(document),
              'render_text prints the no-output line when digest is None')

        # Case 13: Markdown separation and the glob placeholder.
        spaced_digest = 'f' * 64
        spaced = render_text(document, spaced_digest).splitlines()
        for heading in ('Settings to approve (1):', 'Apart, do not apply yet (1):'):
            idx = spaced.index(heading)
            check(idx > 0 and spaced[idx - 1] == '',
                  f'an empty line stands before the heading {heading!r}', repr(spaced))
            check(idx + 1 < len(spaced) and spaced[idx + 1] == '',
                  f'an empty line stands after the heading {heading!r}', repr(spaced))
        question_index = next(
            i for i, line in enumerate(spaced) if line.startswith('Question for calef:'))
        check(question_index > 0 and spaced[question_index - 1] == '',
              'an empty line stands before the question', repr(spaced))
        approved_index = next(
            i for i, line in enumerate(spaced) if line.startswith('Approved list: sha256 '))
        check(approved_index > 0 and spaced[approved_index - 1] == '',
              'an empty line stands before the digest line', repr(spaced))

        # Case 14: the report count, competing pins and a later page of jobs.
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/mismatch': pin38}),
            tags={template: {'v38': sha38}},
        )
        result = check_repository('o/mismatch', gh, template, cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and any(
            'reported 2' in r and '1 were read' in r for r in result['reasons']),
            'a header that says 2 with one difference below it gives apart', repr(result))
        gh = FakeGitHub(
            workflow_files={
                'o/twopins': [('weekly.yml', weekly_text(pin38)),
                              ('other.yml', weekly_text(pin41))],
            },
            tags={template: {'v38': sha38, 'v41': sha41}},
        )
        result = check_repository('o/twopins', gh, template, cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and sha38 in result['reasons'][0] and
              sha41 in result['reasons'][0],
              'two weekly.yml calls with different SHAs give apart', repr(result))

        def page_run(command, **kwargs):
            path = command[-1]
            if path == 'repos/o/page/actions/workflows?per_page=100':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'workflows': [{'id': 1, 'name': 'check',
                                    'path': '.github/workflows/check.yml'}]})})()
            if path == ('repos/o/page/actions/workflows/1/runs?branch=main&status=completed'
                        '&per_page=100'):
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'workflow_runs': [{'id': 44, 'event': 'push',
                                        'head_repository': {'full_name': 'o/page'}}]})})()
            if path == 'repos/o/page/actions/runs/44/jobs?per_page=100&page=1':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'total_count': 101, 'jobs': [
                        {'name': f'other {i}', 'conclusion': 'success'}
                        for i in range(100)]})})()
            if path == 'repos/o/page/actions/runs/44/jobs?per_page=100&page=2':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'total_count': 101, 'jobs': [
                        {'name': 'check / fmt', 'conclusion': 'success'}]})})()
            return type('R', (), {'returncode': 1, 'stdout': '',
                                  'stderr': f'gh: unexpected {path}'})()

        jobs, reason = GitHub(run=page_run).last_run_jobs('o/page', 'main', 'check')
        check(jobs is not None and reason is None and
              any(job['name'] == 'check / fmt' for job in jobs),
              'a run with more than 100 jobs whose wanted job is on page 2 finds it',
              repr((jobs, reason)))

        # Case 15: descriptions are decided first.
        check(unrepairable(
            "metadata.description: file says 'Recovers unreadable sectors', repository has 'Old'")
            is None, 'a description that holds an unreadable word stays repairable')
        check(unrepairable(
            "metadata.description: description of r names nife; ...: 'This nife repository has "
            "drivers'") is not None,
            'a refused description that holds repository has is not repairable')

        # Case 11: the real GitHub with a fake run skips fork and pull request runs.
        def fake_run(command, **kwargs):
            path = command[-1]
            if path.startswith('gh'):
                path = command[-1]
            if path == f'repos/o/fork/actions/workflows?per_page=100':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'workflows': [{'id': 1, 'name': 'check',
                                    'path': '.github/workflows/check.yml'}]})})()
            if path == ('repos/o/fork/actions/workflows/1/runs?branch=main&status=completed'
                        '&per_page=100'):
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'workflow_runs': [
                        {'id': 11, 'event': 'pull_request',
                         'head_repository': {'full_name': 'fork/r'}},
                        {'id': 22, 'event': 'push',
                         'head_repository': {'full_name': 'o/fork'}},
                    ]})})()
            if path == 'repos/o/fork/actions/runs/22/jobs?per_page=100&page=1':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'total_count': 1, 'jobs': [
                        {'name': 'check / other', 'conclusion': 'success'}]})})()
            if path == 'repos/o/fork/actions/runs/11/jobs?per_page=100&page=1':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'total_count': 1, 'jobs': [
                        {'name': 'check / fmt', 'conclusion': 'success'}]})})()
            if path == f'repos/o/fork/actions/workflows?per_page=100':
                pass
            if path == f'repos/{template}/git/matching-refs/tags/v?per_page=100':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    [[{'ref': 'refs/tags/v38', 'object': {'sha': sha38}}]])})()
            if path == 'repos/o/fork':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    {'default_branch': 'main'})})()
            if path == 'repos/o/fork/contents/.github/workflows?ref=main':
                return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                    [{'name': 'weekly.yml', 'type': 'file'}])})()
            if path == 'repos/o/fork/contents/.github/workflows/weekly.yml?ref=main':
                return type('R', (), {'returncode': 0, 'stderr': '',
                                      'stdout': weekly_text(pin38)})()
            if path == 'repos/o/fork/contents/Cargo.toml':
                return type('R', (), {'returncode': 1, 'stdout': '',
                                      'stderr': 'gh: Not Found (HTTP 404)'})()
            if path == 'repos/o/fork/contents/.github/repository-settings.toml':
                return type('R', (), {'returncode': 0, 'stderr': '',
                                      'stdout': 'profile = "published-crate"\n'})()
            return type('R', (), {'returncode': 1, 'stdout': '',
                                  'stderr': f'gh: unexpected {path}'})()

        real_gh = GitHub(run=fake_run)
        result = check_repository('o/fork', real_gh, template,
                                  cache1, fetch_release=fake_fetch)
        check(result['state'] == 'apart' and any('check / fmt' in r and 'check' in r
                                                 for r in result['reasons']),
              'a newer fork pull_request run above a push run does not count', repr(result))

        def run_answers(runs):
            def runner(command, **kwargs):
                path = command[-1]
                if path == f'repos/o/pr/actions/workflows?per_page=100':
                    return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                        {'workflows': [{'id': 1, 'name': 'check',
                                        'path': '.github/workflows/check.yml'}]})})()
                if path == ('repos/o/pr/actions/workflows/1/runs?branch=main&status=completed'
                            '&per_page=100'):
                    return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                        {'workflow_runs': runs})})()
                if path == 'repos/o/pr/actions/runs/22/jobs?per_page=100&page=1':
                    return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': json.dumps(
                        {'total_count': 1, 'jobs': [
                            {'name': 'check / other', 'conclusion': 'success'}]})})()
                return type('R', (), {'returncode': 1, 'stderr': f'gh: unexpected {path}',
                                      'stdout': ''})()
            return runner

        # A newer pull_request run of the repository itself is skipped too.
        own_pr = run_answers([
            {'id': 33, 'event': 'pull_request',
             'head_repository': {'full_name': 'o/pr'}},
            {'id': 22, 'event': 'push', 'head_repository': {'full_name': 'o/pr'}},
        ])
        jobs, reason = GitHub(run=own_pr).last_run_jobs('o/pr', 'main', 'check')
        check(jobs == [{'name': 'check / other', 'conclusion': 'success'}] and reason is None,
              'a newer pull_request run of the repository itself is skipped', repr((jobs, reason)))
        no_count = run_answers([
            {'id': 33, 'event': 'pull_request',
             'head_repository': {'full_name': 'o/pr'}},
        ])
        jobs, reason = GitHub(run=no_count).last_run_jobs('o/pr', 'main', 'check')
        check(jobs is None and 'check' in reason and 'main' in reason,
              'with no run that counts, the result names the workflow and branch',
              repr((jobs, reason)))

        # Case 12: the Linux guard runs first, also before --selftest.
        fake_bin = scratch / 'bin'
        fake_bin.mkdir()
        uname = fake_bin / 'uname'
        uname.write_text('#!/bin/sh\necho Darwin\n', encoding='utf-8')
        uname.chmod(0o755)
        env = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ['PATH'])
        guard_run = subprocess.run([str(ROOT / 'script' / 'settings-list'), '--selftest'],
                                   capture_output=True, text=True, env=env)
        check(guard_run.returncode == 1 and 'requires_linux:' in guard_run.stderr,
              'script/settings-list --selftest exits 1 with requires_linux on a non-Linux host',
              f'code {guard_run.returncode}, stderr {guard_run.stderr!r}')

        # Case 16: an unused --members exits 2 before any GitHub read, and progress is printed.
        reads = []

        class NoRead:
            def __getattr__(self, name):
                reads.append(name)
                raise ApiError('no GitHub read expected')

        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(['settings-list', 'o/a', '--members', 'o/misspelled=pkg'],
                        gh=NoRead(), fetch_release=fake_fetch)
        check(code == 2 and 'o/misspelled' in stderr.getvalue() and not reads,
              'a --members name that is not a named repository exits 2 with no GitHub read',
              f'code {code}, reads {reads!r}, stderr {stderr.getvalue()!r}')
        gh = FakeGitHub(
            workflow_files=workflow_map({'o/a': pin38, 'o/b': pin38}),
            tags={template: {'v38': sha38}},
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(['settings-list', 'o/a', 'o/b'], gh=gh, fetch_release=fake_fetch)
        progress = [line for line in stderr.getvalue().splitlines()
                    if line.startswith('settings-list: checking ')]
        check(code == 0 and len(progress) == 2 and
              any('o/a' in line for line in progress) and
              any('o/b' in line for line in progress),
              'each named repository gets a line on standard error',
              f'code {code}, stderr {stderr.getvalue()!r}')

        # Case 19: dispatch runs gh workflow run and raises ApiError on a nonzero exit.
        seen = []

        def dispatch_ok(command, **kwargs):
            seen.append(command)
            return type('R', (), {'returncode': 0, 'stderr': '', 'stdout': ''})()

        check(GitHub(run=dispatch_ok).dispatch('o/r', 'weekly.yml') is None and
              seen == [['gh', 'workflow', 'run', 'weekly.yml', '--repo', 'o/r']],
              'GitHub.dispatch runs gh workflow run with the file and repository',
              repr(seen))

        def dispatch_fail(command, **kwargs):
            return type('R', (), {'returncode': 1, 'stderr': 'HTTP 422\n', 'stdout': ''})()

        try:
            GitHub(run=dispatch_fail).dispatch('o/r', 'weekly.yml')
            check(False, 'GitHub.dispatch raises ApiError on a nonzero exit',
                  'no ApiError was raised')
        except ApiError as e:
            check('HTTP 422' in str(e),
                  'GitHub.dispatch raises ApiError on a nonzero exit', str(e))

    print('settings_list selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
