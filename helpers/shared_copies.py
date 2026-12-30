#!/usr/bin/env python3
"""Check or sync the shared copies a template release carries into a crate repository.

    python3 shared_copies.py check --repo DIR --template DIR
    python3 shared_copies.py sync --repo DIR --template DIR [--notes FILE]
    python3 shared_copies.py bump-plan --repository OWNER/REPO --pull-request N --template-repo OWNER/REPO --head SHA [--github-output FILE]
    python3 shared_copies.py --selftest

The template manifest `shared-copies.toml` names whole files copied from `scaffold/`, the text of a
page before a separator line (`before`), and listed Markdown sections. `check` reports each
difference or missing item and exits 1, or exits 0 when every copy matches. `sync` rewrites the
shared copies and leaves repository-owned text alone; it exits 0 even when nothing changed.
`bump-plan` (provisional name) reads a Dependabot template bump and prints the release only for a
clean pin bump, so that the arm workflow's sync job pushes nothing for another pull request.

`<repo>/.github/shared-copy-exceptions` is optional. A line `<key> # <reason>` keeps a shared copy
different, where `<key>` is a path, or `<path>:<heading>` for a section. A malformed line, a missing
reason, a duplicate key or a key outside the manifest is a finding at its line and number: `check`
exits 1, and `sync` exits 2 without writing anything. An exception that suppresses no difference is
a stale finding.

Exit 2 also covers bad usage, an unreadable manifest or template, an unknown manifest key, a
manifest path absent from `scaffold/`, a missing template section, and a `before` page whose
repository copy has no separator line.

Name: provisional, from the shared-copies lane (2026-12-26).
"""

import base64
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
from pathlib import Path


class ManifestError(Exception):
    """A manifest or template fault that exits 2."""


class PlanError(Exception):
    """A bump plan that cannot be read or is not a clean template pin bump (name provisional)."""


class ApiError(Exception):
    """A gh api call failed (name provisional)."""


class ExceptionError(Exception):
    """An exceptions-file fault; its lines become findings or refusals."""

    def __init__(self, messages):
        super().__init__('; '.join(messages))
        self.messages = messages


class Unreadable(Exception):
    """A repository file that could not be read; its message is the finding or refusal."""


def read_text(path):
    with open(path, encoding='utf-8', newline='') as handle:
        return handle.read()


def repo_read_bytes(path, target):
    try:
        return target.read_bytes()
    except (OSError, UnicodeDecodeError) as error:
        raise Unreadable(f'shared-copies: {path}: unreadable: {error}')


def repo_read_text(path, target):
    try:
        return read_text(target)
    except (OSError, UnicodeDecodeError) as error:
        raise Unreadable(f'shared-copies: {path}: unreadable: {error}')


def template_read_bytes(path, source):
    try:
        return source.read_bytes()
    except (OSError, UnicodeDecodeError) as error:
        raise ManifestError(f'shared-copies: scaffold/{path}: {error}')


def template_read_text(path, source):
    try:
        return read_text(source)
    except (OSError, UnicodeDecodeError) as error:
        raise ManifestError(f'shared-copies: scaffold/{path}: {error}')


def write_text(path, text):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, 'w', encoding='utf-8', newline='') as handle:
        handle.write(text)


def parse_manifest(text, name='shared-copies.toml'):
    """The manifest's structure from `text`, with no scaffold check (name provisional)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ManifestError(f'shared-copies: {name}: {error}')

    unknown = sorted(set(data) - {'files', 'parts'})
    if unknown:
        raise ManifestError(f'shared-copies: {name}: unknown key {unknown[0]!r}')

    files = data.get('files', [])
    if not isinstance(files, list) or not all(isinstance(item, str) and item for item in files):
        raise ManifestError(f'shared-copies: {name}: files must be a list of paths')
    if len(files) != len(set(files)):
        raise ManifestError(f'shared-copies: {name}: a file is listed twice')
    for path in files:
        _check_relative(path, name)

    parts = data.get('parts', {})
    if not isinstance(parts, dict):
        raise ManifestError(f'shared-copies: {name}: parts must be a table')

    normalized_parts = {}
    for path, spec in parts.items():
        _check_relative(path, name)
        if path in files:
            raise ManifestError(f'shared-copies: {name}: {path} is in both files and parts')
        if not isinstance(spec, dict):
            raise ManifestError(f'shared-copies: {name}: parts.{path!r} must be a table')
        unknown_part = sorted(set(spec) - {'before', 'sections'})
        if unknown_part:
            raise ManifestError(f'shared-copies: {name}: parts.{path!r} has unknown key {unknown_part[0]!r}')
        if ('before' in spec) == ('sections' in spec):
            raise ManifestError(f'shared-copies: {name}: parts.{path!r} needs exactly one of before or sections')
        if 'before' in spec:
            pattern = spec['before']
            if not isinstance(pattern, str) or not pattern:
                raise ManifestError(f'shared-copies: {name}: parts.{path!r}.before must be a regex')
            try:
                regex = re.compile(pattern)
            except re.error as error:
                raise ManifestError(f'shared-copies: {name}: parts.{path!r}.before: {error}')
            normalized_parts[path] = ('before', regex, pattern)
        else:
            sections = spec['sections']
            if not isinstance(sections, list) or not sections or not all(
                    isinstance(item, str) and item for item in sections):
                raise ManifestError(f'shared-copies: {name}: parts.{path!r}.sections must be a list of headings')
            normalized_parts[path] = ('sections', tuple(sections))

    return {'files': tuple(files), 'parts': normalized_parts}


def load_manifest(template):
    root = Path(template)
    manifest_path = root / 'shared-copies.toml'
    try:
        text = read_text(manifest_path)
    except FileNotFoundError:
        raise ManifestError(f'shared-copies: {manifest_path}: missing')
    except (OSError, UnicodeDecodeError) as error:
        raise ManifestError(f'shared-copies: {manifest_path}: {error}')
    manifest = parse_manifest(text, str(manifest_path))

    for path in manifest['files']:
        source = root / 'scaffold' / path
        if not source.is_file():
            raise ManifestError(f'shared-copies: {manifest_path}: scaffold/{path} is missing')
        try:
            source.read_bytes()
        except (OSError, UnicodeDecodeError) as error:
            raise ManifestError(f'shared-copies: {manifest_path}: scaffold/{path}: {error}')

    for path, part in manifest['parts'].items():
        page_path = root / 'scaffold' / path
        if not page_path.is_file():
            raise ManifestError(f'shared-copies: {manifest_path}: scaffold/{path} is missing')
        try:
            page_text = read_text(page_path)
        except (OSError, UnicodeDecodeError) as error:
            raise ManifestError(f'shared-copies: {manifest_path}: scaffold/{path}: {error}')
        if part[0] == 'before':
            if split_before(page_text, part[1]) is None:
                raise ManifestError(
                    f'shared-copies: {manifest_path}: scaffold/{path} has no line matching {part[2]!r}')
        else:
            lines = page_text.splitlines(keepends=True)
            for heading in part[1]:
                if section_span(lines, heading) is None:
                    raise ManifestError(
                        f'shared-copies: {manifest_path}: scaffold/{path} has no section {heading!r}')

    return manifest


def _check_relative(path, manifest_path):
    pure = Path(path)
    if pure.is_absolute() or '..' in pure.parts or path.startswith('/'):
        raise ManifestError(f'shared-copies: {manifest_path}: {path} is not relative to the repository root')


def split_before(text, regex):
    """(prefix, tail) at the first line matching `regex`, or None when no line matches."""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if regex.search(line.rstrip('\r\n')):
            return ''.join(lines[:index]), ''.join(lines[index:])
    return None


def section_span(lines, heading):
    """(start, end) of the exact heading line through before the next heading, or None."""
    for index, line in enumerate(lines):
        if line.rstrip('\r\n') == heading:
            end = len(lines)
            for later in range(index + 1, len(lines)):
                if re.match(r'^#{1,6} ', lines[later]):
                    end = later
                    break
            return index, end
    return None


def _drop_trailing_blank_lines(lines):
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    return lines[:end]


def parse_exceptions_text(text, path, manifest):
    """(entries, errors) of an exceptions file's body (name provisional)."""
    valid = set(manifest['files']) | set(manifest['parts'])
    for page, part in manifest['parts'].items():
        if part[0] == 'sections':
            valid |= {f'{page}:{heading}' for heading in part[1]}

    entries, errors = {}, []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        where = f'{path}:{number}'
        if ' # ' not in line:
            errors.append(f'shared-copies: {where}: malformed exception, want <key> # <reason>')
            continue
        key, reason = line.split(' # ', 1)
        key = key.strip()
        reason = reason.strip()
        if not key:
            errors.append(f'shared-copies: {where}: malformed exception, no key')
            continue
        if not reason:
            errors.append(f'shared-copies: {where}: exception {key} has no reason')
            continue
        if key in entries:
            errors.append(f'shared-copies: {where}: duplicate exception for {key}')
            continue
        if key not in valid:
            errors.append(f'shared-copies: {where}: exception {key} names no path or section in the manifest')
            continue
        entries[key] = reason
    return entries, errors


def parse_exceptions(repo, manifest):
    path = Path(repo) / '.github' / 'shared-copy-exceptions'
    if not path.is_file():
        return {}, []
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError) as error:
        raise ExceptionError([f'shared-copies: {path}: unreadable: {error}'])
    return parse_exceptions_text(text, str(path), manifest)


