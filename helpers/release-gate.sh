#!/bin/sh
# shellcheck shell=sh
#
# helpers/release-gate.sh: refuse a release whose check or proof runs are not green on the commit
# being released, or that has no green full mutation run there.
#
#     helpers/release-gate.sh <owner/repo> <sha> [<manifest-path>] [--dispatch]
#
# The release gate reads the Actions API for runs of the caller's two gating workflows at exactly
# the released commit, that a push or a dispatch on main started (helpers/release-gate.jq). A green
# proofs.yml run covers Kani, the falsification replay and, for a crate that depends on loom, the
# loom models. "Green" means a completed run with conclusion success; a run still in
# flight is a refusal, not a wait, because the dispatch re-runs in seconds and a gate that waits
# on a run that may yet fail has decided nothing. On a dry run this is still enforced: a rehearsal
# of a commit nobody checked is not a rehearsal of anything.
#
# The mutation run counts when a green run of mutation.yml at the released commit tested every
# mutant, or found the tree unchanged since a green full run of the same fingerprint
# (helpers/mutation_plan.py verify, which reads each run's record job). A deferred or repeat run
# tested nothing and does not count. A release commit whose tree changed needs a full run there.
#
# --dispatch is the release's own act, and no other caller passes it: when this commit has no run of
# mutation.yml at all, the gate dispatches one on main, waits a bounded time for it
# (MUTATION_WAIT_MINUTES, default 80) and judges it by the reading it uses on a run that was already
# there, repeated for a green run (helpers/mutation_dispatch.py, THE JUDGMENT). A run at another
# commit never counts, and a dispatch whose branch does not stand at this commit is refused rather
# than started, because a run started there would be recorded at another commit. Without --dispatch
# nothing is started, and a missing run is the refusal it always was.
#
# A repository of several crates runs the mutation workflow once for each, and each run names its
# record job for its crate (helpers/mutation_plan.py, THE RECORD); <manifest-path>, the manifest of
# the crate being released, picks that crate's record. Without it, the record is the root crate's.
#
# The workflow filenames are the scaffold's (ci.yml, proofs.yml, mutation.yml). A caller that renames
# them raises the release gate's red rather than silently passing, which is the right direction.

set -eu

repo="$1"
sha="$2"
shift 2

manifest=Cargo.toml
case "${1:-}" in
	--*) ;;
	'') ;;
	*)
		manifest="$1"
		shift
		;;
esac

dispatch=false
for arg in "$@"; do
	case "$arg" in
		--dispatch) dispatch=true ;;
		*)
			echo "release-gate: $arg is not an argument it takes; it knows --dispatch." >&2
			exit 2
			;;
	esac
done

here=$(dirname "$0")

green() {
	# $1 = workflow filename. release-gate.jq says which run counts: a green push or dispatch run on
	# main at exactly this commit. jq -e fails when there is none, which covers "still in flight" and
	# "never ran" alike.
	gh api "repos/$repo/actions/workflows/$1/runs?head_sha=$sha&per_page=100" |
		jq -e --arg sha "$sha" -f "$here/release-gate.jq" >/dev/null
}

for workflow in ci.yml proofs.yml; do
	if green "$workflow"; then
		echo "release-gate: $workflow is green on $sha"
	else
		echo "release-gate: no completed, green run of $workflow on $sha." >&2
		echo "release-gate: merge first and let the push run on main finish; then dispatch the release. A pull request run does not count: it is recorded at the pull request head, not at this commit. If the push event was lost and no run started, dispatch $workflow on main while main is at this commit. A caller without workflow_dispatch: cannot be dispatched; add it first, and release from the commit that adds it." >&2
		exit 1
	fi
done

if [ "$dispatch" = true ]; then
	if ! python3 "$here/mutation_dispatch.py" ensure "$repo" "$sha" \
		--workflow mutation.yml --manifest-path "$manifest" \
		--wait-minutes "${MUTATION_WAIT_MINUTES:-80}" \
		--poll-seconds "${MUTATION_POLL_SECONDS:-20}"; then
		exit 1
	fi
elif ! python3 "$here/mutation_plan.py" verify "$repo" "$sha" \
	--workflow mutation.yml --manifest-path "$manifest"; then
	echo "release-gate: dispatch mutation.yml on main at this commit and let it finish green; an unchanged tree finishes in seconds, a changed one runs every mutant." >&2
	exit 1
fi
echo "release-gate: $sha is green on checks, proofs and mutation"
