#!/bin/sh
# shellcheck shell=sh
#
# helpers/semver-run.sh: run cargo-semver-checks against the previous release tag.
#
#     helpers/semver-run.sh <manifest> <report.txt> [ref] [release-type]
#
# The baseline is the newest release tag of this crate before <ref> (default HEAD): `v<x>.<y>.<z>`
# in a repository of one crate, `<crate>-v<x>.<y>.<z>` in a repository of several
# (helpers/crate_info.py tag-prefix), named by helpers/semver_baseline.py and passed as --baseline-rev, so a crate that has never been
# published has a baseline too. With no such tag a crate that may be published falls back to the
# last published version on crates.io, while a crate that may not be published (`publish = false`
# or an empty registry list, helpers/crate_info.py, PUBLISHED) has no version of its own there
# and no baseline, so the tool does not run and the report says so. A package renamed
# since its tag is compared under its new name against the tag's files (helpers/semver_renamed.py),
# so a rename alone is no break and a rename that also drops an item is that break.
#
# The release type is the tool's own choice from the two versions, except for a pre-release
# manifest (`0.1.0-pre.3`): the tool treats a pre-release as a major change and skips every check,
# so the report would say nothing. A pre-release is checked as a minor release
# (`--release-type minor`), and a break against the baseline is reported as it would be before a
# minor release. A stable version keeps the tool's choice. An optional fourth argument,
# `release-type`, is `major`, `minor` or `patch` and overrides both: the tool is passed
# `--release-type` with it whatever the manifest's version says, so helpers/semver-rule.sh can
# check the merge base with the release type it checked the head with.
#
# The report is the text the tool prints, progress and findings together (it has no JSON output),
# also copied to semver.err for the callers' failure paths; the exit status of the tool is swallowed here on purpose,
# because a finding is the caller's to judge (helpers/semver_major.py), and this script says so on
# stderr. The baseline chosen goes to stdout as `baseline: <tag>`, `baseline: last published`, or
# `baseline: none` when the crate may not be published and has no release tag; the first two are
# followed by `, checked as a <release-type> release` when a pre-release manifest or a fourth
# argument chose one.
# Needs full history with tags (checkout fetch-depth 0). A blobless checkout (`filter: blob:none`)
# is fine: the baseline's files are fetched here first, because cargo-semver-checks clones the
# checkout locally and a local clone cannot fetch a file the checkout lacks.

set -u

manifest="$1"
report="$2"
ref="${3:-HEAD}"
here="$(dirname "$0")"

prefix="$(python3 "$here/crate_info.py" tag-prefix "$manifest")" || {
	echo "semver-run: could not read the tag prefix of $manifest" >&2
	exit 1
}
version="$(python3 "$here/read_version.py" "$manifest")" || {
	echo "semver-run: could not read the version of $manifest" >&2
	exit 1
}
release_type="${4:-}"
if [ -z "$release_type" ]; then
	# A pre-release is the part after `-`, before any `+` build metadata.
	case "${version%%+*}" in
	*-*)
		release_type=minor
		;;
	esac
fi
# The arguments after this are the release type's: none for a stable version with no fourth argument.
set --
as=""
case "$release_type" in
"")
	;;
major|minor|patch)
	set -- --release-type "$release_type"
	as=", checked as a $release_type release"
	;;
*)
	echo "semver-run: unknown release type '$release_type'" >&2
	exit 1
	;;
esac
tag=""
if tag="$(python3 "$here/semver_baseline.py" --ref "$ref" --tag-prefix "$prefix")"; then
	echo "baseline: $tag$as"
	# Reading every file of the tag fetches the missing ones in one batch; a full clone has them.
	top="$(git -C "$(dirname "$manifest")" rev-parse --show-toplevel)" || exit 1
	git -C "$top" archive "$tag" >/dev/null || {
		echo "semver-run: could not read the files of $tag" >&2
		exit 1
	}
	# A package renamed since the tag is followed to it (helpers/semver_renamed.py): the tag's
	# files under the new name are the baseline, so the tool compares the same items.
	scratch="$(mktemp -d)"
	renamed="$(python3 "$here/semver_renamed.py" "$manifest" "$tag" "$scratch")"
	case "$?" in
	0) cargo semver-checks --manifest-path "$manifest" --baseline-root "$renamed" "$@" --color never >"$report" 2>&1 ;;
	1) cargo semver-checks --manifest-path "$manifest" --baseline-rev "$tag" "$@" --color never >"$report" 2>&1 ;;
	*)
		rm -rf "$scratch"
		echo "semver-run: could not follow a renamed package to $tag" >&2
		exit 1
		;;
	esac
	rc=$?
	rm -rf "$scratch"
	(exit "$rc")
else
	rc=$?
	if [ "$rc" -ne 1 ]; then
		echo "semver-run: could not choose a baseline tag (exit $rc)" >&2
		exit 1
	fi
	python3 "$here/crate_info.py" published "$manifest" >/dev/null
	published=$?
	case "$published" in
	0)
		echo "baseline: last published$as"
		cargo semver-checks --manifest-path "$manifest" "$@" --color never >"$report" 2>&1
		;;
	1)
		echo "baseline: none"
		echo "no baseline (the crate may not be published and has no release tag)" >"$report"
		cp "$report" semver.err
		echo "semver-run: the crate may not be published and has no release tag; no baseline" >&2
		exit 0
		;;
	*)
		echo "semver-run: could not read whether $manifest may be published" >&2
		exit 1
		;;
	esac
fi
rc=$?
cp "$report" semver.err
echo "semver-run: cargo semver-checks exited $rc; the report is judged by semver_major.py" >&2
exit 0