def check(repo, template):
    """(exit code, findings): 0 clean, 1 findings, 2 a manifest or template fault."""
    try:
        manifest = load_manifest(template)
    except ManifestError as error:
        return 2, [str(error)]
    try:
        exceptions, errors = parse_exceptions(repo, manifest)
    except ExceptionError as error:
        return 1, error.messages
    if errors:
        return 1, errors

    repo_root = Path(repo)
    template_root = Path(template)
    findings, used = [], set()

    for path in manifest['files']:
        source = template_root / 'scaffold' / path
        try:
            source_bytes = template_read_bytes(path, source)
        except ManifestError as error:
            return 2, [str(error)]
        target = repo_root / path
        if target.is_file():
            try:
                repo_bytes = repo_read_bytes(path, target)
            except Unreadable as error:
                findings.append(str(error))
                if path in exceptions:
                    used.add(path)
                continue
            same = repo_bytes == source_bytes and (
                os.stat(target).st_mode & 0o111) == (os.stat(source).st_mode & 0o111)
        else:
            same = False
        if same:
            continue
        if path in exceptions:
            used.add(path)
        else:
            findings.append(f'shared-copies: {path}: differs from the release this repository pins')

    for path, part in manifest['parts'].items():
        source = template_root / 'scaffold' / path
        if part[0] == 'before':
            try:
                source_text = template_read_text(path, source)
            except ManifestError as error:
                return 2, [str(error)]
            template_split = split_before(source_text, part[1])
            if template_split is None:
                return 2, [f'shared-copies: {path}: template has no separator line']
            template_prefix = template_split[0]
            target = repo_root / path
            if not target.is_file():
                findings.append(f'shared-copies: {path}: missing')
                if path in exceptions:
                    used.add(path)
                continue
            try:
                repo_text = repo_read_text(path, target)
            except Unreadable as error:
                findings.append(str(error))
                if path in exceptions:
                    used.add(path)
                continue
            repo_split = split_before(repo_text, part[1])
            if repo_split is None:
                findings.append(f'shared-copies: {path}: no line matching {part[2]}')
                if path in exceptions:
                    used.add(path)
                continue
            if repo_split[0] != template_prefix:
                if path in exceptions:
                    used.add(path)
                else:
                    findings.append(f'shared-copies: {path}: differs from the release this repository pins')
        else:
            try:
                source_text = template_read_text(path, source)
            except ManifestError as error:
                return 2, [str(error)]
            template_lines = source_text.splitlines(keepends=True)
            target = repo_root / path
            if target.is_file():
                try:
                    repo_text = repo_read_text(path, target)
                except Unreadable as error:
                    findings.append(str(error))
                    used.update(key for key in exceptions
                                if key == path or key.startswith(path + ':'))
                    continue
            else:
                repo_text = ''
            repo_lines = repo_text.splitlines(keepends=True)
            page_differs = False
            for heading in part[1]:
                start, end = section_span(template_lines, heading)
                template_section = ''.join(_drop_trailing_blank_lines(template_lines[start:end]))
                span = section_span(repo_lines, heading)
                key = f'{path}:{heading}'
                if span is None:
                    page_differs = True
                    if key in exceptions:
                        used.add(key)
                    elif path not in exceptions:
                        findings.append(f'shared-copies: {key}: missing')
                else:
                    repo_section = ''.join(_drop_trailing_blank_lines(repo_lines[span[0]:span[1]]))
                    if repo_section != template_section:
                        page_differs = True
                        if key in exceptions:
                            used.add(key)
                        elif path not in exceptions:
                            findings.append(f'shared-copies: {key}: differs from the release this repository pins')
            if page_differs and path in exceptions:
                used.add(path)

    for key in exceptions:
        if key not in used:
            findings.append(f'shared-copies: {key}: stale exception')
    return (1 if findings else 0), findings


def synced_path(manifest, path, old_bytes, template_bytes, exceptions=()):
    """(new_bytes, changed, error): the bytes sync writes for manifest path, given the
    repository's old_bytes (None when missing) and the template's template_bytes; changed is the
    note keys sync records; error is a string when sync refuses. Pure: reads no file (name
    provisional)."""
    exceptions = set(exceptions)
    if path in manifest['files']:
        if path in exceptions:
            return old_bytes, [], None
        return template_bytes, ([] if old_bytes == template_bytes else [path]), None
    part = manifest['parts'].get(path)
    if part is None:
        return None, [], f'shared-copies: {path}: not in the manifest'
    if part[0] == 'before':
        if path in exceptions:
            return old_bytes, [], None
        try:
            template_text = template_bytes.decode('utf-8')
        except UnicodeDecodeError as error:
            return None, [], f'shared-copies: {path}: {error}'
        template_split = split_before(template_text, part[1])
        if template_split is None:
            return None, [], f'shared-copies: {path}: template has no separator line'
        template_prefix = template_split[0]
        if old_bytes is None:
            return template_bytes, [path], None
        try:
            old_text = old_bytes.decode('utf-8')
        except UnicodeDecodeError as error:
            return None, [], f'shared-copies: {path}: unreadable: {error}'
        old_split = split_before(old_text, part[1])
        if old_split is None:
            return None, [], f'shared-copies: {path}: no line matching {part[2]}'
        new_text = template_prefix + old_split[1]
        return new_text.encode('utf-8'), ([path] if new_text != old_text else []), None
    if path in exceptions:
        return old_bytes, [], None
    try:
        template_text = template_bytes.decode('utf-8')
    except UnicodeDecodeError as error:
        return None, [], f'shared-copies: {path}: {error}'
    if old_bytes is None:
        old_text = ''
    else:
        try:
            old_text = old_bytes.decode('utf-8')
        except UnicodeDecodeError as error:
            return None, [], f'shared-copies: {path}: unreadable: {error}'
    template_lines = template_text.splitlines(keepends=True)
    text = old_text
    changed = []
    for heading in part[1]:
        key = f'{path}:{heading}'
        if key in exceptions:
            continue
        span = section_span(template_lines, heading)
        if span is None:
            return None, [], f'shared-copies: {path}: template has no section {heading}'
        template_section = ''.join(_drop_trailing_blank_lines(template_lines[span[0]:span[1]]))
        before = text
        lines = text.splitlines(keepends=True)
        old_span = section_span(lines, heading)
        if old_span is None:
            if text:
                if not text.endswith('\n'):
                    text += '\n'
                text += '\n' + template_section
            else:
                text = template_section
        else:
            section_lines = lines[old_span[0]:old_span[1]]
            trimmed = _drop_trailing_blank_lines(section_lines)
            trailing = section_lines[len(trimmed):]
            text = (''.join(lines[:old_span[0]]) + template_section
                    + ''.join(trailing) + ''.join(lines[old_span[1]:]))
        if text != before:
            changed.append(key)
    return text.encode('utf-8'), changed, None


def _whole_file_plan(manifest, path, source, target, exceptions, notes):
    if path in exceptions:
        notes.append(f'kept {path}')
        return None
    source_bytes = template_read_bytes(path, source)
    exists = target.is_file()
    old_bytes = repo_read_bytes(path, target) if exists else None
    new_bytes, _changed, error = synced_path(manifest, path, old_bytes, source_bytes, exceptions)
    if error is not None:
        raise ManifestError(error)
    source_exec = os.stat(source).st_mode & 0o111
    old_exec = (os.stat(target).st_mode & 0o111) if exists else None
    if exists and new_bytes == old_bytes and source_exec == old_exec:
        return None
    notes.append(f'wrote {path}')
    mode = os.stat(source).st_mode & 0o777
    return ('bytes', target, new_bytes, mode)


def _sync_parts(repo_root, template_root, manifest, exceptions, notes):
    operations, errors = [], []
    for path, part in manifest['parts'].items():
        source = template_root / 'scaffold' / path
        target = repo_root / path
        if path in exceptions:
            notes.append(f'kept {path}')
            continue
        source_bytes = template_read_bytes(path, source)
        if part[0] == 'before':
            if not target.is_file():
                new_bytes, _changed, error = synced_path(manifest, path, None, source_bytes,
                                                         exceptions)
                if error is not None:
                    errors.append(error)
                    continue
                notes.append(f'synced {path}')
                operations.append(('copy', target, source))
                continue
            old_bytes = repo_read_bytes(path, target)
            new_bytes, _changed, error = synced_path(manifest, path, old_bytes, source_bytes,
                                                     exceptions)
            if error is not None:
                errors.append(error)
                continue
            if new_bytes != old_bytes:
                notes.append(f'synced {path}')
                operations.append(('replace', target, new_bytes))
        else:
            for heading in part[1]:
                key = f'{path}:{heading}'
                if key in exceptions:
                    notes.append(f'kept {key}')
            exists = target.is_file()
            old_bytes = repo_read_bytes(path, target) if exists else None
            new_bytes, changed, error = synced_path(manifest, path, old_bytes, source_bytes,
                                                    exceptions)
            if error is not None:
                errors.append(error)
                continue
            for key in changed:
                notes.append(f'synced {key}')
            if new_bytes != old_bytes and (exists or new_bytes != b''):
                operations.append(('replace', target, new_bytes))
    return operations, errors


def _symlink_in_repo(repo_root, path):
    current = repo_root
    for part in Path(path).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def sync(repo, template, notes_path=None):
    """(exit code, errors). Writes nothing when code is 2."""
    try:
        manifest = load_manifest(template)
    except ManifestError as error:
        return 2, [str(error)]
    try:
        exceptions, errors = parse_exceptions(repo, manifest)
    except ExceptionError as error:
        return 2, error.messages
    if errors:
        return 2, errors

    repo_root = Path(repo)
    template_root = Path(template)
    for path in list(manifest['files']) + list(manifest['parts']):
        if _symlink_in_repo(repo_root, path):
            return 2, [f'shared-copies: {path}: is a symbolic link']
    notes = []
    operations = []
    for path in manifest['files']:
        source = template_root / 'scaffold' / path
        target = repo_root / path
        try:
            plan = _whole_file_plan(manifest, path, source, target, exceptions, notes)
        except (ManifestError, Unreadable) as error:
            return 2, [str(error)]
        if plan is not None:
            operations.append(plan)
    try:
        part_ops, part_errors = _sync_parts(repo_root, template_root, manifest, exceptions, notes)
    except (ManifestError, Unreadable) as error:
        return 2, [str(error)]
    if part_errors:
        return 2, part_errors
    operations.extend(part_ops)

    for operation in operations:
        kind, target, payload = operation[0], operation[1], operation[2]
        if kind == 'bytes':
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            os.chmod(target, operation[3])
        elif kind == 'copy':
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(payload, target)
            os.chmod(target, os.stat(payload).st_mode & 0o777)
        elif kind == 'replace':
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
    if notes_path is not None:
        notes_file = Path(notes_path)
        notes_file.parent.mkdir(parents=True, exist_ok=True)
        notes_file.write_text(''.join(line + '\n' for line in notes), encoding='utf-8')
    return 0, []


