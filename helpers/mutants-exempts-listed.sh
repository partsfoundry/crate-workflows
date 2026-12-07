#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutants-exempts-listed.sh: every mutation exemption names a line that holds a mutant, or
# names as many mutants as it counts.
#
#     helpers/mutants-exempts-listed.sh <manifest-path> <exempts-file>
#
# An exemption keyed by `file:line` is left behind when a line added above it moves the mutant away,
# and one keyed by the mutation goes stale when the mutation is renamed or removed. The changed-lines run cannot call it stale (helpers/mutants_gate.py), and the full
# run takes too long for every pull request. Listing the mutants takes seconds and tests nothing. The
# list comes through helpers/cargo-mutants.sh, so it is the set the other runs see; an entry of another
# crate of the repository is left to that crate's own run.
#
# Exit 0 when every entry is on a mutant's line or names its mutants, 1 when one does not or the list
# cannot be read.

set -eu

if [ "$#" -ne 2 ]; then
	echo "usage: mutants-exempts-listed.sh <manifest-path> <exempts-file>" >&2
	exit 1
fi
manifest="$1"
exempts="$2"
case "$exempts" in /*) ;; *) exempts="$PWD/$exempts" ;; esac
helpers="$(cd "$(dirname "$0")" && pwd)"
prefix="$(python3 "$helpers/crate_info.py" prefix "$manifest")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$(dirname "$manifest")"
"$helpers/cargo-mutants.sh" --list --json >"$work/mutants.json"
python3 "$helpers/mutants_gate.py" --prefix "$prefix" --listed "$work/mutants.json" "$exempts"
