#!/bin/sh
# shellcheck shell=sh
#
# helpers/queue-pull-request-selftest.sh: proves helpers/queue-pull-request.sh over the refs a
# caller's events carry. The merge group's ref may hold a base branch with slashes, and a base
# branch may itself start with `pr-<digits>-`, so the number is taken from the last segment only.
#
# Run it from the repository root: sh helpers/queue-pull-request-selftest.sh

set -eu

cd "$(dirname "$0")/.."
helper="$PWD/helpers/queue-pull-request.sh"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

failures=0

case_() {
	# <name> <ok|fail> <expected stdout> <expected stderr text> <argument>...
	name="$1"
	want="$2"
	want_out="$3"
	needle="$4"
	shift 4
	rc=0
	out="$(sh "$helper" "$@" 2>"$work/err")" || rc=$?
	if [ "$want" = ok ]; then
		if [ "$rc" -ne 0 ] || [ "$out" != "$want_out" ]; then
			echo "FAIL $name: exited $rc printing '$out', want 0 printing '$want_out'"
			cat "$work/err"
			failures=$((failures + 1))
		fi
		return
	fi
	if [ "$rc" -eq 0 ]; then
		echo "FAIL $name: exited 0 printing '$out', want 1"
		failures=$((failures + 1))
		return
	fi
	if ! grep -qF "$needle" "$work/err"; then
		echo "FAIL $name: refused, but not with '$needle'"
		cat "$work/err"
		failures=$((failures + 1))
	fi
}

case_ 'a pull request event' ok 42 '' pull_request 42 'refs/heads/feature'
case_ 'a merge group on main' ok 42 '' merge_group '' 'refs/heads/gh-readonly-queue/main/pr-42-0123456789ab'
case_ 'a merge group on a base with slashes' ok 77 '' merge_group '' \
	'refs/heads/gh-readonly-queue/release/1.2/pr-77-deadbeef'
case_ 'a base branch that looks like a queue entry' ok 42 '' merge_group '' \
	'refs/heads/gh-readonly-queue/pr-9-abc/pr-42-def456'
case_ 'a pull request number beside a queue ref' ok 42 '' pull_request 42 \
	'refs/heads/gh-readonly-queue/main/pr-7-0123456789ab'
case_ 'a push names none' ok '' '' push '' 'refs/heads/main'
case_ 'a schedule names none' ok '' '' schedule '' 'refs/heads/main'
case_ 'a merge group off the queue' fail '' 'is not gh-readonly-queue' merge_group '' 'refs/heads/main'
case_ 'a queue ref with no number' fail '' 'names no pull request number' merge_group '' \
	'refs/heads/gh-readonly-queue/main/pr-abc-def'
case_ 'a queue ref with an empty number' fail '' 'names no pull request number' merge_group '' \
	'refs/heads/gh-readonly-queue/main/pr--def'

rc=0
sh "$helper" pull_request 42 >"$work/err" 2>&1 || rc=$?
if [ "$rc" -eq 0 ] || ! grep -qF 'usage: queue-pull-request.sh' "$work/err"; then
	echo "FAIL two arguments: exited $rc, want 1 with the usage line"
	cat "$work/err"
	failures=$((failures + 1))
fi

if [ "$failures" -ne 0 ]; then
	echo "queue-pull-request selftest: $failures case(s) failed"
	exit 1
fi
echo "==> queue-pull-request selftest: ok"
