#!/bin/sh
# shellcheck shell=sh
#
# helpers/lag-check.sh: the first job of every reusable workflow in this repository.
#
#     JOB_WORKFLOW_SHA='${{ job.workflow_sha }}' helpers/lag-check.sh
#
# A crate repository calls these workflows pinned at one commit. The lag check fails when that
# commit is behind this repository's newest release, or on a diverged line, so a stale pin is a red
# run rather than a slow drift. Dependabot's github-actions ecosystem opens the bump; the weekly
# schedule in the caller runs the same check with no pull request open, so a repository nobody
# touches still finds out.
#
# `job.workflow_sha` is GitHub's own name for "the commit of the workflow file that defines the
# current job", which for a cross-repository call is the pinned commit in this repository. When no
# release exists yet the check fails closed: an unreleased template has nothing a caller may pin,
# and "the newest release" is not "whatever main looks like today".
#
# The comparison is the compare API's status between the newest release's commit (base) and the
# pin (head): identical or ahead passes, anything else (diverged) fails, because a pin that is not
# on the release line is a fork of the template wearing its name.
#
# A pin behind the newest release gets a grace of one Dependabot cycle, so a release does not turn
# every crate red before its bump pull request can be merged. The grace counts from the oldest
# release the pin does not contain: the pin passes, with a notice, while that release was published
# at most LAG_GRACE_DAYS (default 7) days ago, and fails once it is older. How many releases were
# made since does not matter, because Dependabot runs once a week however many there are. GitHub
# chooses the day per repository, so a week holds one run of each repository and a pin that misses a
# whole cycle goes red. LAG_NOW (epoch seconds) replaces the clock for the selftest.

set -eu

repo="${TEMPLATE_REPO:-partsfoundry/crate-workflows}"
pin="${JOB_WORKFLOW_SHA:-}"
grace_days="${LAG_GRACE_DAYS:-7}"
now="${LAG_NOW:-$(date +%s)}"

# The template's own selftest calls these workflows in their own repository; such a call is the
# current source by construction, and there is no release for the check to compare against until
# the first one is cut. The check exists for cross-repository pins, so it stands down here.
if [ "${GITHUB_REPOSITORY:-}" = "$repo" ]; then
	echo "lag: same-repository call; the pin is this commit by construction."
	exit 0
fi

if [ -z "$pin" ]; then
	echo "lag: job.workflow_sha is empty, so this call's template version is unknown." >&2
	echo "lag: failing closed: a call whose version cannot be read may be any age." >&2
	exit 1
fi

# The newest releases, newest first, as tag and publication time. One page is enough while
# fewer than 30 releases land inside the grace: a pin that contains none of them is judged by the
# oldest one listed.
releases="$(gh api "repos/$repo/releases?per_page=30" --jq '.[] | [.tag_name, .published_at] | @tsv' 2>/dev/null)" || releases=""
if [ -z "$releases" ]; then
	echo "lag: $repo has no release yet; failing closed." >&2
	exit 1
fi
newest_tag="$(printf '%s\n' "$releases" | sed -n 1p | cut -f1)"
newest_sha="$(gh api "repos/$repo/commits/$newest_tag" --jq .sha)"
status="$(gh api "repos/$repo/compare/$newest_sha...$pin" --jq .status)" || {
	echo "lag: could not compare the pinned commit $pin with release $newest_tag ($newest_sha)." >&2
	exit 1
}

case "$status" in
identical | ahead)
	echo "lag: pinned at $pin; newest release $newest_tag ($status)."
	;;
behind)
	# Walk from the newest release to the first one the pin contains; what is left is the oldest
	# release it misses.
	missed=0
	missed_tag=""
	missed_at=""
	while IFS="$(printf '\t')" read -r tag published_at; do
		if [ "$tag" != "$newest_tag" ]; then
			sha="$(gh api "repos/$repo/commits/$tag" --jq .sha)" &&
				status="$(gh api "repos/$repo/compare/$sha...$pin" --jq .status)" || {
				echo "lag: could not compare the pinned commit $pin with release $tag." >&2
				exit 1
			}
		fi
		case "$status" in
		identical | ahead) break ;;
		esac
		missed=$((missed + 1))
		missed_tag="$tag"
		missed_at="$published_at"
	done <<EOF
$releases
EOF
	published="$(printf '%s' "$missed_at" | jq -Rr 'fromdateiso8601')"
	age_days=$(((now - published) / 86400))
	if [ "$age_days" -gt "$grace_days" ]; then
		echo "lag: this call is pinned at $pin, which lacks $missed_tag, released $age_days days ago (grace: $grace_days)." >&2
		echo "lag: bump the pin in the caller's workflow files to the commit of $newest_tag." >&2
		exit 1
	fi
	echo "lag: notice: pinned at $pin, $missed release(s) behind $newest_tag; the oldest it lacks is $missed_tag, inside the grace ($age_days of $grace_days days). Merge the bump."
	;;
*)
	echo "lag: the pinned commit $pin is not on the release line of $newest_tag ($status)." >&2
	echo "lag: pin a release's commit, not a branch or a fork." >&2
	exit 1
	;;
esac
