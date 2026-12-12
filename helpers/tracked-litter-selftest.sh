#!/bin/sh
#
# helpers/tracked-litter-selftest.sh: helpers/tracked_litter.sh over a clean repository, one that
# tracks a file it ignores, two that track cargo-mutants output without an ignore rule, and one that tracks a scratchpad.

set -eu

gate=$(cd "$(dirname "$0")" && pwd)/tracked_litter.sh
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT

# repository NAME FILE: a repository under $t that tracks FILE and src/lib.rs, with no ignore rule.
repository() {
	git init -q "$t/$1"
	mkdir -p "$t/$1/src" "$t/$1/$(dirname "$2")"
	: > "$t/$1/src/lib.rs"
	: > "$t/$1/$2"
	git -C "$t/$1" add -f .
}

repository clean fuzz/corpus/target/seed
(cd "$t/clean" && sh "$gate") || { echo "tracked_litter refused a clean tree" >&2; exit 1; }

repository ignored out.log
echo out.log > "$t/ignored/.gitignore"
repository mutants mutants.out/outcomes.json
repository mutants_old member/mutants.out.old/lock.json
repository scratch scratchpad/pull-request-body.md
for bad in ignored mutants mutants_old scratch; do
	if (cd "$t/$bad" && sh "$gate") 2>/dev/null; then
		echo "tracked_litter accepted the $bad fixture" >&2
		exit 1
	fi
done
if (cd "$t/mutants/src" && sh "$gate") 2>/dev/null; then
	echo "tracked_litter missed a finding from a subdirectory" >&2
	exit 1
fi
