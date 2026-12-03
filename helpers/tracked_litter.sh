#!/bin/sh
#
# helpers/tracked_litter.sh: refuse tracked files that are build or test output.
#
# Two kinds, over the repository of the working directory: a tracked file its own ignore rules name,
# and cargo-mutants' output directory, refused whether or not the repository ignores it, because a
# repository without the rule would otherwise commit it unseen. The rest of scaffold/.gitignore is
# not applied here: it names fuzz/corpus, which some crates track on purpose. Run as
# `check / standalone`'s tracked-but-ignored step and by script/lint. Exit 0 clean, 1 on a finding.

set -eu

litter=$(git ls-files -ci --exclude-standard -x mutants.out -x mutants.out.old -- "$(git rev-parse --show-cdup).")
[ -z "$litter" ] || {
	echo "tracked output; git rm --cached it and ignore it: $litter" >&2
	exit 1
}
