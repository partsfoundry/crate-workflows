#!/bin/sh
# shellcheck shell=sh
#
# helpers/lag-check-selftest.sh: proves helpers/lag-check.sh against a stand-in `gh`, so no network
# and no release are needed. Each case sets the releases, the compare status against each of them
# and the clock, then names the verdict the check must reach. Run it from the repository root:
# sh helpers/lag-check-selftest.sh

set -eu

cd "$(dirname "$0")/.."
check="$PWD/helpers/lag-check.sh"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"

# The stand-in gh answers the three calls the check makes. FAKE_RELEASES is the release list as
# JSON, newest first; FAKE_STATUSES holds one `<tag>=<compare status>` word per release. A release
# with no word answers nothing, so a comparison the case does not expect fails the check.
cat >"$work/bin/gh" <<'STUB'
#!/bin/sh
path="$2"
shift 2
jq_filter=""
[ "${1:-}" = "--jq" ] && jq_filter="$2"
case "$path" in
*/releases?per_page=30)
	[ -n "$FAKE_RELEASES" ] || exit 1
	json="$FAKE_RELEASES"
	;;
*/commits/*)
	json="{\"sha\": \"sha-of-${path##*/}\"}"
	;;
*/compare/sha-of-*)
	tag="${path##*/compare/sha-of-}"
	tag="${tag%%...*}"
	status=""
	for word in $FAKE_STATUSES; do
		[ "${word%%=*}" = "$tag" ] && status="${word#*=}"
	done
	[ -n "$status" ] || exit 1
	json="{\"status\": \"$status\"}"
	;;
*)
	exit 1
	;;
esac
printf '%s' "$json" | jq -r "$jq_filter"
STUB
chmod +x "$work/bin/gh"

# Two weekly releases, one release, two a day apart, and three releases inside two days after a weekly one.
two='[{"tag_name":"v9","published_at":"2026-11-23T00:00:00Z"},{"tag_name":"v8","published_at":"2026-11-16T00:00:00Z"}]'
one='[{"tag_name":"v9","published_at":"2026-11-23T00:00:00Z"}]'
pair='[{"tag_name":"v9","published_at":"2026-11-23T00:00:00Z"},{"tag_name":"v8","published_at":"2026-11-22T00:00:00Z"}]'
burst='[{"tag_name":"v9","published_at":"2026-11-23T00:00:00Z"},{"tag_name":"v8","published_at":"2026-11-22T00:00:00Z"},{"tag_name":"v7","published_at":"2026-11-21T00:00:00Z"},{"tag_name":"v6","published_at":"2026-11-14T00:00:00Z"}]'
day=86400
tag_time=1795392000 # 2026-11-23T00:00:00Z

failures=0
# expect <pass|fail> <name> <releases> <compare statuses> <days after the newest release>
expect() {
	verdict="$1" name="$2"
	set +e
	PATH="$work/bin:$PATH" TEMPLATE_REPO=o/r GITHUB_REPOSITORY=x/y JOB_WORKFLOW_SHA=pin \
		FAKE_RELEASES="$3" FAKE_STATUSES="$4" \
		LAG_NOW=$((tag_time + $5 * day)) sh "$check" >"$work/out" 2>&1
	code=$?
	set -e
	if { [ "$verdict" = pass ] && [ "$code" -eq 0 ]; } || { [ "$verdict" = fail ] && [ "$code" -ne 0 ]; }; then
		echo "ok: $name"
	else
		echo "FAILED: $name (wanted $verdict, exit $code)" >&2
		cat "$work/out" >&2
		failures=$((failures + 1))
	fi
}

# says <name> <text>: the last case's output holds the text.
says() {
	if grep -qF "$2" "$work/out"; then
		echo "ok: $1"
	else
		echo "FAILED: $1 (no '$2')" >&2
		cat "$work/out" >&2
		failures=$((failures + 1))
	fi
}

expect pass "pinned at the newest release" "$two" "v9=identical" 3
expect pass "pinned ahead of the newest release" "$two" "v9=ahead" 30
expect pass "one release behind, newest is 3 days old" "$two" "v9=behind v8=identical" 3
expect pass "one release behind, newest is exactly 7 days old" "$two" "v9=behind v8=identical" 7
expect pass "between the previous and the newest release" "$two" "v9=behind v8=ahead" 3
expect fail "one release behind, newest is 8 days old" "$two" "v9=behind v8=identical" 8
expect fail "two weekly releases behind, newest is 1 day old" "$two" "v9=behind v8=behind" 1
expect pass "three releases in two days, all of them missed" "$burst" "v9=behind v8=behind v7=behind v6=identical" 1
says "the notice counts the releases and names the oldest missed" "3 release(s) behind v9; the oldest it lacks is v7, inside the grace (3 of 7 days)"
expect pass "a burst, the oldest missed release exactly 7 days old" "$burst" "v9=behind v8=behind v7=behind v6=ahead" 5
expect fail "a burst, the oldest missed release 8 days old" "$burst" "v9=behind v8=behind v7=behind v6=identical" 6
says "the failure names the oldest missed release and the one to pin" "lacks v7, released 8 days ago"
says "the failure names the newest release" "the commit of v9"
expect pass "a burst, only the newest missed, the first one 8 days old" "$burst" "v9=behind v8=identical" 6
expect fail "a burst behind a missed weekly release" "$burst" "v9=behind v8=behind v7=behind v6=behind" 1
expect fail "an older release cannot be compared" "$pair" "v9=behind" 1
says "the failure names the release it could not compare" "with release v8"
expect fail "diverged from the release line" "$two" "v9=diverged v8=diverged" 1
expect pass "behind the only release, inside the grace" "$one" "v9=behind" 2
expect fail "behind the only release, past the grace" "$one" "v9=behind" 9
expect fail "no release at all" "" "" 0

# A call in the template's own repository stands down; an empty pin fails closed.
if ! PATH="$work/bin:$PATH" TEMPLATE_REPO=o/r GITHUB_REPOSITORY=o/r JOB_WORKFLOW_SHA='' sh "$check" >/dev/null 2>&1; then
	echo "FAILED: same-repository call must pass" >&2
	failures=$((failures + 1))
else
	echo "ok: same-repository call"
fi
if PATH="$work/bin:$PATH" TEMPLATE_REPO=o/r GITHUB_REPOSITORY=x/y JOB_WORKFLOW_SHA='' sh "$check" >/dev/null 2>&1; then
	echo "FAILED: empty pin must fail" >&2
	failures=$((failures + 1))
else
	echo "ok: empty pin fails closed"
fi

[ "$failures" -eq 0 ] || exit 1
echo "lag-check-selftest: all cases behaved"
