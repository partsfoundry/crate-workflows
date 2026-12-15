#!/bin/sh
# shellcheck shell=sh
#
# helpers/release-gate-selftest.sh: helpers/release-gate.jq accepts a green push or dispatch run on
# main at the released commit and refuses every run that differs from one in a single field; and
# release-gate.sh --dispatch starts mutation.yml only when this commit has no run, and takes only a
# run at this commit.

set -eu
cd "$(dirname "$0")"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0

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

# The mutation run the gate dispatches: release-gate.sh --dispatch against a stand-in gh. The check
# and proof runs are green at g1, the mutation listing is the case's, and a dispatch appends its ref
# to a file, so no network is used and no run starts.
mkdir -p "$work/bin2"
cat >"$work/bin2/gh" <<'STUB'
#!/bin/sh
path=''
ref=''
for a in "$@"; do
	case "$a" in
		repos/*) path="$a" ;;
		ref=*) ref="${a#ref=}" ;;
	esac
done
case "$path" in
*/workflows/ci.yml/runs* | */workflows/proofs.yml/runs*)
	printf '{"workflow_runs":[{"id":1,"status":"completed","conclusion":"success","head_sha":"%s","head_branch":"main","event":"push"}]}' "$FAKE_SHA"
	;;
*/workflows/mutation.yml/runs*)
	printf '{"workflow_runs":%s}' "${FAKE_MUTATION_RUNS:-[]}"
	;;
*/workflows/mutation.yml/dispatches)
	echo "ref=$ref" >>"$FAKE_DISPATCHES"
	;;
*/git/ref/heads/main)
	printf '{"object":{"sha":"%s"}}' "${FAKE_MAIN:-$FAKE_SHA}"
	;;
*/actions/runs/*/jobs*)
	printf '{"jobs":[{"name":"mutation / mutation record: %s"}]}' "$FAKE_RECORD"
	;;
*)
	exit 1
	;;
esac
STUB
chmod +x "$work/bin2/gh"

full="full 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
other="$(printf '%064d' 0 | tr '0' 'f')"

# gate_case <pass|fail> <name> <mutation runs at this commit> [<gate arguments>...]
gate_case() {
	want="$1" name="$2" runs="$3"
	shift 3
	: >"$work/dispatched"
	set +e
	PATH="$work/bin2:$PATH" FAKE_SHA=g1 FAKE_MUTATION_RUNS="$runs" FAKE_DISPATCHES="$work/dispatched" \
		FAKE_RECORD="$full" MUTATION_WAIT_MINUTES=0 GH_TOKEN=x \
		sh release-gate.sh o/r g1 Cargo.toml "$@" >"$work/out" 2>&1
	code=$?
	set -e
	if { [ "$want" = pass ] && [ "$code" -eq 0 ]; } || { [ "$want" = fail ] && [ "$code" -ne 0 ]; }; then
		echo "ok: $name"
	else
		echo "FAILED: $name (wanted $want, exit $code)" >&2
		cat "$work/out" >&2
		failures=$((failures + 1))
	fi
	[ "$(wc -l <"$work/dispatched")" -gt 0 ] && dispatched=yes || dispatched=no
}

dispatched_was() {
	if [ "$dispatched" = "$1" ]; then
		echo "ok: $2"
	else
		echo "FAILED: $2 (a dispatch was $dispatched)" >&2
		failures=$((failures + 1))
	fi
}

says_here() {
	if grep -qF "$2" "$work/out"; then
		echo "ok: $1"
	else
		echo "FAILED: $1 (no '$2')" >&2
		cat "$work/out" >&2
		failures=$((failures + 1))
	fi
}

gate_case pass "a green full run at this commit is taken, with nothing dispatched" \
	'[{"id":2,"status":"completed","conclusion":"success","head_sha":"g1"}]' --dispatch
dispatched_was no "nothing was dispatched for a run that already exists"

gate_case fail "no run at this commit is dispatched on main, and the wait bounds it" '[]' --dispatch
dispatched_was yes "the gate dispatched mutation.yml"
says_here "the failure names the dispatch and the wait" "dispatched it on main and waiting up to 0 minutes"

# The hole the release failure exposed: a green full run at another commit is no run at this one.
gate_case fail "a green full run at another commit is not taken" \
	"[{\"id\":3,\"status\":\"completed\",\"conclusion\":\"success\",\"head_sha\":\"$other\"}]" --dispatch
dispatched_was yes "the gate dispatched its own run rather than taking another commit's"
if grep -qF "is green on checks" "$work/out"; then
	echo "FAILED: a run at another commit passed the gate" >&2
	failures=$((failures + 1))
else
	echo "ok: a run at another commit did not pass the gate"
fi

gate_case fail "without --dispatch a missing run is refused and nothing starts" '[]'
dispatched_was no "nothing was dispatched without --dispatch"

[ "$failures" -eq 0 ] || exit 1
echo "release-gate selftest: ok"
