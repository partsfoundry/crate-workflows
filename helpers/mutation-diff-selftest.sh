#!/bin/sh
# shellcheck shell=sh
#
# helpers/mutation-diff-selftest.sh: helpers/mutation-diff.sh against the fixture crate, with the
# real cargo-mutants, on three diffs from fixtures/mutation-diff/:
#
# - exempted.patch touches the clamp line, whose one survivor .github/mutants-exempts lists: pass;
# - untested.patch adds a function no test pins: its survivors fail the check;
# - a change to sample/README.md alone makes no mutants: pass, saying so;
# - untested-workspace-member.patch adds the same kind of function to a crate that is a member of
#   a workspace (sample-workspace/), whose mutants cargo-mutants names from the workspace root: the
#   diff must be taken from there too, or it matches nothing and the check passes having tested
#   nothing. The survivors must fail it.
#
# First, helpers/mutants-exempts-listed.sh passes the sample and fails it once lines inserted above
# the exempted one leave its number on a line without a mutant. Then one inserted line, which leaves that
# number on the neighbor's mutant: the list passes it, and helpers/mutants_exempts_moved.py refuses it.
#
# Then the untested function again under nextest, which must also fail, in mutants and not in a
# broken run, from a run whose log shows nextest; and a test tool that is neither, which must be
# refused.
#
# Then the shards: helpers/mutation-diff-plan.sh on a diff with mutants (as many shards as it needs,
# and no more than the most it may have) and on one without, and through cargo-mutants each of the
# untested function's shards, whose mutants together must be the plan's count, and a shard with no
# mutant, which must be refused. helpers/mutation-diff-verdict.sh must pass its three cases only.
#
# Then the cap, reached on purpose and not by runner speed: a stand-in `cargo` on PATH sleeps far
# past a cap of about a second, so `timeout` always ends the run, and a stand-in `gh` on PATH
# answers the Actions API reads `mutation_plan.py verify` makes. Its one green run of mutation.yml
# is at the commit in FAKE_GREEN_SHA, recorded as FAKE_RECORD:
#
# - no full run anywhere: fail;
# - a green full run at the head commit: pass;
# - a green full run at another commit, which the stand-in answers even to a listing at the head:
#   fail, refused on the run's own head_sha;
# - a green run at the head commit that tested nothing (`deferred`): fail.
#
# Each case is committed on a throwaway detached worktree of this checkout (a shallow checkout
# holds one, where a clone may not) and judged against its parent.

set -eu

cd "$(dirname "$0")/.."
root="$(pwd)"
work="$(mktemp -d)"
trap 'git -C "$root" worktree remove --force "$work/repo" 2>/dev/null; rm -rf "$work"' EXIT
git worktree add -q --detach "$work/repo" HEAD
cd "$work/repo"

case_of() {
	# $1 = label, $2 = expected exit (0 or 1); the change is already in the working tree.
	git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "$1"
	rc=0
	sh "$root/helpers/mutation-diff.sh" "${3:-sample/Cargo.toml}" HEAD^ .github/mutants-exempts 5 || rc=$?
	git reset -q --hard HEAD^
	if [ "$rc" -ne "$2" ]; then
		echo "mutation-diff selftest: $1 exited $rc, want $2" >&2
		exit 1
	fi
	echo "==> mutation-diff selftest: $1 exited $rc, as it should"
}

# A line-keyed exemption goes stale when lines are inserted above its mutant, and both the list and
# the diff name the entry. The key is read from the tree: the sample's line numbers move whenever a
# doc block is added above the mutant, so a number written down here breaks on another lane's edit.
line="$(awk '/if sum > 100 \{/ {print NR; exit}' sample/src/lib.rs)"
entry="src/lib.rs:$line # >= is equivalent: sum == 100 returns 100 under both operators"
printf '%s\n' "$entry" >"$work/line-keyed"
sh "$root/helpers/mutants-exempts-listed.sh" sample/Cargo.toml "$work/line-keyed"
sed -i '1i // one more line\n// and another' sample/src/lib.rs
rc=0
sh "$root/helpers/mutants-exempts-listed.sh" sample/Cargo.toml "$work/line-keyed" >"$work/out" 2>&1 || rc=$?
git reset -q --hard HEAD
cat "$work/out"
if [ "$rc" -ne 1 ] || ! grep -q "src/lib.rs:$line is exempted but no mutant is on that line" "$work/out"; then
	echo "mutation-diff selftest: a shifted exemption exited $rc, want 1 and its name" >&2
	exit 1