def TEMPLATE_PIN_LINE(template_repository):
    """The regex for a template pin line, from its prefix through its line ending (name provisional)."""
    return re.compile(
        r'^([ \t]*(?:-[ \t]+)?uses:[ \t]*)('
        + re.escape(template_repository)
        + r'/\.github/workflows/[^@\s]+@[0-9a-f]{40} # v[0-9]+)(\r?\n)?$')


def parse_template_pin(value, template_repository):
    """(workflow_file, sha, tag) for a template pin value, or None (name provisional)."""
    match = re.fullmatch(
        re.escape(template_repository)
        + r'/\.github/workflows/([^@\s]+)@([0-9a-f]{40}) # (v[0-9]+)', value)
    if not match:
        return None
    return match.group(1), match.group(2), match.group(3)


def template_pins(text, template_repository):
    """Every (value, workflow_file, sha, tag) on a template pin line (name provisional)."""
    pattern = TEMPLATE_PIN_LINE(template_repository)
    found = []
    for line in text.splitlines(keepends=True):
        match = pattern.match(line)
        if not match:
            continue
        parsed = parse_template_pin(match.group(2), template_repository)
        if parsed is not None:
            found.append((match.group(2), *parsed))
    return found


def pin_line_changed(old, new, template_repository):
    """[] for equal texts, the changed (old_value, new_value) pairs when only pin lines changed,
    else None (name provisional)."""
    if old == new:
        return []
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    if len(old_lines) != len(new_lines):
        return None
    pattern = TEMPLATE_PIN_LINE(template_repository)
    pairs = []
    for old_line, new_line in zip(old_lines, new_lines):
        if old_line == new_line:
            continue
        old_match = pattern.match(old_line)
        new_match = pattern.match(new_line)
        if old_match is None or new_match is None:
            return None
        if (old_match.group(1) != new_match.group(1)
                or old_match.group(3) != new_match.group(3)
                or old_match.group(2) == new_match.group(2)):
            return None
        old_value, new_value = old_match.group(2), new_match.group(2)
        old_parsed = parse_template_pin(old_value, template_repository)
        new_parsed = parse_template_pin(new_value, template_repository)
        if old_parsed is None or new_parsed is None or old_parsed[0] != new_parsed[0]:
            return None
        pairs.append((old_value, new_value))
    return pairs


def template_pin_moved(old, new, template_repository):
    """True when the multiset of template pin values differs between old and new (name provisional)."""
    old_values = collections.Counter(value for value, *_ in template_pins(old, template_repository))
    new_values = collections.Counter(value for value, *_ in template_pins(new, template_repository))
    return old_values != new_values


def gh_api(method, path, body=None, missing_ok=False):
    """One `gh api` call, its parsed JSON answer, or ApiError with its first line (name provisional)."""
    cmd = ['gh', 'api', '-X', method, path]
    if body is not None:
        cmd += ['--input', '-']
    try:
        done = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                              capture_output=True, text=True, check=False)
    except OSError as error:
        raise ApiError(f'gh did not start: {error}') from error
    if done.returncode != 0:
        output = (done.stderr or '') + (done.stdout or '')
        if missing_ok and 'HTTP 404' in output:
            return None
        lines = (done.stderr or done.stdout or 'no output').strip().splitlines() or ['no output']
        raise ApiError(f'{method} {path}: {lines[0]}')
    return json.loads(done.stdout) if done.stdout.strip() else None


def _contents_text(api, repository, path, ref):
    quoted = urllib.parse.quote(path)
    answer = api('GET', f'repos/{repository}/contents/{quoted}?ref={ref}', missing_ok=True)
    if answer is None:
        return ''
    if (not isinstance(answer, dict) or answer.get('encoding') != 'base64'
            or not isinstance(answer.get('content'), str)):
        raise PlanError(f'repos/{repository}/contents/{path}?ref={ref}: unexpected answer shape')
    try:
        return base64.b64decode(answer['content']).decode('utf-8')
    except (ValueError, UnicodeDecodeError) as error:
        raise PlanError(f'repos/{repository}/contents/{path}?ref={ref}: {error}') from None


def bump_plan(repository, number, template_repository, head, api=gh_api):
    """The release a clean template pin bump names, or None (name provisional)."""
    pull = api('GET', f'repos/{repository}/pulls/{number}')
    if not isinstance(pull, dict):
        raise PlanError(f'repos/{repository}/pulls/{number}: unexpected answer shape')
    user = pull.get('user')
    head_info = pull.get('head')
    base_info = pull.get('base')
    if not isinstance(user, dict) or not isinstance(user.get('login'), str):
        raise PlanError(f'repos/{repository}/pulls/{number}: unexpected answer shape')
    if not isinstance(head_info, dict) or not isinstance(head_info.get('sha'), str):
        raise PlanError(f'repos/{repository}/pulls/{number}: unexpected answer shape')
    head_repo = head_info.get('repo')
    if not isinstance(head_repo, dict) or not isinstance(head_repo.get('full_name'), str):
        raise PlanError(f'repos/{repository}/pulls/{number}: unexpected answer shape')
    if not isinstance(base_info, dict) or not isinstance(base_info.get('sha'), str):
        raise PlanError(f'repos/{repository}/pulls/{number}: unexpected answer shape')
    if user['login'] != 'dependabot[bot]' or head_repo['full_name'] != repository:
        return None
    if head_info['sha'] != head:
        print('shared-copies: not synced: the head moved', file=sys.stderr)
        return None
    head_sha = head_info['sha']
    base_sha = base_info['sha']

    compare = api('GET', f'repos/{repository}/compare/{base_sha}...{head_sha}')
    if (not isinstance(compare, dict) or not isinstance(compare.get('merge_base_commit'), dict)
            or not isinstance(compare['merge_base_commit'].get('sha'), str)):
        raise PlanError(f'repos/{repository}/compare: unexpected answer shape')
    merge_base_sha = compare['merge_base_commit']['sha']

    changed = []
    page = 1
    while True:
        entries = api('GET', f'repos/{repository}/pulls/{number}/files?per_page=100&page={page}')
        if not isinstance(entries, list):
            raise PlanError(f'repos/{repository}/pulls/{number}/files: unexpected answer shape')
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get('filename'), str):
                raise PlanError(f'repos/{repository}/pulls/{number}/files: unexpected answer shape')
            changed.append(item['filename'])
        if len(entries) < 100:
            break
        page += 1

    not_clean = []
    workflow_files = []
    for filename in changed:
        if re.fullmatch(r'\.github/workflows/[^/]+\.yml', filename):
            workflow_files.append(filename)
        else:
            not_clean.append(f'a changed file is not .github/workflows/*.yml: {filename}')

    moved_pins = []
    any_pin_moved = False
    for path in workflow_files:
        old_text = _contents_text(api, repository, path, merge_base_sha)
        new_text = _contents_text(api, repository, path, head_sha)
        pairs = pin_line_changed(old_text, new_text, template_repository)
        if pairs is None:
            not_clean.append(f'a changed workflow changed more than a template pin line: {path}')
        else:
            moved_pins.extend(pairs)
        if template_pin_moved(old_text, new_text, template_repository):
            any_pin_moved = True

    parsed_moved = []
    new_shas = set()
    tags = set()
    old_shas = set()
    for old_value, new_value in moved_pins:
        old_parsed = parse_template_pin(old_value, template_repository)
        new_parsed = parse_template_pin(new_value, template_repository)
        if old_parsed is None or new_parsed is None:
            raise PlanError('a moved pin is not a template pin line')
        parsed_moved.append((old_value, new_value))
        old_shas.add(old_parsed[1])
        new_shas.add(new_parsed[1])
        tags.add(new_parsed[2])

    callers = api('GET', f'repos/{repository}/contents/.github/workflows?ref={head_sha}')
    if not isinstance(callers, list):
        raise PlanError(f'repos/{repository}/contents/.github/workflows: unexpected answer shape')
    caller_shas = set()
    for entry in callers:
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
            raise PlanError(f'repos/{repository}/contents/.github/workflows: unexpected answer shape')
        if entry.get('type') != 'file':
            continue
        name = entry['name']
        if not (name.endswith('.yml') or name.endswith('.yaml')):
            continue
        text = _contents_text(api, repository, f'.github/workflows/{name}', head_sha)
        for _value, _workflow, sha, _tag in template_pins(text, template_repository):
            caller_shas.add(sha)
    if len(caller_shas) != 1:
        if caller_shas:
            not_clean.append("the head's callers name more than one template commit")
        else:
            not_clean.append("the head's callers do not name a template release")
    elif len(new_shas) == 1 and next(iter(caller_shas)) != next(iter(new_shas)):
        not_clean.append('a moved pin names another template release')

    if moved_pins and (len(new_shas) != 1 or len(tags) != 1):
        not_clean.append('the moved pins do not name one release')

    if not_clean:
        if any_pin_moved:
            workflow_beyond = any(
                reason.startswith('a changed workflow changed more than a template pin line:')
                for reason in not_clean)
            if (not_clean[0].startswith('a changed file is not .github/workflows/*.yml: ')
                    and not workflow_beyond):
                print('shared-copies: nothing to plan: the bump already carries other files',
                      file=sys.stderr)
            else:
                print(f'shared-copies: not synced: {not_clean[0]}', file=sys.stderr)
        return None
    if not any_pin_moved or not moved_pins:
        return None
    if len(new_shas) == 1 and next(iter(new_shas)) in old_shas:
        raise PlanError(f'the new pin {next(iter(new_shas))} equals an old pin')

    new_sha = next(iter(new_shas))
    tag = next(iter(tags))

    tag_ref = api('GET', f'repos/{template_repository}/git/ref/tags/{tag}')
    if (not isinstance(tag_ref, dict) or not isinstance(tag_ref.get('object'), dict)
            or not isinstance(tag_ref['object'].get('type'), str)
            or not isinstance(tag_ref['object'].get('sha'), str)):
        raise PlanError(f'repos/{template_repository}/git/ref/tags/{tag}: unexpected answer shape')
    tag_object = tag_ref['object']
    if tag_object['type'] == 'tag':
        tag_answer = api('GET', f'repos/{template_repository}/git/tags/{tag_object["sha"]}')
        if (not isinstance(tag_answer, dict) or not isinstance(tag_answer.get('object'), dict)
                or not isinstance(tag_answer['object'].get('sha'), str)):
            raise PlanError(
                f'repos/{template_repository}/git/tags/{tag_object["sha"]}: unexpected answer shape')
        commit_sha = tag_answer['object']['sha']
    elif tag_object['type'] == 'commit':
        commit_sha = tag_object['sha']
    else:
        raise PlanError(f'tag {tag} has object type {tag_object["type"]}')
    if commit_sha != new_sha:
        raise PlanError(f'tag {tag} names {commit_sha}, not {new_sha}')

    compare_main = api('GET', f'repos/{template_repository}/compare/{new_sha}...main')
    if not isinstance(compare_main, dict) or not isinstance(compare_main.get('status'), str):
        raise PlanError(f'repos/{template_repository}/compare/{new_sha}...main: unexpected answer shape')
    status = compare_main['status']
    if status not in ('ahead', 'identical'):
        raise PlanError(f'{template_repository}: {new_sha} is {status} of main')

    return {'tag': tag, 'sha': new_sha, 'repository': template_repository}


