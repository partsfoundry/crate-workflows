#!/bin/sh
# shellcheck shell=sh
#
# helpers/queue-pull-request.sh: the pull request an event names, for the checks that read one.
#
#     helpers/queue-pull-request.sh <event-name> <event-pull-request-number> <ref>
#
# A pull request event names its own number, and that is what the helper prints. A merge group
# names none in the event and is built from one pull request: the group's ref is
# refs/heads/gh-readonly-queue/<base>/pr-<N>-<sha>, and the base branch may itself hold slashes, so
# the number is read from the ref's last segment. That is how a check on the group sees the pull
# request whose labels and body it judges.
#
# Prints the number and exits 0. Prints nothing and exits 0 for an event that names no pull
# request, which is what a push and a schedule do; the check that asks treats that as nothing to
# read. Exits 1 with the reason when a merge group's ref names no number, because a hold that cannot
# say which entry it is holds nothing, and passing would release it.

set -eu

if [ "$#" -ne 3 ]; then
	echo "usage: queue-pull-request.sh <event-name> <pull-request-number> <ref>" >&2
	exit 1
fi
event="$1"
number="$2"
ref="$3"

if [ -n "$number" ]; then
	echo "$number"
	exit 0
fi
if [ "$event" != merge_group ]; then
	exit 0
fi

segment="${ref##*/}"
case "$segment" in
pr-*-*)
	number="${segment#pr-}"
	number="${number%%-*}"
	;;
*)
	echo "queue-pull-request: the merge group's ref '$ref' is not gh-readonly-queue/<base>/pr-<N>-<sha>; no pull request to read" >&2
	exit 1
	;;
esac
case "$number" in
'' | *[!0-9]*)
	echo "queue-pull-request: the merge group's ref '$ref' names no pull request number" >&2
	exit 1
	;;
esac

echo "$number"
