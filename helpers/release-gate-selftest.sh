#!/bin/sh
# shellcheck shell=sh
#
# helpers/release-gate-selftest.sh: helpers/release-gate.jq accepts a green push or dispatch run on
# main at the released commit and refuses every run that differs from one in a single field.

set -eu
cd "$(dirname "$0")"

verdict() {
	jq -n --argjson changed "$1" '{workflow_runs: [{status: "completed", conclusion: "success",
		head_sha: "a1", head_branch: "main", event: "push"} + $changed]}' |
		jq --arg sha a1 -f release-gate.jq
}

expect() {
	got="$(verdict "$2")"
	[ "$got" = "$1" ] || {
		echo "release-gate selftest: $2 gave $got, expected $1" >&2
		exit 1
	}
}

expect true '{}'
expect true '{"event":"workflow_dispatch"}'
expect false '{"event":"pull_request"}'
expect false '{"event":"schedule"}'
expect false '{"event":"workflow_dispatch","head_branch":"lane/x"}'
expect false '{"head_branch":"lane/x"}'
expect false '{"head_branch":null}'
expect false '{"head_sha":"b2"}'
expect false '{"event":"workflow_dispatch","head_sha":"b2"}'
expect false '{"event":"workflow_dispatch","conclusion":"failure"}'
expect false '{"conclusion":"failure"}'
expect false '{"conclusion":"cancelled"}'
for conclusion in skipped neutral timed_out action_required stale; do
	expect false "{\"conclusion\":\"$conclusion\"}"
done
for event in merge_group pull_request_target workflow_run repository_dispatch; do
	expect false "{\"event\":\"$event\"}"
done
for branch in main-2 lane/main; do
	expect false "{\"head_branch\":\"$branch\"}"
done
expect false '{"head_sha":"a1b"}'
expect false '{"head_sha":"a"}'
expect false '{"status":"in_progress","conclusion":null}'

got="$(echo '{"workflow_runs":[]}' | jq --arg sha a1 -f release-gate.jq)"
[ "$got" = false ] || {
	echo "release-gate selftest: an empty listing gave $got" >&2
	exit 1
}
# One green run among several counts, wherever it stands in the listing.
for order in '[.red, .green]' '[.green, .red]'; do
	got="$(jq -n '{status: "completed", conclusion: "success", head_sha: "a1", head_branch: "main",
		event: "push"} | {green: ., red: (. + {conclusion: "failure"})} | {workflow_runs: '"$order"'}' |
		jq --arg sha a1 -f release-gate.jq)"
	[ "$got" = true ] || {
		echo "release-gate selftest: $order gave $got" >&2
		exit 1
	}
done

# A dispatch off main must fail the mutation-diff verdict, since GitHub counts a skipped required check as passed.
python3 - <<'PYTHON'
import pathlib, re
text = pathlib.Path("../.github/workflows/check.yml").read_text()
job = re.search(r"\n  mutation-diff-verdict:\n(.*?)(?=\n  [a-z-]+:\n|\Z)", text, re.S).group(1)
assert "(github.event_name == 'workflow_dispatch' && github.ref != 'refs/heads/main')" in job
# The verdict must run whatever its jobs ended as, and judge their real results.
assert job.startswith("    name: mutation-diff\n")
assert "\n    needs: [mutation-diff-plan, mutation-diff]\n" in job
assert "\n    if: always() && (github.event_name == 'pull_request' || " in job
for line in ("PLAN: ${{ needs.mutation-diff-plan.result }}",
             "DECISION: ${{ needs.mutation-diff-plan.outputs.decision }}",
             "SHARDS: ${{ needs.mutation-diff.result }}",
             'mutation-diff-verdict.sh "$PLAN" "$DECISION" "$SHARDS" "$COUNT"'):
    assert line in job, line
assert re.search(r"if: github.event_name == 'workflow_dispatch'\n\s+run: \|\n.*\n\s+exit 1\n", job)
assert re.search(
    r"if: github.event_name == 'workflow_dispatch' && github.ref != 'refs/heads/main'"
    r"\n\s+run: \|\n.*\n\s+exit 1\n      - name: empty diff\n", text)
PYTHON
echo "release-gate selftest: ok"
