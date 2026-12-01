#!/usr/bin/env python3
"""Bind a crate's trusted publisher on crates.io right after its first publish, then refuse tokens.

    python3 helpers/trusted_publishing.py bind CRATE REPOSITORY WORKFLOW_REF ENVIRONMENT [--dry-run]
    python3 helpers/trusted_publishing.py --selftest

REPOSITORY is `owner/name`; WORKFLOW_REF is the caller's `github.workflow_ref`
(`owner/name/.github/workflows/release.yml@refs/heads/main`), whose file name is the workflow
crates.io trusts. In a reusable workflow, `github.workflow_ref` names the caller's workflow, which is
also the `workflow_ref` claim crates.io checks in the OIDC token. The token comes from the
CRATES_IO_TOKEN environment variable, or, when that is unset and the terminal is interactive, from a
prompt that does not echo. It is never printed, never put on a command line, and masked in the
Actions log.

`bind` does two things, in order, and fails on anything it does not expect:

1. It lists the crate's GitHub trusted-publishing configurations
   (`GET /api/v1/trusted_publishing/github_configs?crate=CRATE`). When one already names this
   repository, workflow file and environment, it creates nothing; otherwise it creates one
   (`POST /api/v1/trusted_publishing/github_configs`). crates.io keeps no uniqueness on these rows,
   so a second POST would add a duplicate rather than refuse, and the list is what makes a rerun
   safe. A create refused with a detail that says the configuration already exists also counts as
   done.
2. It sets the crate to trusted publishing only (`PATCH /api/v1/crates/CRATE` with
   `{"crate": {"trustpub_only": true}}`), after which crates.io refuses a publish of the crate with
   any API token, this one included. Setting it when it is already set changes nothing.

All three calls need a token with the `trusted-publishing` endpoint scope and a crate scope that
matches CRATE (the API description's EndpointScope enum, and crates.io's handlers for the three
routes). The token's owner must own the crate, have a verified email address and a linked GitHub
account; crates.io refuses the create otherwise.

`--dry-run` prints the requests `bind` would send, with their bodies, and calls nothing.
"""

import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = 'https://crates.io/api/v1/'
AGENT = 'crate-workflows (https://github.com/partsfoundry/crate-workflows)'
TOKEN_VARIABLE = 'CRATES_IO_TOKEN'


class Refused(Exception):
    """crates.io answered with something `bind` does not accept; the message says what."""


def workflow_filename(workflow_ref):
    """`owner/name/.github/workflows/release.yml@refs/heads/main` -> `release.yml`."""
    path = workflow_ref.split('@', 1)[0]
    marker = '/.github/workflows/'
    if marker not in path:
        raise Refused(f'{workflow_ref!r} is not a workflow ref (owner/name/.github/workflows/FILE@REF)')
    name = path.split(marker, 1)[1]
    if not name or '/' in name:
        raise Refused(f'{workflow_ref!r} names no workflow file directly under .github/workflows')
    return name


def split_repository(repository):
    owner, sep, name = repository.partition('/')
    if not sep or not owner or not name or '/' in name:
        raise Refused(f'{repository!r} is not owner/name')
    return owner, name


def config_body(crate, repository, workflow_ref, environment):
    owner, name = split_repository(repository)
    return {'github_config': {
        'crate': crate,
        'repository_owner': owner,
        'repository_name': name,
        'workflow_filename': workflow_filename(workflow_ref),
        'environment': environment,
    }}


TRUSTED_ONLY_BODY = {'crate': {'trustpub_only': True}}