def _expect(failures, label, condition, detail=''):
    if not condition:
        failures.append(f'FAIL {label}' + (f': {detail}' if detail else ''))


def selftest():
    failures = []
    root = Path(__file__).resolve().parent.parent
    manifest_source = root / 'shared-copies.toml'
    scaffold_source = root / 'scaffold'

    def snapshot(directory):
        return {str(path.relative_to(directory)): (path.read_bytes(), os.stat(path).st_mode & 0o777)
                for path in sorted(directory.rglob('*')) if path.is_file()}

    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        template = scratch / 'template'
        shutil.copytree(scaffold_source, template / 'scaffold')
        shutil.copy2(manifest_source, template / 'shared-copies.toml')

        repo = scratch / 'repo'
        shutil.copytree(template / 'scaffold', repo)

        stranger_path = repo / 'docs' / 'stranger-test.md'
        stranger = read_text(stranger_path)
        stranger_tail = ('Last run: 2026-12-23\n'
                         'Result of that run: the stranger built and tested the crate.\n'
                         'The report is linked from this paragraph.\n')
        stranger = stranger[:stranger.index('Last run:')] + stranger_tail
        write_text(stranger_path, stranger)
        saved_tail = read_text(stranger_path)[read_text(stranger_path).index('Last run:'):]

        contributing_path = repo / 'CONTRIBUTING.md'
        contributing = read_text(contributing_path)
        contributing = contributing.replace('dual licensed `MIT OR Apache-2.0`', 'licensed `MIT`')
        local_section = '\n## Local review\n\nA local reviewer reads the diff.\n'
        contributing = contributing.rstrip('\n') + '\n' + local_section
        write_text(contributing_path, contributing)
        contributing_before = read_text(contributing_path)
        saved_contributing_suffix = contributing_before[
            contributing_before.index('## What the gates will ask of a change'):]

        gitignore_path = repo / '.gitignore'
        gitignore = read_text(gitignore_path)
        if not gitignore.endswith('\n'):
            gitignore += '\n'
        gitignore += 'local-scratch/\n'
        write_text(gitignore_path, gitignore)
        saved_gitignore = gitignore_path.read_bytes()

        security_path = repo / 'SECURITY.md'
        security = read_text(security_path)
        if not security.endswith('\n'):
            security += '\n'
        security += 'A local security note.\n'
        write_text(security_path, security)
        saved_security = security_path.read_bytes()

        whole_path = repo / '.github' / 'pull_request_template.md'
        whole_saved = whole_path.read_bytes()
        hook_path = repo / '.githooks' / 'commit-msg'
        os.chmod(hook_path, 0o644)

        template_stranger_path = template / 'scaffold' / 'docs' / 'stranger-test.md'
        template_stranger = read_text(template_stranger_path)
        changed_stranger = "The release's core claim is that"
        template_stranger = template_stranger.replace("The release's whole claim is that", changed_stranger, 1)
        write_text(template_stranger_path, template_stranger)

        template_contributing_path = template / 'scaffold' / 'CONTRIBUTING.md'
        template_contributing = read_text(template_contributing_path)
        changed_contributing = 'The repository keeps its optional hooks in `.githooks/`.'
        template_contributing = template_contributing.replace(
            'The repository keeps optional hooks in `.githooks/`.', changed_contributing, 1)
        write_text(template_contributing_path, template_contributing)

        template_whole_path = template / 'scaffold' / '.github' / 'pull_request_template.md'
        template_whole = template_whole_path.read_bytes() + b'\nA shared template change.\n'
        template_whole_path.write_bytes(template_whole)

        code, findings = check(repo, template)
        _expect(failures, 'check before sync exits 1', code == 1, f'exit {code}: {findings}')
        _expect(failures, 'check before sync names docs/stranger-test.md',
                any('docs/stranger-test.md' in finding for finding in findings), str(findings))
        _expect(failures, 'check before sync names the changed section',
                any('CONTRIBUTING.md:## Git hooks' in finding for finding in findings), str(findings))
        _expect(failures, 'check before sync names no repository-owned page',
                not any(name in finding for finding in findings
                        for name in ('.gitignore', 'SECURITY.md', '## What the gates')),
                str(findings))

        notes_path = scratch / 'notes'
        code, errors = sync(repo, template, notes_path)
        _expect(failures, 'sync exits 0', code == 0, str(errors))
        notes = notes_path.read_text(encoding='utf-8').splitlines()
        _expect(failures, 'sync notes the stranger page', 'synced docs/stranger-test.md' in notes, str(notes))
        _expect(failures, 'sync notes the changed section',
                'synced CONTRIBUTING.md:## Git hooks' in notes, str(notes))
        _expect(failures, 'sync notes the changed whole file',
                'wrote .github/pull_request_template.md' in notes, str(notes))

        synced_stranger = read_text(stranger_path)
        _expect(failures, 'the changed sentence reaches docs/stranger-test.md',
                changed_stranger in synced_stranger, synced_stranger)
        _expect(failures, 'the Last run and result paragraph stay byte for byte',
                synced_stranger.endswith(saved_tail), repr(synced_stranger[-160:]))
        synced_contributing = read_text(contributing_path)
        _expect(failures, 'the changed CONTRIBUTING section reaches the repository',
                changed_contributing in synced_contributing, synced_contributing)
        _expect(failures, 'the repository gates section and local section stay byte for byte',
                synced_contributing.endswith(saved_contributing_suffix), repr(synced_contributing[-300:]))
        expected_contributing = contributing_before.replace(
            'The repository keeps optional hooks in `.githooks/`.', changed_contributing, 1)
        _expect(failures, 'only the changed sentence changes in CONTRIBUTING.md',
                synced_contributing == expected_contributing, repr(synced_contributing))
        _expect(failures, 'the repository .gitignore stays byte for byte',
                gitignore_path.read_bytes() == saved_gitignore)
        _expect(failures, 'the repository SECURITY.md stays byte for byte',
                security_path.read_bytes() == saved_security)
        _expect(failures, 'a whole file updates to the template bytes',
                whole_path.read_bytes() == template_whole, whole_path.read_bytes()[:100].decode())
        _expect(failures, 'a shared whole file copies its executable bit',
                (os.stat(hook_path).st_mode & 0o111) ==
                (os.stat(template / 'scaffold' / '.githooks' / 'commit-msg').st_mode & 0o111))
        _expect(failures, 'the gates section names another license and .gitignore an extra line',
                'licensed `MIT`' in synced_contributing and b'local-scratch/' in gitignore_path.read_bytes())
        code, findings = check(repo, template)
        _expect(failures, 'check after sync exits 0', code == 0 and findings == [], f'exit {code}: {findings}')
        _expect(failures, 'whole_saved differs from the template', whole_saved != template_whole)

        # Exceptions: a whole-file exception suppresses a difference, then is stale once it matches.
        exceptions_path = repo / '.github' / 'shared-copy-exceptions'
        dependabot = repo / '.github' / 'dependabot.yml'
        saved_dependabot = dependabot.read_bytes()
        dependabot.write_bytes(saved_dependabot + b'\n# local edit\n')
        exceptions_path.write_text('.github/dependabot.yml # local edit\n', encoding='utf-8')
        code, findings = check(repo, template)
        _expect(failures, 'an exception suppresses a whole-file difference', code == 0 and findings == [],
                f'exit {code}: {findings}')
        dependabot.write_bytes((template / 'scaffold' / '.github' / 'dependabot.yml').read_bytes())
        code, findings = check(repo, template)
        _expect(failures, 'a matching copy makes its exception stale',
                code == 1 and any('shared-copies: .github/dependabot.yml: stale exception' in item
                                  for item in findings), f'exit {code}: {findings}')

        # Malformed and empty-reason lines: check finding, sync refusal without writing.
        exceptions_path.write_text('not a valid exception line\n', encoding='utf-8')
        code, findings = check(repo, template)
        _expect(failures, 'a malformed exception is a check finding naming its line',
                code == 1 and any('shared-copy-exceptions:1' in item for item in findings),
                f'exit {code}: {findings}')
        before_bad_sync = dependabot.read_bytes()
        code, errors = sync(repo, template)
        _expect(failures, 'sync refuses a malformed exception with exit 2', code == 2, f'exit {code}: {errors}')
        _expect(failures, 'sync refuses without writing anything', dependabot.read_bytes() == before_bad_sync)
        exceptions_path.write_text('.github/dependabot.yml # \n', encoding='utf-8')
        code, findings = check(repo, template)
        _expect(failures, 'an empty reason is a check finding',
                code == 1 and any('has no reason' in item for item in findings), f'exit {code}: {findings}')
        code, errors = sync(repo, template)
        _expect(failures, 'sync refuses an empty reason with exit 2', code == 2, f'exit {code}: {errors}')
        exceptions_path.unlink()

        # A section exception suppresses only that section; another section still syncs.
        template2 = scratch / 'template2'
        shutil.copytree(scaffold_source, template2 / 'scaffold')
        (template2 / 'shared-copies.toml').write_text(
            'files = []\n\n[parts."CONTRIBUTING.md"]\n'
            'sections = ["## Git hooks", "## Who contributes"]\n', encoding='utf-8')
        repo2 = scratch / 'repo2'
        shutil.copytree(template2 / 'scaffold', repo2)
        (template2 / 'scaffold' / 'CONTRIBUTING.md').write_text(
            read_text(template2 / 'scaffold' / 'CONTRIBUTING.md').replace(
                'The repository keeps optional hooks in `.githooks/`.',
                'Changed hooks section sentence.', 1).replace(
                'Outside contributions are welcome and are reviewed by what the diff does and what the tests, and any\n'
                'proofs the crate has, say.',
                'Changed contributions section sentence.', 1), encoding='utf-8')
        old_hooks = read_text(repo2 / 'CONTRIBUTING.md')
        (repo2 / '.github' / 'shared-copy-exceptions').write_text(
            'CONTRIBUTING.md:## Git hooks # keep local hooks\n', encoding='utf-8')
        code, errors = sync(repo2, template2)
        _expect(failures, 'sync with a section exception exits 0', code == 0, str(errors))
        repo2_contributing = read_text(repo2 / 'CONTRIBUTING.md')
        _expect(failures, 'the excepted section keeps its local text',
                'The repository keeps optional hooks in `.githooks/`.' in repo2_contributing
                and 'Changed hooks section sentence.' not in repo2_contributing)
        _expect(failures, 'another section still syncs',
                'Changed contributions section sentence.' in repo2_contributing)
        _expect(failures, 'the excepted section stays otherwise as it was',
                old_hooks.split('## Git hooks')[1].split('## Running the checks locally')[0]
                == repo2_contributing.split('## Git hooks')[1].split('## Running the checks locally')[0])

        # A missing shared section is appended at EOF.
        hooks = template / 'scaffold' / 'CONTRIBUTING.md'
        template_lines = read_text(hooks).splitlines(keepends=True)
        hooks_start, hooks_end = section_span(template_lines, '## Git hooks')
        template_hooks_section = ''.join(_drop_trailing_blank_lines(template_lines[hooks_start:hooks_end]))
        repo_contributing_path = repo / 'CONTRIBUTING.md'
        without_hooks = re.sub(r'(?ms)^## Git hooks\n.*?(?=^## )', '', read_text(repo_contributing_path))
        write_text(repo_contributing_path, without_hooks)
        code, errors = sync(repo, template)
        _expect(failures, 'sync appends a missing section and exits 0', code == 0, str(errors))
        _expect(failures, 'the missing section is appended at EOF',
                read_text(repo_contributing_path).endswith(template_hooks_section),
                repr(read_text(repo_contributing_path)[-200:]))

        # A missing separator leaves the page unchanged and exits 2.
        missing_separator_path = repo / 'docs' / 'stranger-test.md'
        text_without_separator = read_text(missing_separator_path).replace('Last run: 2026-12-23\n', '', 1)
        write_text(missing_separator_path, text_without_separator)
        saved_missing_separator = missing_separator_path.read_bytes()
        code, errors = sync(repo, template)
        _expect(failures, 'a missing separator exits 2', code == 2, f'exit {code}: {errors}')
        _expect(failures, 'the missing-separator refusal names the page',
                any('docs/stranger-test.md' in item for item in errors), str(errors))
        _expect(failures, 'a missing separator leaves the file unchanged',
                missing_separator_path.read_bytes() == saved_missing_separator)
        write_text(missing_separator_path, synced_stranger)

        # An unreadable template page is a manifest error, and sync writes nothing.
        saved_template_stranger = template_stranger_path.read_bytes()
        template_stranger_path.write_bytes(b'\xff\xfe')
        before_template_page_sync = snapshot(repo)
        code, findings = check(repo, template)
        _expect(failures, 'an unreadable template page makes check exit 2',
                code == 2 and any('docs/stranger-test.md' in item for item in findings),
                f'exit {code}: {findings}')
        code, errors = sync(repo, template)
        _expect(failures, 'an unreadable template page makes sync exit 2',
                code == 2 and any('docs/stranger-test.md' in item for item in errors),
                f'exit {code}: {errors}')
        _expect(failures, 'an unreadable template page makes sync write nothing',
                snapshot(repo) == before_template_page_sync)
        template_stranger_path.write_bytes(saved_template_stranger)

        # An unreadable template whole file is a manifest error.
        template_rustfmt = template / 'scaffold' / 'rustfmt.toml'
        if os.geteuid() != 0:
            rustfmt_mode = os.stat(template_rustfmt).st_mode & 0o777
            os.chmod(template_rustfmt, 0)
            code, findings = check(repo, template)
            _expect(failures, 'an unreadable template whole file makes check exit 2',
                    code == 2 and any('rustfmt.toml' in item for item in findings),
                    f'exit {code}: {findings}')
            code, errors = sync(repo, template)
            _expect(failures, 'an unreadable template whole file makes sync exit 2',
                    code == 2 and any('rustfmt.toml' in item for item in errors),
                    f'exit {code}: {errors}')
            os.chmod(template_rustfmt, rustfmt_mode)

        # An unreadable repository page is a check finding and a sync refusal.
        repo_stranger = repo / 'docs' / 'stranger-test.md'
        saved_repo_stranger = repo_stranger.read_bytes()
        repo_stranger.write_bytes(b'\xff\xfe')
        code, findings = check(repo, template)
        _expect(failures, 'an unreadable repository page makes check exit 1 naming it',
                code == 1 and any('docs/stranger-test.md' in item and 'unreadable' in item
                                  for item in findings), f'exit {code}: {findings}')
        code, errors = sync(repo, template)
        _expect(failures, 'an unreadable repository page makes sync exit 2 naming it',
                code == 2 and any('docs/stranger-test.md' in item for item in errors),
                f'exit {code}: {errors}')
        _expect(failures, 'an unreadable repository page stays unchanged',
                repo_stranger.read_bytes() == b'\xff\xfe')
        repo_stranger.write_bytes(saved_repo_stranger)
        exceptions_path.write_text('docs/stranger-test.md # keep local\n', encoding='utf-8')
        repo_stranger.write_bytes(b'\xff\xfe')
        code, findings = check(repo, template)
        _expect(failures, 'an unreadable repository page with an exception is still a finding',
                code == 1 and any('docs/stranger-test.md' in item and 'unreadable' in item
                                  for item in findings), f'exit {code}: {findings}')
        _expect(failures, 'an unreadable repository page exception is not stale',
                not any('stale exception' in item for item in findings), str(findings))
        repo_stranger.write_bytes(saved_repo_stranger)
        exceptions_path.unlink()

        # An unreadable repository whole file is a check finding and a sync refusal.
        if os.geteuid() != 0:
            saved_dependabot_bytes = dependabot.read_bytes()
            saved_dependabot_mode = os.stat(dependabot).st_mode & 0o777
            os.chmod(dependabot, 0)
            code, findings = check(repo, template)
            _expect(failures, 'an unreadable repository whole file makes check exit 1 naming it',
                    code == 1 and any('.github/dependabot.yml' in item for item in findings),
                    f'exit {code}: {findings}')
            code, errors = sync(repo, template)
            _expect(failures, 'an unreadable repository whole file makes sync exit 2',
                    code == 2 and any('.github/dependabot.yml' in item for item in errors),
                    f'exit {code}: {errors}')
            _expect(failures, 'an unreadable repository whole file keeps its mode',
                    (os.stat(dependabot).st_mode & 0o777) == 0)
            os.chmod(dependabot, saved_dependabot_mode)
            _expect(failures, 'an unreadable repository whole file keeps its bytes',
                    dependabot.read_bytes() == saved_dependabot_bytes)
            exceptions_path.write_text('.github/dependabot.yml # keep local\n', encoding='utf-8')
            os.chmod(dependabot, 0)
            code, findings = check(repo, template)
            _expect(failures, 'an unreadable repository whole file with an exception is still a finding',
                    code == 1 and any('.github/dependabot.yml' in item and 'unreadable' in item
                                      for item in findings), f'exit {code}: {findings}')
            _expect(failures, 'an unreadable repository whole file exception is not stale',
                    not any('stale exception' in item for item in findings), str(findings))
            os.chmod(dependabot, saved_dependabot_mode)
            exceptions_path.unlink()

        # An unreadable CONTRIBUTING.md with a path or section exception is still a finding.
        saved_contributing_bytes = contributing_path.read_bytes()
        exceptions_path.write_text('CONTRIBUTING.md # keep local\n', encoding='utf-8')
        contributing_path.write_bytes(b'\xff\xfe')
        code, findings = check(repo, template)
        _expect(failures, 'an unreadable CONTRIBUTING.md with a path exception is still a finding',
                code == 1 and any('CONTRIBUTING.md' in item and 'unreadable' in item
                                  for item in findings), f'exit {code}: {findings}')
        _expect(failures, 'an unreadable CONTRIBUTING.md path exception is not stale',
                not any('stale exception' in item for item in findings), str(findings))
        contributing_path.write_bytes(saved_contributing_bytes)
        exceptions_path.write_text('CONTRIBUTING.md:## Git hooks # keep local\n', encoding='utf-8')
        contributing_path.write_bytes(b'\xff\xfe')
        code, findings = check(repo, template)
        _expect(failures, 'an unreadable CONTRIBUTING.md with a section exception is still a finding',
                code == 1 and any('CONTRIBUTING.md' in item and 'unreadable' in item
                                  for item in findings), f'exit {code}: {findings}')
        _expect(failures, 'an unreadable CONTRIBUTING.md section exception is not stale',
                not any('stale exception' in item for item in findings), str(findings))
        contributing_path.write_bytes(saved_contributing_bytes)
        exceptions_path.unlink()

        # A whole file whose bytes match but whose executable bit differs is a finding.
        prepush = repo / '.githooks' / 'pre-push'
        prepush_mode = os.stat(prepush).st_mode & 0o777
        os.chmod(prepush, 0o644)
        code, findings = check(repo, template)
        _expect(failures, 'a mode-only whole-file difference makes check exit 1 naming it',
                code == 1 and any('.githooks/pre-push' in item for item in findings),
                f'exit {code}: {findings}')
        exceptions_path.write_text('.githooks/pre-push # keep mode\n', encoding='utf-8')
        code, findings = check(repo, template)
        _expect(failures, 'an exception suppresses a mode-only difference',
                code == 0 and findings == [], f'exit {code}: {findings}')
        exceptions_path.unlink()
        mode_notes_path = scratch / 'mode-notes'
        code, errors = sync(repo, template, mode_notes_path)
        _expect(failures, 'sync restores a whole-file executable bit', code == 0, str(errors))
        mode_notes = mode_notes_path.read_text(encoding='utf-8').splitlines()
        _expect(failures, 'sync notes the restored whole file',
                'wrote .githooks/pre-push' in mode_notes, str(mode_notes))
        _expect(failures, 'the restored mode matches the template executable bits',
                (os.stat(prepush).st_mode & 0o111) ==
                (os.stat(template / 'scaffold' / '.githooks' / 'pre-push').st_mode & 0o111),
                f'{os.stat(prepush).st_mode & 0o777:o} vs {prepush_mode:o}')
        code, findings = check(repo, template)
        _expect(failures, 'check after restoring the mode exits 0',
                code == 0 and findings == [], f'exit {code}: {findings}')

        # A missing or separator-less before page keeps its exception live.
        template3 = scratch / 'template3'
        shutil.copytree(scaffold_source, template3 / 'scaffold')
        shutil.copy2(manifest_source, template3 / 'shared-copies.toml')
        repo3 = scratch / 'repo3'
        shutil.copytree(template3 / 'scaffold', repo3)
        (repo3 / '.github' / 'shared-copy-exceptions').write_text(
            'docs/stranger-test.md # keep local\n', encoding='utf-8')
        page3 = repo3 / 'docs' / 'stranger-test.md'
        saved_page3 = page3.read_bytes()
        lines3 = read_text(page3).splitlines(keepends=True)
        write_text(page3, ''.join(line for line in lines3 if not line.startswith('Last run:')))
        code, findings = check(repo3, template3)
        _expect(failures, 'a separator-less page with an exception exits 1 naming it',
                code == 1 and any('docs/stranger-test.md' in item for item in findings),
                f'exit {code}: {findings}')
        _expect(failures, 'a separator-less page exception is not stale',
                not any('stale exception' in item for item in findings), str(findings))
        page3.unlink()
        code, findings = check(repo3, template3)
        _expect(failures, 'a missing page with an exception exits 1 naming it missing',
                code == 1 and any('docs/stranger-test.md' in item and 'missing' in item
                                  for item in findings), f'exit {code}: {findings}')
        _expect(failures, 'a missing page exception is not stale',
                not any('stale exception' in item for item in findings), str(findings))
        page3.write_bytes(saved_page3)
        code, findings = check(repo3, template3)
        _expect(failures, 'a matching page still makes its exception stale',
                code == 1 and any('docs/stranger-test.md: stale exception' in item
                                  for item in findings), f'exit {code}: {findings}')

        # A section last on the page ignores trailing blank lines.
        template4 = scratch / 'template4'
        shutil.copytree(scaffold_source, template4 / 'scaffold')
        shutil.copy2(manifest_source, template4 / 'shared-copies.toml')
        repo4 = scratch / 'repo4'
        shutil.copytree(template4 / 'scaffold', repo4)
        page4 = repo4 / 'CONTRIBUTING.md'
        lines4 = read_text(page4).splitlines(keepends=True)
        start4, end4 = section_span(lines4, '## Git hooks')
        hooks4 = _drop_trailing_blank_lines(lines4[start4:end4])
        write_text(page4, ''.join(lines4[:start4]) + ''.join(hooks4))
        truncated_page4 = page4.read_bytes()
        code, findings = check(repo4, template4)
        _expect(failures, 'a last section with one trailing newline is not a finding',
                code == 0 and findings == [], f'exit {code}: {findings}')
        code, errors = sync(repo4, template4)
        _expect(failures, 'sync of a last section exits 0', code == 0, str(errors))
        _expect(failures, 'sync leaves a matching last section byte for byte',
                page4.read_bytes() == truncated_page4)
        changed_hooks = 'The repository keeps its optional hooks in `.githooks/`.'
        template4_contributing = template4 / 'scaffold' / 'CONTRIBUTING.md'
        write_text(template4_contributing, read_text(template4_contributing).replace(
            'The repository keeps optional hooks in `.githooks/`.', changed_hooks, 1))
        code, findings = check(repo4, template4)
        _expect(failures, 'a changed last section makes check exit 1 naming it',
                code == 1 and any('CONTRIBUTING.md:## Git hooks' in item for item in findings),
                f'exit {code}: {findings}')
        code, errors = sync(repo4, template4)
        _expect(failures, 'sync of a changed last section exits 0', code == 0, str(errors))
        page4_text = read_text(page4)
        _expect(failures, 'the changed sentence reaches the last section',
                changed_hooks in page4_text, page4_text)
        _expect(failures, 'the last section ends with one newline',
                page4_text.endswith('\n') and not page4_text.endswith('\n\n'),
                repr(page4_text[-80:]))
        _expect(failures, 'the last section keeps no later heading',
                '## Running the checks locally' not in page4_text)
        code, findings = check(repo4, template4)
        _expect(failures, 'check after syncing the last section exits 0',
                code == 0 and findings == [], f'exit {code}: {findings}')

        # parse_manifest and parse_exceptions_text read text alone.
        parsed = parse_manifest('files = ["a.txt"]\n\n[parts."b.md"]\nbefore = "^sep"\n')
        _expect(failures, 'parse_manifest reads a valid manifest',
                parsed['files'] == ('a.txt',) and parsed['parts']['b.md'][0] == 'before'
                and parsed['parts']['b.md'][2] == '^sep', repr(parsed))
        try:
            parse_manifest('files = ["a.txt"]\nunknown = 1\n')
            _expect(failures, 'parse_manifest refuses an unknown key', False, 'no error')
        except ManifestError as error:
            _expect(failures, 'parse_manifest unknown key message',
                    'unknown key' in str(error), str(error))
        try:
            parse_manifest('files = []\n\n[parts."b.md"]\nbefore = "("\n')
            _expect(failures, 'parse_manifest refuses a bad before regex', False, 'no error')
        except ManifestError as error:
            _expect(failures, 'parse_manifest bad regex message',
                    'b.md' in str(error) and 'before' in str(error), str(error))
        entries, errors = parse_exceptions_text('a.txt # keep\n', 'exceptions', parsed)
        _expect(failures, 'parse_exceptions_text reads a valid exception',
                entries == {'a.txt': 'keep'} and errors == [], f'{entries}: {errors}')
        entries, errors = parse_exceptions_text('other.txt # keep\n', 'exceptions', parsed)
        _expect(failures, 'parse_exceptions_text refuses a path not in the manifest',
                entries == {} and len(errors) == 1 and 'other.txt' in errors[0]
                and 'exceptions:1' in errors[0], f'{entries}: {errors}')

        # The pure comparison synced_path.
        whole_manifest = {'files': ('whole.txt',), 'parts': {}}
        new_bytes, changed, error = synced_path(whole_manifest, 'whole.txt', b'old', b'new')
        _expect(failures, 'synced_path updates a whole file',
                new_bytes == b'new' and changed == ['whole.txt'] and error is None,
                f'{new_bytes!r} {changed} {error}')
        new_bytes, changed, error = synced_path(whole_manifest, 'whole.txt', b'new', b'new')
        _expect(failures, 'synced_path keeps a matching whole file unchanged',
                new_bytes == b'new' and changed == [] and error is None, f'{new_bytes!r} {changed}')
        new_bytes, changed, error = synced_path(whole_manifest, 'whole.txt', b'old', b'new',
                                                ['whole.txt'])
        _expect(failures, 'synced_path keeps a whole-file exception',
                new_bytes == b'old' and changed == [] and error is None, f'{new_bytes!r} {changed}')
        new_bytes, changed, error = synced_path(whole_manifest, 'other.txt', b'old', b'new')
        _expect(failures, 'synced_path refuses a path not in the manifest',
                new_bytes is None and 'not in the manifest' in error, f'{new_bytes!r} {error}')

        before_manifest = {'files': (), 'parts': {
            'before.md': ('before', re.compile(r'^SEP$'), '^SEP$')}}
        before_template = b'new prefix\nSEP\nnew tail\n'
        before_old = b'old prefix\nSEP\nold tail\n'
        new_bytes, changed, error = synced_path(before_manifest, 'before.md', before_old,
                                                before_template)
        _expect(failures, 'synced_path replaces a before page prefix and keeps its tail',
                new_bytes == b'new prefix\nSEP\nold tail\n' and changed == ['before.md']
                and error is None, f'{new_bytes!r} {changed} {error}')
        new_bytes, changed, error = synced_path(before_manifest, 'before.md', None,
                                                before_template)
        _expect(failures, 'synced_path copies a missing before page verbatim',
                new_bytes == before_template and changed == ['before.md'] and error is None,
                f'{new_bytes!r} {changed} {error}')
        new_bytes, changed, error = synced_path(before_manifest, 'before.md', b'no separator\n',
                                                before_template)
        _expect(failures, 'synced_path refuses a before page without its separator',
                new_bytes is None and error == 'shared-copies: before.md: no line matching ^SEP$',
                f'{new_bytes!r} {error}')
        new_bytes, changed, error = synced_path(before_manifest, 'before.md', b'old\nSEP\ntail\n',
                                                b'\xff\xfe')
        _expect(failures, 'synced_path refuses non-UTF-8 template bytes',
                new_bytes is None and error is not None and 'before.md' in error,
                f'{new_bytes!r} {error}')
        new_bytes, changed, error = synced_path(before_manifest, 'before.md', before_old,
                                                before_template, ['before.md'])
        _expect(failures, 'synced_path keeps a before-page path exception',
                new_bytes == before_old and changed == [] and error is None,
                f'{new_bytes!r} {changed} {error}')

        sections_manifest = {'files': (), 'parts': {
            'sections.md': ('sections', ('## A', '## B'))}}
        sections_template = b'# T\n\n## A\na\n\n## B\nb\n'
        sections_old = b'# R\n\n## A\nold a\n\n\n## B\nb\n\n'
        new_bytes, changed, error = synced_path(sections_manifest, 'sections.md', sections_old,
                                                sections_template)
        _expect(failures, 'synced_path replaces one section and keeps trailing blank lines',
                new_bytes == b'# R\n\n## A\na\n\n\n## B\nb\n\n'
                and changed == ['sections.md:## A'] and error is None,
                f'{new_bytes!r} {changed} {error}')
        excepted_template = b'# T\n\n## A\na\n\n## B\nnew b\n'
        new_bytes, changed, error = synced_path(sections_manifest, 'sections.md', sections_old,
                                                excepted_template, ['sections.md:## B'])
        _expect(failures, 'synced_path keeps an excepted section while another changes',
                new_bytes == b'# R\n\n## A\na\n\n\n## B\nb\n\n'
                and changed == ['sections.md:## A'] and error is None,
                f'{new_bytes!r} {changed} {error}')
        missing_section_old = b'# R\n\n## A\na\n'
        new_bytes, changed, error = synced_path(sections_manifest, 'sections.md',
                                                missing_section_old, sections_template)
        _expect(failures, 'synced_path appends a missing section at EOF',
                new_bytes == b'# R\n\n## A\na\n\n## B\nb\n'
                and changed == ['sections.md:## B'] and error is None,
                f'{new_bytes!r} {changed} {error}')

        # sync refuses a symbolic link at a manifest path or a directory above it.
        link_root = scratch / 'links'
        link_template = link_root / 'template'
        (link_template / 'scaffold' / 'dir').mkdir(parents=True)
        (link_template / 'scaffold' / 'dir' / 'file.txt').write_text('new\n', encoding='utf-8')
        (link_template / 'scaffold' / 'top.txt').write_text('new top\n', encoding='utf-8')
        (link_template / 'shared-copies.toml').write_text(
            'files = ["top.txt", "dir/file.txt"]\n', encoding='utf-8')
        outside = link_root / 'outside.txt'
        outside.write_text('old\n', encoding='utf-8')
        linked_repo = link_root / 'linked-repo'
        linked_repo.mkdir()
        os.symlink(outside, linked_repo / 'top.txt')
        (linked_repo / 'dir').mkdir()
        (linked_repo / 'dir' / 'file.txt').write_text('old\n', encoding='utf-8')
        code, errors = sync(linked_repo, link_template)
        _expect(failures, 'sync refuses a manifest path that is a symbolic link',
                code == 2 and any('top.txt' in item for item in errors), f'exit {code}: {errors}')
        _expect(failures, 'a manifest-path symlink refusal writes nothing',
                outside.read_text(encoding='utf-8') == 'old\n'
                and (linked_repo / 'dir' / 'file.txt').read_text(encoding='utf-8') == 'old\n')
        dir_repo = link_root / 'dir-repo'
        dir_repo.mkdir()
        (dir_repo / 'top.txt').write_text('old top\n', encoding='utf-8')
        real_dir = link_root / 'real-dir'
        real_dir.mkdir()
        (real_dir / 'file.txt').write_text('old\n', encoding='utf-8')
        os.symlink(real_dir, dir_repo / 'dir')
        code, errors = sync(dir_repo, link_template)
        _expect(failures, 'sync refuses a directory above a manifest path that is a symbolic link',
                code == 2 and any('dir/file.txt' in item for item in errors), f'exit {code}: {errors}')
        _expect(failures, 'a directory symlink refusal writes nothing',
                (dir_repo / 'top.txt').read_text(encoding='utf-8') == 'old top\n'
                and (real_dir / 'file.txt').read_text(encoding='utf-8') == 'old\n')

        # The pin helpers and bump-plan over a fake API.
        import contextlib
        import io

        plan_repo = 'partsfoundry/example'
        plan_template = 'partsfoundry/crate-workflows'
        plan_number = 12
        plan_base = 'a' * 40
        plan_merge_base = 'b' * 40
        plan_head = 'c' * 40
        plan_old_sha = '1' * 40
        plan_new_sha = '2' * 40
        plan_other_sha = '3' * 40
        plan_workflow = '.github/workflows/ci.yml'

        def plan_pin(sha, tag, workflow='check.yml'):
            return f'{plan_template}/.github/workflows/{workflow}@{sha} # {tag}'

        def plan_workflow_text(pin_value, extra=''):
            return f'jobs:\n  ci:\n    uses: {pin_value}\n{extra}'

        def plan_contents(text):
            if isinstance(text, str):
                text = text.encode('utf-8')
            return {'type': 'file', 'encoding': 'base64',
                    'content': base64.b64encode(text).decode('ascii')}

        def clean_answers(old_text=None, new_text=None, old_sha=plan_old_sha,
                          new_sha=plan_new_sha, tag='v40', tag_commit=None,
                          main_status='ahead', pull_user='dependabot[bot]',
                          head_repo=plan_repo, pull_head=plan_head,
                          changed_files=None, callers=None, extra_answers=None):
            old_value = plan_pin(old_sha, 'v39')
            new_value = plan_pin(new_sha, tag)
            if old_text is None:
                old_text = plan_workflow_text(old_value)
            if new_text is None:
                new_text = plan_workflow_text(new_value)
            if changed_files is None:
                changed_files = [plan_workflow]
            if tag_commit is None:
                tag_commit = new_sha
            answers = {
                f'repos/{plan_repo}/pulls/{plan_number}': {
                    'user': {'login': pull_user},
                    'head': {'sha': pull_head, 'repo': {'full_name': head_repo}},
                    'base': {'sha': plan_base}},
                f'repos/{plan_repo}/compare/{plan_base}...{pull_head}': {
                    'merge_base_commit': {'sha': plan_merge_base}},
                f'repos/{plan_repo}/pulls/{plan_number}/files?per_page=100&page=1': [
                    {'filename': name} for name in changed_files],
                f'repos/{plan_repo}/contents/{plan_workflow}?ref={plan_merge_base}': (
                    plan_contents(old_text)),
                f'repos/{plan_repo}/contents/{plan_workflow}?ref={pull_head}': (
                    plan_contents(new_text)),
                f'repos/{plan_repo}/contents/.github/workflows?ref={pull_head}': (
                    callers if callers is not None else [{'type': 'file', 'name': 'ci.yml'}]),
                f'repos/{plan_template}/git/ref/tags/{tag}': {
                    'object': {'type': 'commit', 'sha': tag_commit}},
                f'repos/{plan_template}/compare/{new_sha}...main': {'status': main_status},
            }
            if extra_answers:
                answers.update(extra_answers)
            return answers

        def fake_api(answers):
            def api(method, path, body=None, missing_ok=False):
                if path not in answers:
                    raise AssertionError(f'no fixture for {method} {path}')
                answer = answers[path]
                if answer is None:
                    if missing_ok:
                        return None
                    raise AssertionError(f'no answer for {method} {path}')
                return answer
            return api

        def run_plan(answers, head=plan_head, extra_args=(), env=None):
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(['shared_copies.py', 'bump-plan',
                             '--repository', plan_repo,
                             '--pull-request', str(plan_number),
                             '--template-repo', plan_template,
                             '--head', head] + list(extra_args),
                            api=fake_api(answers),
                            environ={'GH_TOKEN': 'x'} if env is None else env)
            return code, out.getvalue(), err.getvalue()

        pin_text = f'jobs:\n  ci:\n    uses: {plan_pin(plan_old_sha, "v39")}\n'
        _expect(failures, 'template_pins reads a template pin',
                template_pins(pin_text, plan_template) == [(
                    plan_pin(plan_old_sha, 'v39'), 'check.yml', plan_old_sha, 'v39')],
                str(template_pins(pin_text, plan_template)))
        _expect(failures, 'pin_line_changed returns the changed pin pair',
                pin_line_changed(pin_text,
                                 pin_text.replace(plan_old_sha, plan_new_sha), plan_template)
                == [(plan_pin(plan_old_sha, 'v39'), plan_pin(plan_new_sha, 'v39'))], '')
        for label, old_text, new_text in (
                ('a non-pin line', pin_text, pin_text + '  extra: 1\n'),
                ('an added line', pin_text, pin_text.replace('jobs:\n', 'jobs:\n  x: 1\n')),
                ('a third-party pin', pin_text,
                 pin_text.replace(plan_pin(plan_old_sha, 'v39'),
                                  'taiki-e/install-action@' + '4' * 40 + ' # v1')),
                ('a prefix difference', pin_text, pin_text.replace('    uses:', '  uses:')),
                ('a workflow swap', pin_text,
                 pin_text.replace('check.yml', 'weekly.yml'))):
            _expect(failures, f'pin_line_changed refuses {label}',
                    pin_line_changed(old_text, new_text, plan_template) is None, '')
        _expect(failures, 'pin_line_changed returns [] for equal texts',
                pin_line_changed(pin_text, pin_text, plan_template) == [], '')
        _expect(failures, 'template_pin_moved reads a changed pin',
                template_pin_moved(pin_text, pin_text.replace(plan_old_sha, plan_new_sha),
                                   plan_template) is True, '')
        _expect(failures, 'template_pin_moved reads equal pins',
                template_pin_moved(pin_text, pin_text, plan_template) is False, '')

        got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                        api=fake_api(clean_answers()))
        _expect(failures, 'bump_plan reads a clean bump',
                got == {'tag': 'v40', 'sha': plan_new_sha, 'repository': plan_template}, repr(got))
        with tempfile.TemporaryDirectory() as outdir:
            out_path = Path(outdir) / 'github-output'
            code, stdout, stderr = run_plan(clean_answers(),
                                            extra_args=['--github-output', str(out_path)])
            want = f'tag=v40\nsha={plan_new_sha}\nrepository={plan_template}\n'
            _expect(failures, 'bump-plan prints the three keys',
                    code == 0 and stdout == want and stderr == '',
                    f'{code} {stdout!r} {stderr!r}')
            _expect(failures, 'bump-plan appends the three keys to --github-output',
                    out_path.read_text(encoding='utf-8') == want,
                    out_path.read_text(encoding='utf-8'))
        _expect(failures, 'bump-plan refuses an empty GH_TOKEN',
                run_plan(clean_answers(), env={'GH_TOKEN': ''})[0] == 2, '')

        for label, answers in (
                ('a non-Dependabot author', clean_answers(pull_user='calef')),
                ('another head repository', clean_answers(head_repo='someone/example')),
                ('a non-workflow file with no pin moved',
                 clean_answers(old_text=plan_workflow_text(plan_pin(plan_old_sha, 'v39')),
                               new_text=plan_workflow_text(plan_pin(plan_old_sha, 'v39')),
                               changed_files=[plan_workflow, 'README.md'])),
                ('an unchanged pin',
                 clean_answers(old_text=plan_workflow_text(plan_pin(plan_old_sha, 'v39')),
                               new_text=plan_workflow_text(plan_pin(plan_old_sha, 'v39'))))):
            got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                            api=fake_api(answers))
            code, stdout, stderr = run_plan(answers)
            _expect(failures, f'bump_plan returns None for {label} and prints nothing',
                    got is None and code == 0 and stdout == '' and stderr == '',
                    f'{got!r} {code} {stdout!r} {stderr!r}')

        grouped_old = plan_workflow_text(
            plan_pin(plan_old_sha, 'v39'),
            '  j:\n    uses: taiki-e/install-action@' + '4' * 40 + ' # v1\n')
        grouped_new = plan_workflow_text(
            plan_pin(plan_new_sha, 'v40'),
            '  j:\n    uses: taiki-e/install-action@' + '5' * 40 + ' # v2\n')
        grouped_answers = clean_answers(old_text=grouped_old, new_text=grouped_new)
        with contextlib.redirect_stderr(io.StringIO()):
            got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                            api=fake_api(grouped_answers))
        code, stdout, stderr = run_plan(grouped_answers)
        want = ('shared-copies: not synced: a changed workflow changed more than a template pin '
                'line: .github/workflows/ci.yml\n')
        _expect(failures, 'bump_plan refuses a grouped bump',
                got is None and code == 0 and stdout == '' and stderr == want,
                f'{got!r} {code} {stdout!r} {stderr!r}')

        carried_answers = clean_answers(changed_files=[plan_workflow, 'README.md'])
        with contextlib.redirect_stderr(io.StringIO()):
            got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                            api=fake_api(carried_answers))
        code, stdout, stderr = run_plan(carried_answers)
        want = 'shared-copies: nothing to plan: the bump already carries other files\n'
        _expect(failures, 'bump_plan prints nothing to plan for a bump that carries other files',
                got is None and code == 0 and stdout == '' and stderr == want,
                f'{got!r} {code} {stdout!r} {stderr!r}')

        base_answers = clean_answers(extra_answers={
            f'repos/{plan_repo}/contents/{plan_workflow}?ref={plan_base}': plan_contents(
                plan_workflow_text(plan_pin(plan_old_sha, 'v39'), '    x: 1\n'))})
        got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                        api=fake_api(base_answers))
        _expect(failures, 'bump_plan reads the merge base, not the base tip',
                got == {'tag': 'v40', 'sha': plan_new_sha, 'repository': plan_template},
                repr(got))

        other_workflow = '.github/workflows/other.yml'
        partial_answers = clean_answers(
            callers=[{'type': 'file', 'name': 'ci.yml'},
                     {'type': 'file', 'name': 'other.yml'}],
            extra_answers={
                f'repos/{plan_repo}/contents/{other_workflow}?ref={plan_head}': plan_contents(
                    plan_workflow_text(plan_pin(plan_old_sha, 'v39')))})
        with contextlib.redirect_stderr(io.StringIO()):
            got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                            api=fake_api(partial_answers))
        code, stdout, stderr = run_plan(partial_answers)
        want = "shared-copies: not synced: the head's callers name more than one template commit\n"
        _expect(failures, 'bump_plan refuses a partial bump',
                got is None and code == 0 and stdout == '' and stderr == want,
                f'{got!r} {code} {stdout!r} {stderr!r}')

        moved_answers = clean_answers(pull_head='d' * 40)
        with contextlib.redirect_stderr(io.StringIO()):
            got = bump_plan(plan_repo, plan_number, plan_template, plan_head,
                            api=fake_api(moved_answers))
        code, stdout, stderr = run_plan(moved_answers)
        _expect(failures, 'bump_plan refuses a head that moved',
                got is None and code == 0 and stdout == ''
                and stderr == 'shared-copies: not synced: the head moved\n',
                f'{got!r} {code} {stdout!r} {stderr!r}')

        for label, answers in (
                ('a tag whose commit is not the new sha',
                 clean_answers(tag_commit=plan_other_sha)),
                ('a tag commit off main', clean_answers(main_status='diverged')),
                ('a new pin equal to an old pin',
                 clean_answers(old_sha=plan_old_sha, new_sha=plan_old_sha, tag='v40')),
                ('a malformed pull answer',
                 {f'repos/{plan_repo}/pulls/{plan_number}': {'user': {'login': 'dependabot[bot]'}}})):
            try:
                bump_plan(plan_repo, plan_number, plan_template, plan_head,
                          api=fake_api(answers))
                _expect(failures, f'bump_plan raises PlanError for {label}', False, 'no error')
            except PlanError:
                pass
            code, stdout, stderr = run_plan(answers)
            _expect(failures, f'bump-plan exits 2 for {label}',
                    code == 2 and stderr.startswith('shared-copies: '), f'{code} {stderr!r}')
            if label == 'a tag commit off main':
                _expect(failures, 'bump-plan names the off-main status',
                        'diverged' in stderr, stderr)

    if failures:
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1
    print('shared_copies selftest ok')
    return 0


