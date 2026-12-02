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
expect false '{"conclusion":"skipped"}'
expect false '{"status":"in_progress","conclusion":null}'

got="$(echo '{"workflow_runs":[]}' | jq --arg sha a1 -f release-gate.jq)"
[ "$got" = false ] || {
	echo "release-gate selftest: an empty listing gave $got" >&2
	exit 1
}
echo "release-gate selftest: ok"