def http(method, url, token, body=None, opener=urllib.request.urlopen):
    """(status, parsed JSON or None). Every HTTP status comes back; only a transport failure raises."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {'User-Agent': AGENT, 'Accept': 'application/json', 'Authorization': token}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with opener(req, timeout=30) as resp:
            return resp.status, _json(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, _json(e.read())


def _json(raw):
    try:
        return json.loads(raw or b'null')
    except ValueError:
        return None


def _details(payload):
    if isinstance(payload, dict):
        errors = payload.get('errors')
        if isinstance(errors, list):
            return '; '.join(str(e.get('detail', e)) if isinstance(e, dict) else str(e) for e in errors)
    return repr(payload)


def _same(config, wanted):
    """crates.io stores the owner as GitHub spells it, and GitHub names compare without case."""
    return (config.get('repository_owner', '').lower() == wanted['repository_owner'].lower()
            and config.get('repository_name', '').lower() == wanted['repository_name'].lower()
            and config.get('workflow_filename') == wanted['workflow_filename']
            and config.get('environment') == wanted['environment'])


def bind(crate, repository, workflow_ref, environment, token, send=http, say=print):
    """Create the configuration unless it exists, then set trusted publishing only. Raises Refused."""
    body = config_body(crate, repository, workflow_ref, environment)
    wanted = body['github_config']
    quoted = urllib.parse.quote(crate, safe='')

    status, payload = send('GET', API + 'trusted_publishing/github_configs?crate=' + quoted, token)
    if status != 200 or not isinstance(payload, dict) or not isinstance(payload.get('github_configs'), list):
        raise Refused(f'listing the trusted publishers of {crate} answered {status}: {_details(payload)}')
    existing = [c for c in payload['github_configs'] if isinstance(c, dict) and _same(c, wanted)]
    if existing:
        say(f'==> {crate}: a trusted publisher for {repository} {wanted["workflow_filename"]} '
            f'(environment {environment}) already exists (id {existing[0].get("id")}); creating none')
    else:
        status, payload = send('POST', API + 'trusted_publishing/github_configs', token, body)
        if status == 200 and isinstance(payload, dict) and isinstance(payload.get('github_config'), dict):
            say(f'==> {crate}: trusted publisher created for {repository} {wanted["workflow_filename"]} '
                f'(environment {environment}, id {payload["github_config"].get("id")})')
        elif 400 <= status < 500 and 'already exists' in _details(payload).lower():
            say(f'==> {crate}: crates.io says the trusted publisher already exists ({_details(payload)})')
        else:
            raise Refused(f'creating the trusted publisher of {crate} answered {status}: {_details(payload)}')

    status, payload = send('PATCH', API + 'crates/' + quoted, token, TRUSTED_ONLY_BODY)
    crate_view = payload.get('crate') if isinstance(payload, dict) else None
    if status != 200 or not isinstance(crate_view, dict) or crate_view.get('trustpub_only') is not True:
        raise Refused(f'setting {crate} to trusted publishing only answered {status}: {_details(payload)}')
    say(f'==> {crate}: trusted publishing only; crates.io now refuses a publish with an API token')


def plan(crate, repository, workflow_ref, environment, say=print):
    """The dry run: the same requests, printed, none sent."""
    body = config_body(crate, repository, workflow_ref, environment)
    quoted = urllib.parse.quote(crate, safe='')
    say(f'==> after a first publish with the token, the publish job would bind {crate} (nothing is sent now):')
    say(f'    GET   {API}trusted_publishing/github_configs?crate={quoted}')
    say(f'    POST  {API}trusted_publishing/github_configs (unless that list already holds it)')
    say(f'          {json.dumps(body, sort_keys=True)}')
    say(f'    PATCH {API}crates/{quoted}')
    say(f'          {json.dumps(TRUSTED_ONLY_BODY, sort_keys=True)}')
    say('    with the first-publish token, which needs the trusted-publishing scope for this crate.')


def read_token(environ=os.environ, stdin=sys.stdin, ask=getpass.getpass):
    token = environ.get(TOKEN_VARIABLE, '')
    if not token and stdin.isatty():
        token = ask('crates.io token (not echoed): ')
    token = token.strip()
    if not token:
        raise Refused(f'no token: set {TOKEN_VARIABLE}, or run this in a terminal to be asked for it')
    if environ.get('GITHUB_ACTIONS') == 'true':
        # A workflow command the runner consumes; it does not show the value in the log.
        print(f'::add-mask::{token}')
    return token


def selftest():
    ok = True

    def check(label, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {label}: expected {want!r}, got {got!r}')

    ref = 'partsfoundry/demo/.github/workflows/release.yml@refs/heads/main'
    check('the caller workflow file', workflow_filename(ref), 'release.yml')
    for bad in ['release.yml', 'o/n/.github/workflows/@refs/heads/main', 'o/n/.github/workflows/a/b.yml@x']:
        try:
            workflow_filename(bad)
            check(f'refuses workflow ref {bad!r}', 'accepted', 'refused')
        except Refused:
            pass
    for bad in ['demo', 'a/', '/b', 'a/b/c']:
        try:
            split_repository(bad)
            check(f'refuses repository {bad!r}', 'accepted', 'refused')
        except Refused:
            pass
    body = config_body('demo', 'partsfoundry/demo', ref, 'crates-io')
    check('the create body follows the API description', body, {'github_config': {
        'crate': 'demo', 'repository_owner': 'partsfoundry', 'repository_name': 'demo',
        'workflow_filename': 'release.yml', 'environment': 'crates-io'}})

    def server(answers):
        """A fake crates.io: one (status, payload) per expected call, in order, recording each call."""
        calls = []

        def send(method, url, token, body=None):
            calls.append((method, url, token, body))
            if not answers:
                raise AssertionError(f'unexpected call {method} {url}')
            return answers.pop(0)
        return send, calls

    created = (200, {'github_config': {'id': 7, **body['github_config']}})
    patched = (200, {'crate': {'name': 'demo', 'trustpub_only': True}})
    empty = (200, {'github_configs': [], 'meta': {'total': 0, 'next_page': None}})
    quiet = [].append

    send, calls = server([empty, created, patched])
    bind('demo', 'partsfoundry/demo', ref, 'crates-io', 'TOKEN-VALUE-1', send=send, say=quiet)
    check('a fresh crate: list, create, patch', [(m, u) for m, u, _, _ in calls], [
        ('GET', API + 'trusted_publishing/github_configs?crate=demo'),
        ('POST', API + 'trusted_publishing/github_configs'),
        ('PATCH', API + 'crates/demo')])
    check('every call carries the token', {t for _, _, t, _ in calls}, {'TOKEN-VALUE-1'})
    check('the create sends the body', calls[1][3], body)
    check('the patch sends trustpub_only in the crate object', calls[2][3], {'crate': {'trustpub_only': True}})

    same = dict(body['github_config'], id=3, repository_owner='PartsFoundry', repository_owner_id=1,
                created_at='2026-12-01T00:00:00Z')
    send, calls = server([(200, {'github_configs': [same], 'meta': {'total': 1, 'next_page': None}}), patched])
    bind('demo', 'partsfoundry/demo', ref, 'crates-io', 'TOKEN-VALUE-1', send=send, say=quiet)
    check('an existing match: no create, still patch', [m for m, _, _, _ in calls], ['GET', 'PATCH'])

    other_env = dict(same, environment=None)
    send, calls = server([(200, {'github_configs': [other_env], 'meta': {'total': 1, 'next_page': None}}),
                          created, patched])
    bind('demo', 'partsfoundry/demo', ref, 'crates-io', 'TOKEN-VALUE-1', send=send, say=quiet)
    check('a configuration for another environment is not this one', [m for m, _, _, _ in calls],
          ['GET', 'POST', 'PATCH'])

    send, calls = server([empty, (400, {'errors': [{'detail': 'This configuration already exists'}]}), patched])
    bind('demo', 'partsfoundry/demo', ref, 'crates-io', 'TOKEN-VALUE-1', send=send, say=quiet)
    check('an "already exists" refusal counts as done', [m for m, _, _, _ in calls], ['GET', 'POST', 'PATCH'])

    def refused(label, answers, needle):
        send, _ = server(list(answers))
        try:
            bind('demo', 'partsfoundry/demo', ref, 'crates-io', 'TOKEN-VALUE-1', send=send, say=quiet)
            check(label, 'accepted', 'refused')
        except Refused as e:
            check(f'{label} says why', needle in str(e), True)
            check(f'{label} never shows the token', 'TOKEN-VALUE-1' in str(e), False)

    refused('a list refused for scope', [(403, {'errors': [{'detail': 'scope'}]})], 'listing')
    refused('a list that is not a list', [(200, {'nothing': 1})], 'listing')
    refused('a create at the configuration limit',
            [empty, (409, {'errors': [{'detail': 'maximum number of GitHub Trusted Publishing configurations'}]})],
            'maximum number')
    refused('a create refused for a missing GitHub link',
            [empty, (400, {'errors': [{'detail': 'Must have a linked GitHub account'}]})], 'linked GitHub')
    refused('a create that fails on the server', [empty, (503, None)], 'creating')
    refused('a patch refused', [empty, created, (403, {'errors': [{'detail': 'only owners'}]})], 'only owners')
    refused('a patch that does not set the flag', [empty, created, (200, {'crate': {'trustpub_only': False}})],
            'trusted publishing only')

    printed = []
    plan('demo', 'partsfoundry/demo', ref, 'crates-io', say=printed.append)
    text = '\n'.join(printed)
    check('the dry run names the create body', json.dumps(body, sort_keys=True) in text, True)
    check('the dry run names the patch', 'PATCH ' + API + 'crates/demo' in text, True)

    class Tty:
        def __init__(self, tty):
            self.tty = tty

        def isatty(self):
            return self.tty
    check('token from the environment', read_token({TOKEN_VARIABLE: ' t1\n'}, Tty(True), lambda _: 'x'), 't1')
    check('token from the prompt', read_token({}, Tty(True), lambda _: 't2'), 't2')
    try:
        read_token({}, Tty(False), lambda _: 't3')
        check('no token and no terminal', 'accepted', 'refused')
    except Refused:
        pass

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"ok": true}'
    seen = []

    def opener(req, timeout):
        seen.append(req)
        return Response()
    check('http parses the answer', http('PATCH', API + 'crates/demo', 'TOKEN-VALUE-1', TRUSTED_ONLY_BODY, opener=opener),
          (200, {'ok': True}))
    req = seen[0]
    check('http sends the user agent', req.get_header('User-agent'), AGENT)
    check('http sends the token as the authorization header', req.get_header('Authorization'), 'TOKEN-VALUE-1')
    check('http sends JSON', req.get_header('Content-type'), 'application/json')
    check('http uses the method', req.get_method(), 'PATCH')

    def failing(req, timeout):
        import io
        raise urllib.error.HTTPError(req.full_url, 404, 'Not Found', {},
                                     io.BytesIO(b'{"errors": [{"detail": "crate not found"}]}'))
    check('http returns an error status rather than raising',
          http('GET', API + 'x', 'TOKEN-VALUE-1', opener=failing), (404, {'errors': [{'detail': 'crate not found'}]}))

    print('trusted_publishing selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    args = [a for a in argv[1:] if a != '--dry-run']
    if len(args) != 5 or args[0] != 'bind':
        print(__doc__, file=sys.stderr)
        return 2
    _, crate, repository, workflow_ref, environment = args
    try:
        if '--dry-run' in argv[1:]:
            plan(crate, repository, workflow_ref, environment)
            return 0
        bind(crate, repository, workflow_ref, environment, read_token())
    except Refused as e:
        print(f'trusted_publishing: {e}', file=sys.stderr)
        return 1
    except OSError as e:
        print(f'trusted_publishing: could not reach crates.io ({e})', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
