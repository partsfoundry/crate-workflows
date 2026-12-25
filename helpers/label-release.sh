#!/bin/sh
# shellcheck shell=sh
#
# helpers/label-release.sh: when no rule fires on a pull request, remove a `needs-architect` that
# label.yml added itself, then rerun the newest hold run if it failed. Provisional name.
#
#     helpers/label-release.sh <pr-number> <owner/repo> <head-sha> <base-ref>
#
# The labeler owns the label only while the newest `labeled` event for `needs-architect` is by
# github-actions[bot], the actor of label.yml's token. A label a person added (or added again after
# the labeler) is a person's hold and stays. `architect-ruled` and `held-by-lane` never reach here:
# label.yml stands down while either is on.
#
# The rules judged <head-sha> against the branch <base-ref>. The label stays when the pull request has
# another head or another base by now, until a run judges those. It also stays while <base-ref> is not
# the repository's default branch: a verdict against another branch says nothing about that one.
#
# A label removed with the workflow token starts no workflow, so ruled.yml does not rerun the hold;
# helpers/hold-rerun.sh does it here, and needs the caller to grant `actions: write`. Without it the
# rerun fails, which is logged: the hold turns green on the next push.
#
# Never exits non-zero: a failure here leaves the label on, which holds the pull request for a
# person, the safe side.

set -u
pr="$1"
repo="$2"
sha="$3"
base="$4"
bot="github-actions[bot]"
here="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"

labels="$(gh api "repos/$repo/issues/$pr" --jq '.labels[].name' 2>/dev/null)" || {
	echo "label-release: could not read the labels of PR #$pr; the label stays" >&2
	exit 0
}
if ! printf '%s\n' "$labels" | grep -qx needs-architect; then
	exit 0
fi

actor="$(gh api --paginate "repos/$repo/issues/$pr/events?per_page=100" \
	--jq '.[] | select(.event == "labeled" and .label.name == "needs-architect") | .actor.login' \
	2>/dev/null | tail -n 1)" || actor=""
if [ "$actor" != "$bot" ]; then
	echo "label-release: needs-architect on PR #$pr was added by ${actor:-an unknown actor}, not by the labeler; it stays"
	exit 0
fi

now="$(gh api "repos/$repo/pulls/$pr" \
	--jq '.head.sha + " " + .base.ref + " " + .base.repo.default_branch' 2>/dev/null)" || now=""
if [ "$now" != "$sha $base $base" ]; then
	echo "label-release: PR #$pr is not known to have the head this run judged and the default branch as the base it judged; the label stays"
	exit 0
fi

if ! gh api -X DELETE "repos/$repo/issues/$pr/labels/needs-architect" >/dev/null 2>&1; then
	echo "label-release: could not remove needs-architect from PR #$pr; it stays" >&2
	exit 0
fi
echo "label-release: no rule fires on $sha; removed the needs-architect the labeler had added"

body="No architect rule fires on $sha, so the labeler removed the \`needs-architect\` it had added earlier. The rules are in \`.crate-workflows/helpers/architect-label-rules.py\` and \`helpers/semver-rule.sh\`."
gh pr comment "$pr" --repo "$repo" --body "$body" >/dev/null 2>&1 ||
	echo "label-release: could not post the release comment on PR #$pr; not fatal" >&2

"$here/hold-rerun.sh" "$pr" "$repo" ||
	echo "label-release: the hold rerun did not finish (exit $?); the hold turns green on the next push" >&2
exit 0