fi
# The diff check reads the tracked file at both revisions, so its case commits the key on its own
# first, and the reset below takes the tree back to the shipped entries.
{
	grep '^#' .github/mutants-exempts || :
	printf '%s\n' "$entry"
} >"$work/tracked"
cp "$work/tracked" .github/mutants-exempts
git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false commit -qam "a line-keyed exemption"
sed -i '1i // one more line' sample/src/lib.rs
git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false commit -qam "one more line"
sh "$root/helpers/mutants-exempts-listed.sh" sample/Cargo.toml .github/mutants-exempts
rc=0
python3 "$root/helpers/mutants_exempts_moved.py" sample/Cargo.toml HEAD^ >"$work/out" 2>&1 || rc=$?
git reset -q --hard HEAD~2
cat "$work/out"
if [ "$rc" -ne 1 ]; then
	echo "mutation-diff selftest: an exemption on the neighbor's mutant exited $rc, want 1" >&2
	exit 1
fi
sh "$root/helpers/mutants-exempts-listed.sh" sample-workspace/workspace_sample_contract/Cargo.toml .github/mutants-exempts

# helpers/mutants_exempts_convert.py rewrites the sample's line entry by its mutation, from a run
# over that line alone. The rewritten entry stays on its mutant when lines are added above it, in
# the list and in a changed-lines run that reaches the mutant, where the line entry was left behind.
# cargo-mutants prints a warning of its own for each missed mutant under Actions, so only the
# gate's line-form warning is looked for.
cp "$work/line-keyed" "$work/by-mutation"
python3 "$root/helpers/mutants_exempts_convert.py" --mutate sample/Cargo.toml "$work/by-mutation"
grep -qx 'src/lib.rs: replace > with >= in saturating_add_percent # >= is equivalent: sum == 100 returns 100 under both operators' "$work/by-mutation" || {
	cat "$work/by-mutation"
	echo "mutation-diff selftest: the converter did not rewrite the sample's line entry by its mutation" >&2
	exit 1
}
sed -i '1i // one more line\n// and another' sample/src/lib.rs
git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false commit -qam "two more lines"
sh "$root/helpers/mutants-exempts-listed.sh" sample/Cargo.toml "$work/by-mutation"
sed -i 's|    if sum > 100 { 100 } else { sum }|    if sum > 100 { 100 } else { sum } // the clamp|' sample/src/lib.rs
git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false commit -qam "the clamp, moved"
rc=0
sh "$root/helpers/mutation-diff.sh" sample/Cargo.toml HEAD^ "$work/by-mutation" 5 >"$work/out" 2>&1 || rc=$?
git reset -q --hard HEAD~2
if [ "$rc" -ne 0 ] || grep -q 'mutation exemption keyed by line' "$work/out"; then
	cat "$work/out"
	echo "mutation-diff selftest: an entry by mutation, moved down two lines, exited $rc, want 0 and no line-form warning" >&2
	exit 1
fi
echo "==> mutation-diff selftest: an entry by mutation followed its mutant down two lines"