def main(argv, api=gh_api, environ=None):
    environ = os.environ if environ is None else environ
    args = argv[1:]
    if args == ['--selftest']:
        return selftest()
    if not args or args[0] not in ('check', 'sync', 'bump-plan'):
        print(__doc__, file=sys.stderr)
        return 2
    command = args[0]
    if command == 'bump-plan':
        options = {}
        names = ('--repository', '--pull-request', '--template-repo', '--head',
                 '--github-output')
        rest = args[1:]
        while rest:
            if len(rest) < 2 or rest[0] not in names or rest[0] in options:
                print(__doc__, file=sys.stderr)
                return 2
            options[rest[0]] = rest[1]
            rest = rest[2:]
        repository = options.get('--repository', '')
        number = options.get('--pull-request', '')
        template_repo = options.get('--template-repo', '')
        head = options.get('--head', '')
        if (repository.count('/') != 1 or not all(repository.split('/'))
                or template_repo.count('/') != 1 or not all(template_repo.split('/'))
                or not number.isdigit() or not re.fullmatch(r'[0-9a-f]{40}', head)):
            print(__doc__, file=sys.stderr)
            return 2
        if not environ.get('GH_TOKEN', ''):
            print('GH_TOKEN is empty: bump-plan reads the pull request through the GitHub API',
                  file=sys.stderr)
            return 2
        try:
            result = bump_plan(repository, int(number), template_repo, head, api=api)
        except (ApiError, PlanError) as error:
            print(f'shared-copies: {error}', file=sys.stderr)
            return 2
        if result is None:
            return 0
        lines = [f"tag={result['tag']}", f"sha={result['sha']}",
                 f"repository={result['repository']}"]
        for line in lines:
            print(line)
        if '--github-output' in options:
            with open(options['--github-output'], 'a', encoding='utf-8') as handle:
                handle.write(''.join(line + '\n' for line in lines))
        return 0
    repo = template = notes = None
    index = 1
    while index < len(args):
        option = args[index]
        if option in ('--repo', '--template', '--notes') and index + 1 < len(args):
            value = args[index + 1]
            index += 2
            if option == '--repo':
                repo = value
            elif option == '--template':
                template = value
            else:
                if command != 'sync':
                    print(__doc__, file=sys.stderr)
                    return 2
                notes = value
        else:
            print(__doc__, file=sys.stderr)
            return 2
    if repo is None or template is None:
        print(__doc__, file=sys.stderr)
        return 2
    if command == 'check':
        code, findings = check(repo, template)
        if code == 2:
            for finding in findings:
                print(finding, file=sys.stderr)
            return 2
        for finding in findings:
            print(finding)
        return code
    code, errors = sync(repo, template, notes)
    if code != 0:
        for error in errors:
            print(error, file=sys.stderr)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv))
