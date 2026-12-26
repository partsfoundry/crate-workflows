"""The homepage a crate repository carries: its own site, or its documented crate, or nothing.

    python3 settings_homepage.py --selftest

The rule (ruled 2026-12-19 UTC, tracked as #402): a repository named in the explicit `own_sites`
table in settings/repository-settings.json takes that URL; otherwise a package on crates.io whose
`repository` field names this repository takes `https://docs.rs/<package>`; every other repository
takes the empty homepage, which is the value GitHub shows for none. An own site is declared, never
parsed from a description. script/check-settings reports every homepage that differs from the rule,
naming whose crate a wrong docs.rs link is; script/apply-settings sets it, including the empty
string that clears a wrong docs.rs link.

The lookup treats trouble reaching crates.io as no answer: `crates_io` raises `LookupUnavailable`
on a non-404 HTTP answer, a network error, a timeout, unreadable JSON or an answer that carries no
crate, and the caller prints a notice and skips the homepage for that run. HTTP 404 is an answer:
crates.io has no crate of that name. An empty `repository` field is an answer too: the crate names
no repository.

Name: provisional, from the homepage rule lane (#402). The `own_sites` key is provisional too.
"""

import collections
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / 'settings' / 'repository-settings.json'
API = 'https://crates.io/api/v1/crates/'
AGENT = 'partsfoundry-crate-workflows settings census'
DOCS = 'https://docs.rs/'
# A GitHub repository URL: an http or https scheme, the host with an optional `www.`, then exactly
# two path segments, with a trailing `/` and `.git` stripped. Case is preserved for the slug.
GITHUB = re.compile(r'^https?://(?:www\.)?github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$', re.IGNORECASE)
# An https URL with no whitespace, the form every own site takes.
URL = re.compile(r'^https://[^\s]+$')


class LookupUnavailable(Exception):
    """crates.io could not answer whether it has a crate, or which repository the crate names."""


def _unavailable(name, cause):
    """The exception for one unanswered lookup, naming the crate and the cause."""
    return LookupUnavailable(f'crates.io could not answer about `{name}`: {cause}')


