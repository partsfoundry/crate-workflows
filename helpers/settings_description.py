"""The description a crate repository carries: the crate's own, from its Cargo.toml.

    python3 settings_description.py --selftest

script/apply-settings writes `description(settings, repo, cargo_toml)` and script/check-settings
reads it back, so a description changed by hand is drift. The text is the `description` of the
`[package]` table in the repository's Cargo.toml on its default branch (`fetch_cargo_toml` reads it
through the GitHub API), the same line crates.io shows, so there is one text and it cannot drift. A
`description.workspace = true` key reads `[workspace.package]`. A repository whose root is a virtual
workspace has no root package, so the repository declares a plain `description` key in
`.github/repository-settings.toml` (fallback: the `descriptions` table entry in
settings/repository-settings.json under the repository's name, the name without the owner, so an
entry survives a transfer). Either one overrides a root package's own description. A crate with no
description anywhere is refused; no boilerplate stands in for it.

A crate repository stands alone, so a description that names nife (nife, nifeos, nifefs) is
refused, as is one longer than GitHub's limit of 350 characters. The rule is a crate's rule: a program
carries the descriptions of the program it holds, and a `not-rust` repository is the organization's own
site, manifest or record, which says what it is for in its own words. `description(...,
standalone=False)` takes the exemption, and `file_findings` reads the `kinds` table to exempt exactly the
repositories whose profile is not a crate's.
The selftest also reads the real settings file, so a refused entry fails `script/lint` before it
reaches a repository.
"""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / 'settings' / 'repository-settings.json'
GITHUB_LIMIT = 350
NAMES_NIFE = re.compile(r'\bnife', re.IGNORECASE)


def refusal(text, standalone=True):
    """Why `text` may not be a repository's description, or None. `standalone` is the crate rule: a
    crate repository stands alone, and a program repository holds the program it describes."""
    if not isinstance(text, str) or not text.strip():
        return 'is empty'
    if standalone and NAMES_NIFE.search(text):
        return 'names nife; a crate repository stands alone'
    if len(text) > GITHUB_LIMIT:
        return f'is {len(text)} characters, over GitHub\'s limit of {GITHUB_LIMIT}'
    return None


def cargo_description(cargo_toml):
    """The root package's description in the text of a Cargo.toml, or None when the file has no root
    package or the package has none."""
    doc = tomllib.loads(cargo_toml)
    text = (doc.get('package') or {}).get('description')
    if isinstance(text, dict) and text.get('workspace') is True:
        text = ((doc.get('workspace') or {}).get('package') or {}).get('description')
    return text if isinstance(text, str) else None


def fetch_cargo_toml(repo):
    """The text of Cargo.toml on `repo`'s default branch, read through the GitHub API; ValueError
    when it cannot be read."""
    run = subprocess.run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw',
                          f'repos/{repo}/contents/Cargo.toml'], capture_output=True, text=True)
    if run.returncode != 0:
        why = run.stderr.strip().splitlines()[-1] if run.stderr.strip() else f'exit {run.returncode}'
        raise ValueError(f'cannot read Cargo.toml of {repo} on its default branch: {why}')
    return run.stdout


def description(settings, repo, cargo_toml, standalone=True):
    """The description for `repo` (owner/name or name), whose root Cargo.toml reads `cargo_toml`
    (a callable returning the text is accepted, so the file is read only when no entry overrides
    it); ValueError when it has none or it is refused. `standalone` is the crate rule."""
    name = repo.split('/')[-1]
    text = (settings.get('descriptions') or {}).get(name)
    if text is None:
        try:
            text = cargo_description(cargo_toml() if callable(cargo_toml) else cargo_toml)
        except (ValueError, OSError) as e:
            if standalone:
                raise
            raise ValueError(
                f'{name} has no entry in `descriptions`: a repository whose profile is not a '
                f'crate\'s declares its description in `.github/repository-settings.toml` '
                f'(fallback: the `descriptions` table), and its Cargo.toml cannot be read ({e})'
            ) from e
    if text is None:
        raise ValueError(f'{name} has no description: add `description` to the [package] table of its '
                         'Cargo.toml (a repository with no root package declares one in '
                         '`.github/repository-settings.toml`, or in the `descriptions` table as the fallback)')
    why = refusal(text, standalone)
    if why:
        raise ValueError(f'description of {name} {why}: {text!r}')
    return text


