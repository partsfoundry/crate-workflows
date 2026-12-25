#!/bin/sh
#
# helpers/label-release-selftest.sh: when helpers/label-release.sh takes `needs-architect` off.
#
#     helpers/label-release-selftest.sh
#
# A stub `gh`, first in PATH, answers each read from a file and logs each call. Every case checks
# whether the label was deleted, and that the exit is 0.

set -eu
here="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
cat >"$tmp/bin/gh" <<'STUB'
#!/bin/sh
printf '%s\n' "$*" >>"$STUB_DIR/calls"
case "$*" in
*"-X DELETE"*) ;;
*/events*) cat "$STUB_DIR/actor" ;;
*"/pulls/7 --jq .head.sha + "*) cat "$STUB_DIR/pull" ;;
*"/issues/7 --jq"*) cat "$STUB_DIR/labels" ;;
"pr comment"*) ;;
*) exit 1 ;;
esac
STUB
chmod +x "$tmp/bin/gh"
STUB_DIR="$tmp"
export STUB_DIR
bad=0

# expect <name> <deleted: yes|no>: the files say what `gh` answers; a missing file is a failed read.
expect() {
	: >"$tmp/calls"
	rc=0
	PATH="$tmp/bin:$PATH" HOLD_RERUN_WAIT=1 HOLD_RERUN_SLEEP=0 \
		"$here/label-release.sh" 7 o/r aaa main >"$tmp/out" 2>&1 || rc=$?
	deleted=no
	if grep -q -- '-X DELETE repos/o/r/issues/7/labels/needs-architect' "$tmp/calls"; then deleted=yes; fi
	if [ "$rc" -ne 0 ] || [ "$deleted" != "$2" ]; then
		echo "FAIL: $1: exit $rc, label deleted: $deleted, expected: $2" >&2
		cat "$tmp/out" >&2
		bad=1
	fi
}
reset() {
	echo needs-architect >"$tmp/labels"
	echo 'github-actions[bot]' >"$tmp/actor"
	echo 'aaa main main' >"$tmp/pull"
}

reset
expect "the head and the base that were judged" yes
echo 'bbb main main' >"$tmp/pull"
expect "another head" no
echo 'aaa release main' >"$tmp/pull"
expect "another base" no
echo 'aaa main trunk' >"$tmp/pull"
expect "a base that is not the default branch" no
rm "$tmp/pull"
expect "a pull request that cannot be read" no
reset
echo someone >"$tmp/actor"
expect "a label a person added" no
reset
echo bug >"$tmp/labels"
expect "no such label" no

[ "$bad" -eq 0 ] || exit 1
echo "label-release: the label comes off only for the head that was judged, against the default branch"
