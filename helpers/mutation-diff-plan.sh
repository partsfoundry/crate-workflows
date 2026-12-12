#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutation-diff-plan.sh: how many jobs `check / mutation-diff` splits the changed lines'
# mutants over.
#
#     helpers/mutation-diff-plan.sh <manifest-path> <base-rev> <mutants-per-shard> [<most-shards>]
#
# The mutants are the ones helpers/mutation-diff.sh tests: `cargo mutants --list --in-diff` over the
# same diff, through helpers/cargo-mutants.sh. The count of shards is ceil(mutants / per-shard), at
# most <most-shards> (default 8; check.yml's `mutation-diff-most-shards`, at most 256, the
# size of a matrix), so a small diff takes one job and a large one a bounded number,
# whose shares then grow past <mutants-per-shard>.
#
# Writes to GITHUB_OUTPUT when it is set: `decision` (`shards`, or `none` for a diff that makes no
# mutant), `count` and `shards`, the matrix's list. Exit 0 with a decision; anything else is a
# failure to count, which decides nothing.

set -eu

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
	echo "usage: mutation-diff-plan.sh <manifest-path> <base-rev> <mutants-per-shard> [<most-shards>]" >&2
	exit 1
fi
manifest="$1"
base="$2"
per="$3"
most="${4:-8}"
helpers="$(cd "$(dirname "$0")" && pwd)"
for figure in "$per" "$most"; do
	case "$figure" in '' | *[!0-9]* | 0*)
		echo "mutation-diff plan: '$figure' is not a whole number above zero" >&2
		exit 1
		;;
	esac
done
if [ "$most" -gt 256 ]; then
	echo "mutation-diff plan: $most shards is over the 256 a matrix holds" >&2
	exit 1
fi
root="$(python3 "$helpers/crate_info.py" workspace-root "$manifest")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$(dirname "$manifest")"
git rev-parse --verify --quiet "$base^{commit}" >/dev/null || {
	echo "mutation-diff plan: the base $base does not resolve; the check cannot guess the diff" >&2
	exit 1
}
# --text: an attribute that marks Rust as binary must not hide its lines from the diff.
git -C "$root" diff --text --no-ext-diff --relative "$base" HEAD >"$work/pr.diff"
"$helpers/cargo-mutants.sh" --list --json --in-diff "$work/pr.diff" >"$work/mutants.json" 2>"$work/stderr" || {
	cat "$work/stderr" >&2
	exit 1
}
cat "$work/stderr" >&2
# cargo-mutants prints no list in three cases, and says which on stderr (its messages as of the
# pinned 27.1.0). Printing neither is a lister that failed quietly.
if [ ! -s "$work/mutants.json" ] &&
	! grep -qE 'Diff changes no Rust source files|Diff file is empty|No mutants to filter' "$work/stderr"; then
	echo "mutation-diff plan: cargo-mutants listed nothing and did not say why" >&2
	exit 1
fi
mutants="$(jq -s 'add // [] | length' "$work/mutants.json")"
shards=$(((mutants + per - 1) / per))
[ "$shards" -le "$most" ] || shards="$most"
if [ "$mutants" -gt 0 ] && [ "$shards" -lt 1 ]; then
	echo "mutation-diff plan: $mutants mutants came to $shards shards" >&2
	exit 1
fi
if [ "$mutants" -eq 0 ]; then
	decision=none
	echo "==> mutation-diff: the diff makes no mutants, so there is nothing to test"
else
	decision=shards
	echo "==> mutation-diff: $mutants mutants in $shards shard(s)"
fi
if [ -n "${GITHUB_OUTPUT:-}" ]; then
	{
		echo "decision=$decision"
		echo "count=$shards"
		echo "shards=$(jq -cn --argjson n "$shards" '[range($n)]')"
	} >>"$GITHUB_OUTPUT"
fi
