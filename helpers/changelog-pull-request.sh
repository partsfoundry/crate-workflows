#!/bin/sh
# shellcheck shell=sh
#
# helpers/changelog-pull-request.sh: open the changelog pull request of a release, or say whether a
# refold dispatch has one to cut again. Provisional name.
#
#     helpers/changelog-pull-request.sh refold-check <tag>
#     helpers/changelog-pull-request.sh open <tag>
#
# `<tag>` is `v<N>`: `v` and a number with no leading zero.
#
# `refold-check` prints one line and exits 0: `refold <number>` when the open pull request from
# `changelog-<tag>` was opened by one of our apps, otherwise `skip: <why>`. It exits 1 when what it
# needs could not be read.
#
# `open` cuts `changelog-<tag>` from the newest `main`, folds the released entries under the
# release's heading, force-pushes the branch and closes every other open changelog pull request.
# It prints the pull request it created or updated, or the `skip:` line when the tag is not the
# newest release or nothing under Unreleased shipped. It exits 1 when what it needs could not be
# read. Exit 2 is bad usage, for both.
#
# Environment:
# - `GITHUB_REPOSITORY` (required): `owner/repo`.
# - `GH_TOKEN`: the token every `gh` call reads, and the token in `open`'s default push URL.
# - `CHANGELOG_PULL_REQUEST_GH`: the `gh` to run (default `gh`), for the selftest.
# - `CHANGELOG_PULL_REQUEST_PUSH_URL`: the URL `open` pushes to (default
#   `https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git`), so the selftest
#   pushes to a local bare repository.
#
# Why: the release job and a refold dispatch must cut the changelog branch the same way, and a
# refold's guard (only our app's pull request, of the newest release) is testable only outside the
# workflow. The two jobs run in separate concurrency groups, so they can overlap; the
# newest-release check and the close of only older folds keep an overlap from closing the newer
# fold.

set -eu

here="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
gh="${CHANGELOG_PULL_REQUEST_GH:-gh}"
repository="${GITHUB_REPOSITORY:-}"
GH_TOKEN="${GH_TOKEN:-}"

usage() {
	echo "usage: changelog-pull-request.sh refold-check <tag>" >&2
	echo "       changelog-pull-request.sh open <tag>" >&2
	exit 2
}

[ -n "$repository" ] || usage
[ "$#" -ge 1 ] || usage

subcommand="$1"
shift

case "$subcommand" in
refold-check | open) ;;
*) usage ;;
esac
[ "$#" -eq 1 ] || usage
tag="$1"

# The tag check: `v` then a number with no leading zero.
case "$tag" in
v*) ;;
*) usage ;;
esac
case "${tag#v}" in
'' | 0* | *[!0-9]*) usage ;;
esac

apps="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import bot_pull_request; print("\n".join(bot_pull_request.OWN_APPS))' "$here")"

if ! latest="$("$gh" api "repos/$repository/releases/latest" --jq .tag_name)"; then
	echo "changelog-pull-request: could not read the newest release" >&2
	exit 1
fi
if [ "$latest" != "$tag" ]; then
	echo "skip: $tag is not the newest release ($latest); the fold for $latest replaced its pull request"
	exit 0
fi

case "$subcommand" in
refold-check)
	if ! rows="$("$gh" api "repos/$repository/pulls?state=open&head=${repository%%/*}:changelog-$tag" \
		--jq '.[] | "\(.number) \(.user.login)"')"; then
		echo "changelog-pull-request: could not list the pull requests from changelog-$tag" >&2
		exit 1
	fi
	if [ -z "$rows" ]; then
		echo "skip: no open pull request from changelog-$tag"
		exit 0
	fi
	first="$(printf '%s\n' "$rows" | sed -n '1p')"
	number="${first%% *}"
	login="${first#* }"
	ours=0
	for app in $apps; do
		if [ "$app" = "$login" ]; then
			ours=1
		fi
	done
	if [ "$ours" = 1 ]; then
		echo "refold $number"
	else
		echo "skip: #$number from changelog-$tag was opened by $login, not by one of our apps"
	fi
	;;
open)
	work="$(mktemp -d)"
	trap 'rm -rf "$work"' EXIT
	if ! "$gh" api "repos/$repository/contents/CHANGELOG.md?ref=$tag" \
		-H 'Accept: application/vnd.github.raw' >"$work/released-changelog.md"; then
		echo "changelog-pull-request: could not read CHANGELOG.md at $tag" >&2
		exit 1
	fi
	published="$("$gh" api "repos/$repository/releases/tags/$tag" --jq .published_at)" || published=''
	case "$published" in
	[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*)
		release_date="$(printf '%s' "$published" | cut -c1-10)"
		;;
	*)
		echo "changelog-pull-request: the release $tag has no publication date: $published" >&2
		exit 1
		;;
	esac
	git fetch origin main --depth 1
	git checkout -q -B "changelog-$tag" origin/main
	python3 "$here/changelog_fold.py" fold CHANGELOG.md "$work/released-changelog.md" "$tag" \
		"$release_date" >"$work/folded.md"
	if cmp -s "$work/folded.md" CHANGELOG.md; then
		echo "nothing under Unreleased shipped in $tag; no changelog pull request. An open pull request from changelog-$tag, if any, is left for a person to close."
		exit 0
	fi
	mv "$work/folded.md" CHANGELOG.md
	git config user.name 'nife-smelter[bot]'
	git config user.email 'nife-smelter[bot]@users.noreply.github.com'
	git add CHANGELOG.md
	git commit -q -m "Fold the entries shipped in $tag under its heading"
	git remote set-url origin "${CHANGELOG_PULL_REQUEST_PUSH_URL:-https://x-access-token:${GH_TOKEN}@github.com/${repository}.git}"
	git push --force origin "changelog-$tag"
	# Close only this repository's folds of an older release: a newer fold is the release that just
	# replaced this one, and a fork's branch of the same name is not ours to close.
	tag_number="${tag#v}"
	olds="$("$gh" pr list --state open --base main --json number,headRefName,isCrossRepository \
		--jq '.[] | select(.isCrossRepository | not) | select(.headRefName | test("^changelog-v[1-9][0-9]*$")) | select((.headRefName | ltrimstr("changelog-v") | tonumber) < '"$tag_number"') | .number')"
	for old in $olds; do
		"$gh" pr close "$old" --delete-branch \
			--comment "Closing: the fold for $tag replaces this one."
	done
	# The pulls query is scoped to this repository's branch: `gh pr list --head` also matches a
	# fork's branch of the same name, which would keep the fold from being opened.
	number="$("$gh" api "repos/$repository/pulls?state=open&head=${repository%%/*}:changelog-$tag" \
		--jq '.[0].number // empty')" || {
		echo "changelog-pull-request: could not list the pull requests from changelog-$tag" >&2
		exit 1
	}
	if [ -n "$number" ]; then
		echo "updated pull request $number: cut again from main"
	else
		"$gh" pr create --base main --head "changelog-$tag" \
			--title "Fold the entries shipped in $tag under its heading" \
			--body "Automated by \`.github/workflows/release-weekly.yml\`. The entries of \`## Unreleased\` that were in $tag move under \`## $tag\`; later entries stay."
	fi
	;;
esac