# The fixtures anchor on the lines they change, so a doc block added above them in the sample moves
# its hunks: `-C1` keeps the context to the lines each change sits between, which a comment cannot
# shift. A fixture that no longer holds its own lines still fails to apply.
git apply -C1 "$root/fixtures/mutation-diff/exempted.patch"
case_of "an exempted survivor on a changed line" 0
git apply -C1 "$root/fixtures/mutation-diff/untested.patch"
case_of "an untested function" 1
printf '\nOne more line.\n' >>sample/README.md
case_of "a diff with no Rust" 0
git apply -C1 "$root/fixtures/mutation-diff/untested-workspace-member.patch"
case_of "an untested function in a workspace member" 1 sample-workspace/workspace_sample_contract/Cargo.toml
export MUTATION_DIFF_TEST_TOOL=nextest
git apply -C1 "$root/fixtures/mutation-diff/untested.patch"
git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "survivors under nextest"
sh "$root/helpers/mutation-diff.sh" sample/Cargo.toml HEAD^ .github/mutants-exempts 5 >"$work/out" 2>&1 && {
	cat "$work/out"
	echo "mutation-diff selftest: an untested function under nextest passed" >&2
	exit 1
}
git reset -q --hard HEAD^
grep -q '^MISSED' "$work/out" || {
	cat "$work/out"
	echo "mutation-diff selftest: nextest reported no survivor" >&2
	exit 1
}
grep -q 'nextest run' sample/mutants.out/log/baseline.log || {
	echo "mutation-diff selftest: the run did not use nextest" >&2
	exit 1
}
echo "==> mutation-diff selftest: an untested function under nextest failed, as it should"
export MUTATION_DIFF_TEST_TOOL=other
printf '\nOne more line.\n' >>sample/README.md
case_of "an unknown test tool" 1
unset MUTATION_DIFF_TEST_TOOL
plan_case() {
	# $1 = label, $2 = mutants per shard, $3 = most shards, $4 = the decision; leaves $shards, $list.
	GITHUB_OUTPUT="$work/plan" sh "$root/helpers/mutation-diff-plan.sh" sample/Cargo.toml HEAD^ "$2" "$3"
	got="$(sed -n 's/^decision=//p' "$work/plan")"
	shards="$(sed -n 's/^count=//p' "$work/plan")"
	list="$(sed -n 's/^shards=//p' "$work/plan")"
	rm "$work/plan"
	if [ "$got" != "$4" ]; then
		echo "mutation-diff selftest: $1 decided '$got', want $4" >&2
		exit 1
	fi
	echo "==> mutation-diff selftest: $1 decided $got with $shards shard(s)"
}
printf '\nOne more line.\n' >>sample/README.md
git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "plan: no Rust"
plan_case "the plan of a diff with no Rust" 1 8 none
git reset -q --hard HEAD^
git apply -C1 "$root/fixtures/mutation-diff/untested-workspace-member.patch"
git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "plan: another member"
GITHUB_OUTPUT="$work/plan" sh "$root/helpers/mutation-diff-plan.sh" sample-workspace/workspace_sample_fixture/Cargo.toml HEAD^ 1
grep -qx 'decision=none' "$work/plan" || {
	echo "mutation-diff selftest: Rust in another workspace member was not planned as none" >&2
	exit 1
}
rm "$work/plan"
git reset -q --hard HEAD^
printf '\n// A comment.\n' >>sample/src/lib.rs
git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "plan: a comment"
plan_case "the plan of a Rust comment" 1 8 none
git reset -q --hard HEAD^
mkdir "$work/quiet"
printf '#!/bin/sh\n[ "$1" = mutants ] && exit 0\nexec "%s" "$@"\n' "$(command -v cargo)" >"$work/quiet/cargo"
chmod +x "$work/quiet/cargo"
PATH="$work/quiet:$PATH" sh "$root/helpers/mutation-diff-plan.sh" sample/Cargo.toml HEAD^ 1 2>/dev/null && {
	echo "mutation-diff selftest: the plan took a list that was empty without a reason" >&2
	exit 1
}
git apply -C1 "$root/fixtures/mutation-diff/untested.patch"
git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "plan: untested"
plan_case "the plan at one mutant a shard" 1 100 shards
mutants="$shards"
if [ "$list" != "$(jq -cn --argjson n "$mutants" '[range($n)]')" ]; then
	echo "mutation-diff selftest: $mutants shards were listed as $list" >&2
	exit 1