def non_crate_repositories(settings):
    """The names whose `kinds` row is not a crate profile, so their descriptions may name nife: a
    program holds its own program, and a `not-rust` repository is the organization's own site,
    manifest or record."""
    kinds = {k: v for k, v in (settings.get('kinds') or {}).items() if not k.startswith('_')}
    return {full.split('/')[-1] for full, profile in kinds.items()
            if profile in ('program', 'not-rust')}


def file_findings(settings):
    """Every refused description the settings file holds: each own entry, with the crate rule except
    for the entries whose repository's profile is not a crate's."""
    own = non_crate_repositories(settings)
    return [f'descriptions.{k} {why}' for k, v in (settings.get('descriptions') or {}).items()
            if not k.startswith('_') for why in [refusal(v, k not in own)] if why]


def selftest():
    settings = {'descriptions': {'own': 'A crate with its own words'}}
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    def refused(name, s, repo, cargo, needle):
        nonlocal ok
        try:
            description(s, repo, cargo)
            ok = False
            print(f'FAIL {name}: accepted')
        except ValueError as e:
            if needle not in str(e):
                ok = False
                print(f'FAIL {name}: refused for another reason: {e}')

    def pkg(text):
        return f'[package]\nname = "x"\ndescription = {json.dumps(text)}\n'

    expect('the package description', description(settings, 'org/some', pkg('Does a thing')), 'Does a thing')
    expect('read once, only when needed', description(settings, 'some', lambda: pkg('Lazy')), 'Lazy')
    expect('an own entry wins over the package', description(settings, 'org/own', pkg('Cargo words')),
           'A crate with its own words')
    expect('an own entry needs no Cargo.toml', description(settings, 'org/own', lambda: 1 / 0),
           'A crate with its own words')
    expect('a workspace description is inherited',
           description(settings, 'org/ws', '[workspace.package]\ndescription = "Shared"\n'
                       '[package]\nname = "x"\ndescription.workspace = true\n'), 'Shared')
    refused('a virtual workspace without an entry', settings, 'org/virt',
            '[workspace]\nmembers = ["a"]\n', 'no description')
    refused('a package without a description', settings, 'org/bare', '[package]\nname = "x"\n',
            'no description')
    refused('an empty description', settings, 'org/x', pkg('  '), 'is empty')
    for word in ('nife', 'nifeos', 'Nifeos', 'NIFEFS'):
        refused(f'a package naming {word}', settings, 'org/x', pkg(f'from {word}'), 'names nife')
        refused(f'an own entry naming {word}', {'descriptions': {'x': f'from {word}'}}, 'org/x', '',
                'names nife')
    expect('knife is not nife', refusal('a knife'), None)
    expect('manifest is not nife', refusal('the manifest that pins each component'), None)
    refused('over the limit', settings, 'org/x', pkg('x' * (GITHUB_LIMIT + 1)), 'over GitHub')
    refused('empty own entry', {'descriptions': {'x': ' '}}, 'org/x', '', 'is empty')
    expect('a bad own entry is a finding', file_findings({'descriptions': {'_readme': 'nife', 'x': 'nife'}}),
           ['descriptions.x names nife; a crate repository stands alone'])
    program = {'descriptions': {'prog': 'The nife kernel'},
               'kinds': {'o/prog': 'program', 'o/crate': 'published-crate'}}
    expect('a program entry may name nife', file_findings(program), [])
    not_rust = {'descriptions': {'site': 'The website at nifeos.org'},
                'kinds': {'o/site': 'not-rust'}}
    expect('a not-rust entry may name nife', file_findings(not_rust), [])
    expect('a program entry is read for a program', description(program, 'o/prog', '', standalone=False),
           'The nife kernel')
    expect('a not-rust entry needs no Cargo.toml',
           description(not_rust, 'o/site', lambda: 1 / 0, standalone=False), 'The website at nifeos.org')
    try:
        description({'descriptions': {}}, 'o/site',
                    lambda: (_ for _ in ()).throw(ValueError('gh: Not Found (HTTP 404)')),
                    standalone=False)
        ok = False
        print('FAIL a not-rust repository without an entry: accepted')
    except ValueError as e:
        if 'has no entry in `descriptions`' not in str(e):
            ok = False
            print(f'FAIL a not-rust repository without an entry: refused for another reason: {e}')
    expect('the same entry is refused under the crate rule', file_findings(
        {'descriptions': {'prog': 'The nife kernel'}, 'kinds': {'o/prog': 'published-crate'}}),
        ['descriptions.prog names nife; a crate repository stands alone'])
    real = file_findings(json.loads(SETTINGS.read_text()))
    expect('the real settings file', real, [])
    print('settings_description selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
