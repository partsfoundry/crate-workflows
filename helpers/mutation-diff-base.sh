#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutation-diff-base.sh: the revision `check / mutation-diff` reads its diff against.
#
#     helpers/mutation-diff-base.sh <event-name> <group-base-sha> <group-head-sha>
#
# A pull request's checkout is the merge of its head into its base, so the merge's first parent is
# the base the pull request is read against, and the helper prints HEAD^1 for it.
#
# A merge group builds a commit of its own: github.event.merge_group.head_sha merged onto
# github.event.merge_group.base_sha. No pull request names that commit's base, so the two event
# fields are the only base and head the event gives, and the group commit is what the queue will
# land. The helper requires the checked-out commit to be exactly that merge, the base and then the
# head as its two parents, and prints the base SHA, so the diff is the entry's own change against
# the base branch it was built on and the shards mutate the tree that would land.
#
# Prints one revision on stdout. Exit 0 for that. Exit 1 with the reason on stderr for any other
# event, a merge group field that is empty, and a checkout that is not the group's merge, since a
# check that cannot say what changed must fail rather than guess.

set -eu

if [ "$#" -ne 3 ]; then
	echo "usage: mutation-diff-base.sh <event-name> <group-base-sha> <group-head-sha>" >&2
	exit 1
fi
event="$1"
group_base="$2"
group_head="$3"

case "$event" in
pull_request)
	echo 'HEAD^1'
	;;
merge_group)
	if [ -z "$group_base" ]; then
		echo "mutation-diff: the merge group names no base_sha; the check cannot guess the diff" >&2
		exit 1
	fi
	if [ -z "$group_head" ]; then
		echo "mutation-diff: the merge group names no head_sha; the check cannot say what the entry changed" >&2
		exit 1
	fi
	base_commit="$(git rev-parse --verify --quiet "$group_base^{commit}" || true)"
	head_commit="$(git rev-parse --verify --quiet "$group_head^{commit}" || true)"
	if [ -z "$base_commit" ] || [ -z "$head_commit" ]; then
		echo "mutation-diff: the merge group's base $group_base or head $group_head is not in the checkout; the fetch must carry the group's history" >&2
		exit 1
	fi
	first="$(git rev-parse --verify --quiet 'HEAD^1' || true)"
	second="$(git rev-parse --verify --quiet 'HEAD^2' || true)"
	if [ "$first" != "$base_commit" ] || [ "$second" != "$head_commit" ]; then
		echo "mutation-diff: the checkout is not the merge group's commit, whose parents are $group_base and $group_head; no diff to mutate" >&2
		exit 1
	fi
	echo "$base_commit"
	;;
*)
	echo "mutation-diff: '$event' names no diff base; the check runs on a pull request or a merge group" >&2
	exit 1
	;;
esac