fi
plan_case "the plan at its most shards" 1 1 shards
if [ "$mutants" -lt 2 ] || [ "$shards" -ne 1 ] || [ "$list" != '[0]' ]; then
	echo "mutation-diff selftest: $mutants mutants planned as $shards shards, $list" >&2
	exit 1
fi
plan_case "the plan at one more than a shard holds" "$((mutants - 1))" 8 shards
[ "$shards" -eq 2 ] || { echo "mutation-diff selftest: want 2 shards" >&2; exit 1; }
plan_case "the plan of a full shard" "$mutants" 8 shards
[ "$shards" -eq 1 ] || { echo "mutation-diff selftest: want 1 shard" >&2; exit 1; }
echo '*.rs -diff' >.gitattributes
git add .gitattributes
git -c user.name=selftest -c user.email=selftest@invalid commit -q --amend --no-edit
plan_case "the plan with Rust marked as binary" "$mutants" 8 shards
git -c core.attributesFile=/dev/null rm -q .gitattributes
git -c user.name=selftest -c user.email=selftest@invalid commit -q --amend --no-edit
for figure in 0 257 x; do
	sh "$root/helpers/mutation-diff-plan.sh" sample/Cargo.toml HEAD^ 1 "$figure" 2>/dev/null && {
		echo "mutation-diff selftest: the plan took '$figure' as its most shards" >&2
		exit 1
	}
done
for figure in 0 -1 x ''; do
	sh "$root/helpers/mutation-diff-plan.sh" sample/Cargo.toml HEAD^ "$figure" 2>/dev/null && {
		echo "mutation-diff selftest: the plan took '$figure' mutants a shard" >&2
		exit 1
	}
done
survived=0
for k in 0 1; do
	MUTATION_DIFF_SHARD="$k/2" sh "$root/helpers/mutation-diff.sh" sample/Cargo.toml HEAD^ .github/mutants-exempts 5 || survived=$((survived + 1))
	jq -r '.outcomes[].scenario | objects | .Mutant.name' sample/mutants.out/outcomes.json >>"$work/tested"
done
# The same mutants as an unsharded list, each once. Every one of the fixture's survives, so both fail.
git -C sample diff --relative HEAD^ HEAD >"$work/whole.diff"
(cd sample && "$root/helpers/cargo-mutants.sh" --list --json --in-diff "$work/whole.diff") | jq -r '.[].name' | sort >"$work/whole"
sort "$work/tested" >"$work/tested.sorted"
if ! cmp "$work/whole" "$work/tested.sorted" || [ "$(wc -l <"$work/whole")" -ne "$mutants" ] || [ "$survived" -ne 2 ]; then
	cat "$work/whole" "$work/tested.sorted"
	echo "mutation-diff selftest: the two shards are not the $mutants mutants, or only $survived of them failed" >&2
	exit 1
fi
rc=0
MUTATION_DIFF_SHARD="$mutants/$((mutants + 1))" sh "$root/helpers/mutation-diff.sh" sample/Cargo.toml HEAD^ .github/mutants-exempts 5 >"$work/out" 2>&1 || rc=$?
cat "$work/out"
if [ "$rc" -eq 0 ] || ! grep -q 'tested no mutant' "$work/out"; then
	echo "mutation-diff selftest: a shard with no mutant exited $rc" >&2
	exit 1
fi
git reset -q --hard HEAD^
echo "==> mutation-diff selftest: the shards tested every mutant once, and an empty one was refused"
for plan in success failure cancelled skipped; do
	for decision in shards none exempt ''; do
		for result in success failure cancelled skipped; do
			want=1
			case "$plan/$decision/$result" in
			success/shards/success | success/none/skipped | success/exempt/skipped) want=0 ;;
			esac
			rc=0
			sh "$root/helpers/mutation-diff-verdict.sh" "$plan" "$decision" "$result" 2 >/dev/null || rc=$?
			if [ "$rc" -ne "$want" ]; then
				echo "mutation-diff selftest: the verdict on $plan/$decision/$result exited $rc, want $want" >&2
				exit 1
			fi
		done
	done