def crates_io(name):
    """(present, repository) for crates.io's answer about `name`; LookupUnavailable when the
    question could not be answered. A 404 is an answer: the crate is absent. Any other answer is
    read for its `repository` field, a nonempty string or None. The call goes through the
    `urllib.request` module attribute so the end-to-end selftest can stub the transport."""
    request = urllib.request.Request(API + name, headers={'User-Agent': AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            body = answer.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return (False, None)
        raise _unavailable(name, f'HTTP {e.code}') from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise _unavailable(name, f'the request failed ({e})') from e
    try:
        answered = json.loads(body)
    except ValueError as e:
        raise _unavailable(name, f'unreadable JSON ({e})') from e
    crate = answered.get('crate') if isinstance(answered, dict) else None
    if not isinstance(crate, dict):
        raise _unavailable(name, 'the answer carries no crate')
    repository = crate.get('repository')
    return (True, repository if isinstance(repository, str) and repository else None)


def github_slug(url):
    """`owner/name` for a GitHub repository URL, its trailing `/` and `.git` stripped, preserving
    case; None for any other URL. `www.github.com` is accepted, and a comparison is
    case-insensitive."""
    if not isinstance(url, str):
        return None
    match = GITHUB.match(url.strip())
    return f'{match.group(1)}/{match.group(2)}' if match else None


def own_site(settings, repo):
    """The declared own-site URL for `repo`, keyed by the repository name alone (as in
    `descriptions` and `extra_topics`), else None."""
    entry = (settings.get('own_sites') or {}).get(repo.split('/')[-1])
    return entry if isinstance(entry, str) and entry else None


Verdict = collections.namedtuple('Verdict', 'homepage detail notice')


def expected(settings, repo, crate, lookup=crates_io):
    """The homepage the rule gives `repo` for the package `crate`, with the detail that says whose
    crate it is, or a notice when crates.io could not be asked. An own site is answered without a
    lookup."""
    site = own_site(settings, repo)
    if site is not None:
        return Verdict(site, 'declared in .github/repository-settings.toml (fallback: declared in own_sites)', None)
    try:
        present, repository = lookup(crate)
    except LookupUnavailable as e:
        return Verdict(None, None,
                       f'could not ask crates.io about `{crate}` ({e}); '
                       'the homepage is not judged this run')
    if not present:
        return Verdict('', f'crates.io has no crate named `{crate}`', None)
    if repository is None:
        return Verdict('', f'crates.io crate `{crate}` names no repository', None)
    slug = github_slug(repository)
    if slug is not None and slug.lower() == repo.lower():
        return Verdict(DOCS + crate, f'crates.io crate `{crate}` names {slug}', None)
    if slug is not None:
        return Verdict('', f'crates.io crate `{crate}` belongs to {slug}', None)
    return Verdict('', f'crates.io crate `{crate}` is from {repository}, not this repository', None)


def _docs_crate(live):
    """The crate name in a `https://docs.rs/` homepage, or None when the value is no such link."""
    if not isinstance(live, str) or not live.startswith(DOCS):
        return None
    name = live[len(DOCS):].split('/', 1)[0]
    return name or None


def _named_crate(name, repo, lookup):
    """How the crate `name` relates to `repo`, for a wrong docs.rs link; LookupUnavailable when the
    question could not be answered."""
    present, repository = lookup(name)
    if not present:
        return f'crates.io has no crate named `{name}`'
    if repository is None:
        return f'crates.io crate `{name}` names no repository'
    slug = github_slug(repository)
    if slug is not None and slug.lower() == repo.lower():
        return f'crates.io crate `{name}` names this repository'
    if slug is not None:
        return f'crates.io crate `{name}` belongs to {slug}'
    return f'crates.io crate `{name}` is from {repository}'


def differences(settings, repo, live, crate, lookup=crates_io):
    """(findings, notice) for a live homepage (None reads as "") against the rule. A finding is
    empty or one string; a notice means nothing was judged. A wrong docs.rs link is named by whose
    crate it is, which is the case that fails by name."""
    got = '' if live is None else live
    verdict = expected(settings, repo, crate, lookup)
    if verdict.homepage == got:
        return ([], None)
    if verdict.notice is not None:
        return ([], verdict.notice)
    finding = f'metadata.homepage: the rule says {verdict.homepage!r}, repository has {got!r}'
    link = _docs_crate(got)
    if link is None:
        return ([finding], None)
    if link == crate and verdict.detail != 'declared in .github/repository-settings.toml (fallback: declared in own_sites)':
        return ([f'{finding}; {verdict.detail}'], None)
    try:
        detail = _named_crate(link, repo, lookup)
    except LookupUnavailable as e:
        return ([finding], f'could not ask crates.io about `{link}` ({e}); the crate the link '
                           'names is not judged this run')
    return ([f'{finding}; {detail}'], None)


def file_findings(settings):
    """Every refused entry in the `own_sites` table: a key that names an owner, or a value that is
    not an https URL."""
    out = []
    for name, url in (settings.get('own_sites') or {}).items():
        if name.startswith('_'):
            continue
        if '/' in name:
            out.append(f'own_sites.{name} names an owner; the key is the repository name alone')
        if not isinstance(url, str) or not URL.fullmatch(url):
            out.append(f'own_sites.{name} holds {url!r}, which is not an https URL')
    return out


def selftest():
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    def answers(table):
        def lookup(name):
            value = table[name] if name in table else (False, None)
            if isinstance(value, Exception):
                raise value
            return value
        return lookup

    def never(name):
        raise AssertionError(f'crates.io was asked about `{name}`, which the own site answers')

    for name, url, want in (
            ('a GitHub URL', 'https://github.com/o/r', 'o/r'),
            ('www and a .git suffix', 'https://www.github.com/O/R.git', 'O/R'),
            ('a trailing slash', 'https://github.com/o/r/', 'o/r'),
            ('another host', 'https://gitlab.com/o/r', None),
            ('no repository', 'https://github.com/o', None),
            ('not a URL', 'o/r', None)):
        expect(f'github_slug, {name}', github_slug(url), want)

    sites = {'own_sites': {'theirsite': 'https://theirsite.example'}}
    expect('an own site is keyed by name alone', own_site(sites, 'o/theirsite'),
           'https://theirsite.example')

    cases = (
        ('ours-published reads back', 'o/r', 'https://docs.rs/r', 'r',
         {'r': (True, 'https://www.GitHub.com/O/R.git')}, 0, None, None),
        ('ours-published with an empty live value is drift', 'o/r', '', 'r',
         {'r': (True, 'https://github.com/o/r')}, 1, None, 'https://docs.rs/r'),
        ('an absent crate with an empty live value reads back', 'o/r', None, 'r', {}, 0, None, None),
        ('an own site reads back without asking crates.io', 'o/theirsite',
         'https://theirsite.example', 'theirsite', never, 0, None, None),
        ('own-site drift', 'o/theirsite', 'https://other.example', 'theirsite', {}, 1, None, None),
        ('a wrong owner is named for ext4', 'nifeos/ext4', 'https://docs.rs/ext4', 'ext4',
         {'ext4': (True, 'https://github.com/FauxFaux/ext4-rs')}, 1, None, 'FauxFaux/ext4-rs'),
        ('a wrong owner is named for rsext4', 'partsfoundry/rsext4', 'https://docs.rs/rsext4',
         'rsext4', {'rsext4': (True, 'https://github.com/Starry-OS/rsext4')}, 1, None,
         'Starry-OS/rsext4'),
        ('a docs link to a missing crate names it', 'o/r', 'https://docs.rs/ghost', 'r',
         {'ghost': (False, None)}, 1, None, 'ghost'),
        ('a nonempty live value where the rule says empty is drift', 'o/r', 'https://example.org',
         'r', {}, 1, None, None),
        ('null reads as empty', 'o/r', None, 'r', {}, 0, None, None),
        ('a crate that names no repository and an empty live value reads back', 'o/r', '', 'r',
         {'r': (True, None)}, 0, None, None),
        ('a docs link to a crate that names no repository is named', 'o/r', 'https://docs.rs/r',
         'r', {'r': (True, None)}, 1, None, 'names no repository'),
        ('unreachable crates.io is a notice naming the crate', 'o/r', 'https://docs.rs/r', 'r',
         {'r': LookupUnavailable('crates.io could not answer about `r`: HTTP 500')}, 0, 'r', None),
    )
    for name, repo, live, crate, table, count, notice_has, finding_has in cases:
        lookup = table if callable(table) else answers(table)
        findings, notice = differences(sites, repo, live, crate, lookup)
        if len(findings) != count:
            ok = False
            print(f'FAIL {name}: expected {count} finding(s), got {findings}')
        if (notice is not None) != (notice_has is not None):
            ok = False
            print(f'FAIL {name}: notice {notice!r}, wanted one that says {notice_has!r}')
        elif notice_has is not None and notice_has not in (notice or ''):
            ok = False
            print(f'FAIL {name}: notice does not name {notice_has!r}: {notice}')
        if finding_has is not None and not any(finding_has in f for f in findings):
            ok = False
            print(f'FAIL {name}: a finding does not name {finding_has!r}: {findings}')

    for name, settings, count in (
            ('a bad URL', {'own_sites': {'x': 'http://x.example'}}, 1),
            ('a key with an owner', {'own_sites': {'o/x': 'https://x.example'}}, 1),
            ('a non-string value', {'own_sites': {'x': ['https://x.example']}}, 1),
            ('a readme key is skipped', {'own_sites': {'_readme': 'words', 'x': 'https://x.example'}}, 0),
            ('the real settings file', json.loads(SETTINGS.read_text()), 0)):
        found = file_findings(settings)
        expect(f'file_findings, {name}', len(found), count)
    print('settings_homepage selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(selftest() if sys.argv[1:] == ['--selftest'] else 2)
