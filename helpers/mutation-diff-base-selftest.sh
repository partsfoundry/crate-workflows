#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutation-diff-base-selftest.sh: proves helpers/mutation-diff-base.sh over a throwaway
# repository holding both shapes a check reads a diff from.
#
# The repository has a base commit on its first branch, a head commit on a branch of its own, and a
# merge of the head into the base, which is what a merge group of several entries builds: two
# parents, the base and then the commit it built before. A checkout of the group's head_sha is the
# case a group must read, whether that commit is a merge or the entry's own head, and a checkout of
# anything else is refused. The pull request case is the merge ref's first parent.
#
# Run it from the repository root: sh helpers/mutation-diff-base-selftest.sh

set -eu

cd "$(dirname "$0")/.."
helper="$PWD/helpers/mutation-diff-base.sh"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
repo="$work/repo"

git init -q "$repo"
cd "$repo"
commit() {
	git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false \
		commit -q -m "$1"
}
printf 'one\n' >lib.rs
git add lib.rs
commit base
base="$(git rev-parse HEAD)"
git checkout -q -b head
printf 'two\n' >>lib.rs
git add lib.rs
commit head
head="$(git rev-parse HEAD)"
git checkout -q -
git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false \
	merge -q --no-ff --no-edit head
group="$(git rev-parse HEAD)"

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

case_ 'a pull request merge ref' ok 'HEAD^1' '' pull_request '' ''
[ "$(git rev-parse HEAD^1)" = "$base" ] || {
	echo "FAIL the merge commit's first parent is not the base"
	failures=$((failures + 1))
}
case_ 'a merge group commit' ok "$base" '' merge_group "$base" "$head"
case_ 'a merge group whose base is its head' fail '' 'is not the merge group' merge_group "$head" "$base"
case_ 'a merge group with no base' fail '' 'names no base_sha' merge_group '' "$head"
case_ 'a merge group with no head' fail '' 'names no head_sha' merge_group "$base" ''
case_ 'a merge group base outside the checkout' fail '' 'is not in the checkout' \
	merge_group '0123456789abcdef0123456789abcdef01234567' "$head"
case_ 'a push names no base' fail '' 'names no diff base' push "$base" "$head"

# The group's head_sha is the tree that lands, and a group of one entry that already carries the base
# has it as a commit with one parent, so the helper must read it rather than require a merge. A
# checkout of any other commit still says nothing about what the group changed and is refused.
git checkout -q "$head"
case_ 'a merge group checked out at its head, again' ok "$base" '' \
	merge_group "$base" "$head"
git checkout -q "$base"
case_ 'a merge group checked out at its base' fail '' 'is not the merge group' \
	merge_group "$base" "$head"
git checkout -q "$group"

rc=0
sh "$helper" merge_group "$base" >"$work/err" 2>&1 || rc=$?
if [ "$rc" -eq 0 ] || ! grep -qF 'usage: mutation-diff-base.sh' "$work/err"; then
	echo "FAIL two arguments: exited $rc, want 1 with the usage line"
	cat "$work/err"
	failures=$((failures + 1))
fi

if [ "$failures" -ne 0 ]; then
	echo "mutation-diff-base selftest: $failures case(s) failed"
	exit 1
fi
echo "==> mutation-diff-base selftest: ok"