done
echo "==> mutation-diff selftest: the verdict passes its three cases only"
# The stand-in answers only the two reads verify makes; any other read is an error, so a change in
# what the helper asks is red here rather than silently unanswered. Its one run carries the fields
# an Actions run always carries, head_sha among them, and it answers a listing whatever commit the
# query names, as the release gate's own stand-in does: the run's head_sha is then what the reader
# compares, so a run at another commit is refused by the reader, not only by the query.
mkdir -p "$work/bin"
cat >"$work/bin/gh" <<'GH'
#!/bin/sh
[ "$1" = api ] || { echo "stand-in gh: unexpected $*" >&2; exit 1; }
case "$2" in
repos/partsfoundry/example/actions/workflows/mutation.yml/runs\?*)
	if [ -n "${FAKE_GREEN_SHA:-}" ]; then
		printf '{"workflow_runs":[{"id":4242,"status":"completed","conclusion":"success","head_sha":"%s","head_branch":"main","event":"workflow_dispatch"}]}\n' "$FAKE_GREEN_SHA"
	else
		echo '{"workflow_runs":[]}'
	fi
	;;
repos/partsfoundry/example/actions/runs/4242/jobs\?*)
	printf '{"jobs":[{"name":"mutation record [sample/Cargo.toml]: %s"}]}\n' "$FAKE_RECORD"
	;;
*)
	echo "stand-in gh: unexpected read $2" >&2
	exit 1
	;;
esac
GH
chmod +x "$work/bin/gh"
# helpers/cargo-mutants.sh execs `cargo mutants`, which this one turns into a sleep that outlasts
# every cap the cases pass. Any other cargo command (crate_info.py's `cargo metadata`) is the real one.
real_cargo="$(command -v cargo)"
cat >"$work/bin/cargo" <<CARGO
#!/bin/sh
[ "\$1" = mutants ] && exec sleep 300
exec "$real_cargo" "\$@"
CARGO
chmod +x "$work/bin/cargo"
full="full $(printf '%064d' 0 | tr 0 a)"

cap_case() {
	# $1 = label, $2 = expected exit, $3 = the green run's commit: none, head or other, $4 = its record.
	git apply -C1 "$root/fixtures/mutation-diff/untested.patch"
	git -c user.name=selftest -c user.email=selftest@invalid commit -q -am "$1"
	head="$(git rev-parse HEAD)"
	case "$3" in
	none) green="" ;;
	head) green="$head" ;;
	other) green="$(git rev-parse HEAD^)" ;;
	esac
	rc=0
	PATH="$work/bin:$PATH" FAKE_GREEN_SHA="$green" FAKE_RECORD="$4" \
		MUTATION_DIFF_REPOSITORY=partsfoundry/example MUTATION_DIFF_HEAD_SHA="$head" \
		MUTATION_DIFF_HEAD_REF=lane/example \
		sh "$root/helpers/mutation-diff.sh" sample/Cargo.toml HEAD^ .github/mutants-exempts 0.02 >"$work/out" 2>&1 || rc=$?
	git reset -q --hard HEAD^
	cat "$work/out"
	grep -q 'did not finish inside the 0.02-minute cap' "$work/out" || {
		echo "mutation-diff selftest: $1 did not reach the cap" >&2
		exit 1
	}
	if [ "$rc" -ne "$2" ]; then
		echo "mutation-diff selftest: $1 exited $rc, want $2" >&2
		exit 1
	fi
	if [ "$rc" -ne 0 ] && ! grep -qF 'gh workflow run mutation.yml -R partsfoundry/example --ref lane/example' "$work/out"; then
		echo "mutation-diff selftest: $1 failed without naming the dispatch command" >&2
		exit 1
	fi
	echo "==> mutation-diff selftest: $1 exited $rc, as it should"
}

cap_case "the cap reached, no full run" 1 none "$full"
cap_case "the cap reached, a green full run at the head" 0 head "$full"
cap_case "the cap reached, a green full run at another commit" 1 other "$full"
cap_case "the cap reached, a green run at the head that tested nothing" 1 head deferred
echo "mutation-diff selftest: ok"
