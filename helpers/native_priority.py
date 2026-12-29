#!/usr/bin/env python3
"""An issue's Priority level is the native GitHub Priority field, not a line in its text.

    helpers/native_priority.py --selftest

The issue forms ask no Priority question and the helper issue bodies write no Priority heading or
line: the level lives in the organization's single-select `Priority` issue field alone. This
helper sets that field on an issue and posts the record comment that says why, so a reader of the
issue can see who set the level and on whose behalf. It never edits the issue body.

`set_priority` takes the helpers' REST-style `api` callable `(method, path, body)`: a GraphQL query
finds the `Priority` field and the option whose name lowercases to the level, a `setIssueFieldValue`
mutation sets it, and a comment on the issue records the change.

Name: provisional, minted 2026-12-29 (UTC) in nifeos/agent_workflow#822.
"""
import sys

PRIORITY_QUERY = '''query($owner: String!, $name: String!, $number: Int!) {
  organization(login: $owner) {
    issueFields(first: 100) {
      nodes { ... on IssueFieldSingleSelect { id name options { id name } } }
    }
  }
  repository(owner: $owner, name: $name) {
    issue(number: $number) { id }
  }
}'''
SET_PRIORITY_MUTATION = '''mutation($issue: ID!, $field: ID!, $option: ID!) {
  setIssueFieldValue(input: {issueId: $issue, issueFields: [{fieldId: $field, singleSelectOptionId: $option}]}) { issue { id } }
}'''


class ApiError(Exception):
    """The API answered without the Priority field or option, or with a malformed answer."""


def set_priority(api, repo, number, level, reason):
    """Set the issue's native `Priority` field to `level` and post the record comment."""
    owner, _, name = repo.partition('/')
    if not owner or not name:
        raise ApiError(f'{repo}: not an OWNER/NAME repository')
    answer = api('POST', 'graphql', {
        'query': PRIORITY_QUERY,
        'variables': {'owner': owner, 'name': name, 'number': number}})
    try:
        data = answer['data'] if isinstance(answer, dict) and 'data' in answer else answer
        nodes = data['organization']['issueFields']['nodes']
        issue_id = data['repository']['issue']['id']
        if not isinstance(nodes, list) or not isinstance(issue_id, str) or not issue_id:
            raise TypeError
    except (KeyError, TypeError):
        raise ApiError(f'{repo}#{number}: malformed GraphQL answer for the Priority field')
    field = next((node for node in nodes
                  if isinstance(node, dict) and node.get('name') == 'Priority'), None)
    if field is None:
        raise ApiError(f'{repo}: the organization has no Priority field')
    field_id = field.get('id')
    options = field.get('options')
    if not isinstance(field_id, str) or not field_id or not isinstance(options, list):
        raise ApiError(f'{repo}#{number}: malformed Priority field answer')
    option = next((item for item in options
                   if isinstance(item, dict) and isinstance(item.get('name'), str)
                   and item['name'].lower() == level.lower()), None)
    if option is None:
        raise ApiError(f'{repo}: the Priority field has no option {level}')
    option_id = option.get('id')
    if not isinstance(option_id, str) or not option_id:
        raise ApiError(f'{repo}#{number}: malformed Priority option answer')
    api('POST', 'graphql', {
        'query': SET_PRIORITY_MUTATION,
        'variables': {'issue': issue_id, 'field': field_id, 'option': option_id}})
    comment = f'Priority set to {level}: {reason}'
    if not comment.endswith('.'):
        comment += '.'
    api('POST', f'repos/{repo}/issues/{number}/comments', {'body': comment})


def selftest():
    """Prove the query, mutation, record comment and refusals over a fake API; print the count."""
    failures = []
    cases = [0]

    def want(condition, message):
        cases[0] += 1
        if not condition:
            failures.append(message)
            print(f'native_priority selftest: {message}', file=sys.stderr)

    options = [{'id': 'OPT_URGENT', 'name': 'Urgent'},
               {'id': 'OPT_HIGH', 'name': 'High'},
               {'id': 'OPT_MEDIUM', 'name': 'Medium'},
               {'id': 'OPT_LOW', 'name': 'Low'}]
    field = {'id': 'FIELD_PRIORITY', 'name': 'Priority', 'options': options}

    def answer(nodes):
        return {'data': {
            'organization': {'issueFields': {'nodes': nodes}},
            'repository': {'issue': {'id': 'I_o/r#7'}}}}

    def fake(nodes):
        calls = []

        def api(method, path, body=None):
            calls.append((method, path, body))
            if method == 'POST' and path == 'graphql':
                if body['query'] == PRIORITY_QUERY:
                    return answer(nodes)
                if body['query'] == SET_PRIORITY_MUTATION:
                    return {}
                raise ApiError(f'unexpected query: {body["query"]}')
            if method == 'POST':
                return {'id': 1}
            raise ApiError(f'unexpected call: {method} {path}')

        return api, calls

    api, calls = fake([{}, field])
    set_priority(api, 'o/r', 7, 'medium', 'filed by the test')
    want(len(calls) == 3, f'the call sequence must be query, mutation, comment, got {calls}')
    want(len(calls) > 0 and calls[0][:2] == ('POST', 'graphql')
         and calls[0][2]['query'] == PRIORITY_QUERY
         and calls[0][2]['variables'] == {'owner': 'o', 'name': 'r', 'number': 7},
         f'the query must name the owner, name and number, got {calls[:1]}')
    want(len(calls) > 1 and calls[1][:2] == ('POST', 'graphql')
         and calls[1][2]['query'] == SET_PRIORITY_MUTATION
         and calls[1][2]['variables'] == {'issue': 'I_o/r#7', 'field': 'FIELD_PRIORITY',
                                          'option': 'OPT_MEDIUM'},
         f'the mutation must carry the issue, field and Medium option, got {calls[1:2]}')
    want(len(calls) > 2
         and calls[2] == ('POST', 'repos/o/r/issues/7/comments',
                          {'body': 'Priority set to medium: filed by the test.'}),
         f'the record comment must follow the mutation, got {calls[2:3]}')

    api, calls = fake([])
    try:
        set_priority(api, 'o/r', 7, 'medium', 'no field')
        want(False, 'a missing Priority field must raise ApiError')
    except ApiError as e:
        want('Priority field' in str(e),
             f'a missing Priority field error must name the field, got {e}')
        want(len(calls) == 1, 'a missing field must stop before mutation and comment')

    api, calls = fake([{'id': 'FIELD_PRIORITY', 'name': 'Priority',
                        'options': [{'id': 'OPT_LOW', 'name': 'Low'}]}])
    try:
        set_priority(api, 'o/r', 7, 'medium', 'no option')
        want(False, 'a missing Priority option must raise ApiError')
    except ApiError as e:
        want('no option medium' in str(e),
             f'a missing option error must name the missing option, got {e}')
        want(len(calls) == 1, 'a missing option must stop before mutation and comment')

    def malformed(method, path, body=None):
        return {'data': {'organization': {'issueFields': {'nodes': [field]}}}}

    try:
        set_priority(malformed, 'o/r', 7, 'medium', 'malformed')
        want(False, 'a malformed answer must raise ApiError')
    except ApiError as e:
        want('malformed' in str(e), f'a malformed answer error must say so, got {e}')

    print(f'native_priority selftest: {cases[0]} cases pass')
    return 1 if failures else 0


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
