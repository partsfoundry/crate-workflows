#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutation-diff-verdict.sh: the verdict of `check / mutation-diff` over its plan and shards.
#
#     helpers/mutation-diff-verdict.sh <plan-result> <decision> <shards-result> <count>
#
# The results are GitHub's job results (success, failure, cancelled, skipped; a matrix's is success
# only when every job in it succeeded). Passes in three cases only: the plan decided `shards` and
# every shard succeeded; it decided `none` (the diff makes no mutants); or it decided `exempt`
# (helpers/mutation-diff-exempt.sh). In the last two the shards must have been skipped. Every other
# combination fails, so a job that failed, was cancelled or was skipped for another reason is red.

set -eu

if [ "$#" -ne 4 ]; then
	echo "usage: mutation-diff-verdict.sh <plan-result> <decision> <shards-result> <count>" >&2
	exit 1
fi
case "$1/$2/$3" in
success/shards/success)
	echo "==> mutation-diff: all $4 shard(s) passed"
	;;
success/none/skipped)
	echo "==> mutation-diff: the diff makes no mutants: no pass over a mutant, and nothing to test"
	;;
success/exempt/skipped)
	echo "==> mutation-diff: exempt, and the plan's log says why; no mutant was tested"
	;;
*)
	echo "::error::mutation-diff: the plan was '$1' with the decision '$2' and the shards were '$3'; the log of the job that did not pass says why"
	exit 1
	;;
esac
