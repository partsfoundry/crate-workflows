#!/bin/sh
# shellcheck shell=sh
#
# helpers/hold-rerun-selftest.sh: proves helpers/hold-rerun.sh reruns only the newest hold run on
# the head when it failed or was cancelled, with a stand-in `gh` and no network. Run it from the
# repository root:
#     sh helpers/hold-rerun-selftest.sh

set -u
helper="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)/hold-rerun.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/gh" <<'STUB'
#!/bin/sh
case "$1" in
api)
	case "$2" in
	repos/o/r/pulls/1) echo abc123 ;;
	repos/o/r/issues/1) printf '%s\n' "$STUB_LABELS" | tr ' ' '\n' ;;
	repos/o/r/actions/workflows/*/runs*) printf '%s\n' "$STUB_RUNS" ;;
	*) echo "stub gh: unexpected api $2" >&2; exit 1 ;;
	esac ;;
run)
	[ "$2" = rerun ] || { echo "stub gh: unexpected run $*" >&2; exit 1; }
	echo "$3" >>"$STUB_LOG" ;;
*) echo "stub gh: unexpected $*" >&2; exit 1 ;;
esac
STUB
chmod +x "$tmp/gh"

run() { printf '{"id":%s,"status":"%s","conclusion":%s}' "$1" "$2" "$3"; }
red() { run "$1" completed '"failure"'; }
gone() { run "$1" completed '"cancelled"'; }
ok() { run "$1" completed '"success"'; }
busy() { run "$1" in_progress null; }

fail=0
check() { # name expected-rc expected-reruns labels runs
	: >"$tmp/log"
	STUB_LABELS="$4" STUB_RUNS="{\"workflow_runs\":[$5]}" STUB_LOG="$tmp/log" \
		HOLD_RERUN_WAIT=2 HOLD_RERUN_SLEEP=0 PATH="$tmp:$PATH" \
		"$helper" 1 o/r >/dev/null 2>&1
	rc=$?
	got="$(tr '\n' ' ' <"$tmp/log" | sed 's/ $//')"
	if [ "$rc" != "$2" ] || [ "$got" != "$3" ]; then
		echo "FAIL $1: rc $rc reruns '$got', want rc $2 reruns '$3'" >&2
		fail=1
	fi
}

check newest-of-many 0 "14" "" "$(red 11),$(gone 12),$(red 14),$(gone 13)"
check newest-passed 0 "" "" "$(red 11),$(gone 12),$(ok 13)"
check newest-cancelled 0 "12" "" "$(red 11),$(gone 12)"
check no-failed-run 0 "" "" "$(ok 11)"
check still-held-by-lane 1 "" "held-by-lane" "$(red 11)"
check still-needs-architect 1 "" "needs-architect" "$(red 11)"
check released-by-ruling 0 "11" "needs-architect architect-ruled" "$(red 11)"
check in-flight-newest 0 "" "" "$(red 11),$(busy 13)"
check in-flight-older 0 "13" "" "$(busy 11),$(red 13)"
check no-run-listed 0 "" "" ""
check near-miss-labels 0 "11" "needs-architect-not held-by-lane-not" "$(red 11)"
check newest-timed-out 0 "" "" "$(run 11 completed '"timed_out"')"

[ "$fail" = 0 ] && echo "hold-rerun selftest: ok"
exit "$fail"
