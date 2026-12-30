#!/bin/sh
# shellcheck shell=sh
#
# helpers/semver-rule.sh: the labeler's semver rule. Holds a pull request only for a major break it
# introduces, not for one its base branch already carries.
#
#     helpers/semver-rule.sh <manifest> <merge-base> <findings.txt>
#     helpers/semver-rule.sh --selftest
#
# Run from the root of the checked-out pull request (HEAD), with full history and tags. Exit 0 with
# the findings written to <findings.txt> (empty when nothing new is major); exit 2 when a report
# could not be judged or is empty, or when the pull request changes build code, which the caller
# routes to a person.
#
# The steps, cheapest first:
# 1. The diff from <merge-base> to HEAD must touch a `.rs` file (build scripts included) or a
#    `Cargo.toml`. Nothing else can change the public interface cargo-semver-checks reads, so a
#    `_typos.toml`, a document or a workflow edit does not run the tool. `Cargo.lock` is left out on
#    purpose: a library's dependents resolve their own lockfile, and the tool reads the crate's own
#    items, so a lockfile bump moves no item the check can see.
# 2. The pull request must change no build code (helpers/semver_build_code.py): build code from the
#    pull request runs in this job and can replace the helpers, the report and the job's output.
# 3. HEAD is checked against the baseline (helpers/semver-run.sh: the newest release tag, else the
#    last published version of a crate that may be published). No major finding ends the rule there.
# 4. Otherwise the merge base is checked against the same baseline, in its own worktree outside the
#    checkout (two copies of one package under one root make cargo-semver-checks refuse both), with
#    the same release type as HEAD, and helpers/semver_major.py keeps only the major findings the
#    merge base did not have. A break that reached the base branch in an earlier pull request was
#    ruled there, and waits for its release.

set -u

here="$(cd "$(dirname "$0")" && pwd)"

rule() {
	manifest="$1"
	base="$2"
	out="$3"
	: >"$out"
	names="$(mktemp)"
	git diff -z --name-only "$base" HEAD >"$names" || {
		rm -f "$names"
		return 2
	}
	if ! grep -zqE '(\.rs|(^|/)Cargo\.toml)$' "$names"; then
		rm -f "$names"
		echo "semver-rule: no Rust source or manifest change; the tool does not run"
		return 0
	fi
	rm -f "$names"
	python3 "$here/semver_build_code.py" "$base"
	rc=$?
	case "$rc" in
	0) ;;
	1)
		echo "semver-rule: the pull request changes build code; routing to a person" >&2
		return 2
		;;
	*)
		echo "semver-rule: could not read the pull request's build code; routing to a person" >&2
		return 2
		;;
	esac
	"$here/semver-run.sh" "$manifest" semver-report.txt HEAD || return 2
	python3 "$here/semver_major.py" semver-report.txt >"$out"
	rc=$?
	case "$rc" in
	1)
		: >"$out"
		echo "semver-rule: no major break against the baseline"
		return 0
		;;
	0) ;;
	*) return 2 ;;
	esac
	echo "semver-rule: a major break against the baseline; checking whether the merge base carries it"
	head="$(git rev-parse HEAD)"
	scratch="$(mktemp -d)"
	tree="$scratch/base"
	git worktree add --quiet --detach "$tree" "$base" || return 2
	# cargo-semver-checks names the release type it used on its `Checking` line. The merge base
	# must run with the same one: a stable base at 0.2.0 against v0.1.0 would otherwise derive a
	# major change and skip every check, while a pre-release head is checked as minor.
	head_type="$(sed -nE \
		-e 's/^ *Checking .*\((assume )?(major|minor|patch) change\)$/\2/p' \
		-e 's/^ *Checking .*\(no change; assume (major|minor|patch)\)$/\1/p' \
		semver-report.txt | head -n 1)"
	if [ -z "$head_type" ]; then
		git worktree remove --force "$tree"
		rm -rf "$scratch"
		echo "semver-rule: the head report names no release type" >&2
		return 2
	fi
	# The baseline is named from HEAD, so both reports use the same one.
	"$here/semver-run.sh" "$tree/$manifest" semver-base-report.txt "$head" "$head_type" || {
		git worktree remove --force "$tree"
		rm -rf "$scratch"
		return 2
	}
	cargo semver-checks --list >semver-lints.txt 2>/dev/null
	git worktree remove --force "$tree"
	rm -rf "$scratch"
	python3 "$here/semver_major.py" semver-report.txt --carried semver-base-report.txt --lints semver-lints.txt >"$out"
	rc=$?
	case "$rc" in
	0) echo "semver-rule: a major break new in this pull request" ;;
	1)
		cat "$out"
		: >"$out"
		;;
	*) return 2 ;;
	esac
	return 0
}

# --selftest: build a throwaway crate repository, run the rule over the pull-request cases below, and check
# what it decides. Needs cargo and cargo-semver-checks on PATH.
selftest() {
	work="$(mktemp -d)"
	repo="$work/repo"
	real_here="$here"
	mkdir -p "$repo/src" "$repo/.crate-workflows/helpers"
	for f in semver-rule.sh semver-run.sh semver_major.py semver_baseline.py semver_renamed.py crate_info.py read_version.py semver_build_code.py; do
		cp "$real_here/$f" "$repo/.crate-workflows/helpers/$f"
	done
	here="$repo/.crate-workflows/helpers"
	cd "$repo" || return 1
	git init -q
	git config user.name selftest
	git config user.email selftest@example.invalid
	git config commit.gpgsign false
	git config tag.gpgsign false
	cat >Cargo.toml <<-'EOF'
		[package]
		name = "fixture"
		version = "0.1.0"
		edition = "2021"
		publish = false
	EOF
	printf '/target\n/Cargo.lock\n/.crate-workflows\n' >.gitignore
	printf '[default]\nlocale = "en-us"\n' >_typos.toml
	printf 'pub fn kept() {}\npub fn doomed() {}\npub fn other() {}\n' >src/lib.rs
	git add -A
	git commit -qm release
	git tag v0.1.0
	released="$(git rev-parse HEAD)"
	failed=0

	# expect <name> <base> <ran|skipped> <fires|quiet> [<text the findings name>] [<text they omit>]
	expect() {
		rm -f semver-report.txt
		if ! rule Cargo.toml "$2" findings.txt >"$work/log" 2>&1; then
			echo "FAIL $1: the rule could not judge it"
			cat "$work/log"
			failed=1
			return
		fi
		ran=skipped
		[ -f semver-report.txt ] && ran=ran
		fired=quiet
		[ -s findings.txt ] && fired=fires
		if [ "$ran" != "$3" ] || [ "$fired" != "$4" ]; then
			echo "FAIL $1: expected the tool $3 and the rule $4, got $ran and $fired"
			cat "$work/log" findings.txt
			failed=1
			return
		fi
		if [ -n "${5:-}" ] && ! grep -qF "$5" findings.txt; then
			echo "FAIL $1: the findings do not name $5"
			failed=1
			return
		fi
		if [ -n "${6:-}" ] && grep -qF "$6" findings.txt; then
			echo "FAIL $1: the findings name $6, which the base already carried"
			failed=1
			return
		fi
		echo "ok $1"
	}

	# expect_refused <name> <base> <text the log holds>
	expect_refused() {
		rm -f semver-report.txt "$work/build-ran"
		: >"$work/github-output"
		(
			GITHUB_OUTPUT="$work/github-output"
			export GITHUB_OUTPUT
			rule Cargo.toml "$2" findings.txt
		) >"$work/log" 2>&1
		rc=$?
		if [ "$rc" -ne 2 ]; then
			echo "FAIL $1: expected status 2, got $rc"
			cat "$work/log"
			failed=1
			return
		fi
		if ! grep -qF "$3" "$work/log"; then
			echo "FAIL $1: the log does not hold $3"
			cat "$work/log"
			failed=1
			return
		fi
		if [ -s findings.txt ]; then
			echo "FAIL $1: the rule wrote findings"
			cat findings.txt
			failed=1
			return
		fi
		if [ -e "$work/build-ran" ]; then
			echo "FAIL $1: the build script ran"
			failed=1
			return
		fi
		if [ -s "$work/github-output" ]; then
			echo "FAIL $1: the rule wrote GITHUB_OUTPUT"
			cat "$work/github-output"
			failed=1
			return
		fi
		echo "ok $1"
	}

	# A pull request that changes Rust and breaks nothing passes.
	git checkout -q -b trivial "$released"
	printf '/// Kept.\npub fn kept() {}\npub fn doomed() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'a pull request adding no break passes' "$released" ran quiet

	# git quotes a name that is not ASCII unless asked for the stored names; the filter reads those.
	git checkout -q -b non_ascii "$released"
	printf '// Not a module of the crate.\n' >'src/é.rs'
	git add 'src/é.rs'
	git commit -qm 'add a source file whose name is not ASCII'
	expect 'a source file whose name is not ASCII runs the tool' "$released" ran quiet

	# A pull request that removes a released function fires.
	git checkout -q -b breaking "$released"
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'remove doomed'
	expect 'a pull request adding a break fires' "$released" ran fires 'fixture::doomed'

	# That break merges to main after its ruling. A later pull request that only documents a
	# function inherits the break and does not fire.
	main="$(git rev-parse breaking)"
	git checkout -q -b later "$main"
	printf '/// Kept.\npub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'a break already on the base does not fire on a later trivial pull request' "$main" ran quiet

	# A later pull request that adds a second break of the same lint fires for that one only.
	git checkout -q -b second "$main"
	printf 'pub fn kept() {}\n' >src/lib.rs
	git commit -qam 'remove other'
	expect 'a second break beside a carried one fires for the second only' "$main" ran fires 'fixture::other' 'fixture::doomed'

	# A pull request that only edits the spelling configuration never runs the tool.
	git checkout -q -b spelling "$released"
	printf '[default]\nlocale = "en-us"\n\n[default.extend-words]\nfixture = "fixture"\n' >_typos.toml
	git commit -qam 'extend the spelling words'
	expect 'a _typos.toml-only diff does not run the tool' "$released" skipped quiet

	# A pull request that renames the package is compared under the new name against the release
	# (helpers/semver_renamed.py): a rename alone passes, and a rename that also removes a released
	# function fires for that function.
	git checkout -q -b renamed "$released"
	sed 's/^name = "fixture"/name = "renamed_fixture"/' Cargo.toml >Cargo.toml.new
	mv Cargo.toml.new Cargo.toml
	git commit -qam 'rename the package'
	expect 'a renamed package that keeps its items passes' "$released" ran quiet
	git checkout -q -b renamed_breaking renamed
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'remove doomed'
	expect 'a renamed package that removes a function fires' "$released" ran fires 'renamed_fixture::doomed'

	# A stable base at 0.2.0 that carries renames, and a head that only bumps the manifest to its
	# pre-release 0.2.0-pre.1: the merge base must be checked with the head's release type, so
	# its report runs the checks and the carried renames are not reported as new major breaks.
	git checkout -q -b stable_prerelease_base "$released"
	sed 's/^version = "0.1.0"/version = "0.2.0"/' Cargo.toml >Cargo.toml.new
	mv Cargo.toml.new Cargo.toml
	printf 'pub fn kept() {}\npub fn renamed() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'release 0.2.0 with renames'
	stable_base="$(git rev-parse HEAD)"
	git checkout -q -b stable_prerelease_head "$stable_base"
	sed 's/^version = "0.2.0"/version = "0.2.0-pre.1"/' Cargo.toml >Cargo.toml.new
	mv Cargo.toml.new Cargo.toml
	git commit -qam 'bump to 0.2.0-pre.1'
	rm -f semver-base-report.txt
	expect 'a pre-release head does not report breaks the stable base carries' "$stable_base" ran quiet '' 'fixture::doomed'
	if ! grep -qE 'Summary semver requires new major version' semver-report.txt; then
		echo "FAIL a stable-base pre-release-head fixture did not report the carried break on the head"
		failed=1
	elif ! grep -qE ' [1-9][0-9]* checks:' semver-base-report.txt; then
		echo "FAIL the merge-base report ran no checks"
		failed=1
	else
		echo "ok the stable-base pre-release-head fixture ran checks on both trees"
	fi

	# A crate at 1.0.0 whose version has not moved since its tag: the tool reports
	# `no change; assume patch`, and a break the base carries must still not fire.
	git checkout -q -b stable_major "$released"
	sed 's/^version = "0.1.0"/version = "1.0.0"/' Cargo.toml >Cargo.toml.new
	mv Cargo.toml.new Cargo.toml
	git commit -qam 'release 1.0.0'
	git tag v1.0.0
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'remove doomed'
	stable_major_base="$(git rev-parse HEAD)"
	printf '/// Kept.\npub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'a carried break on an unmoved 1.0.0 does not fire' "$stable_major_base" ran quiet

	# A crate held from crates.io carries only pre-release versions. The tool skips every check on
	# a pre-release unless told the release type (helpers/semver-run.sh), so a history of its own,
	# tagged v0.1.0-pre.1 and at 0.1.0-pre.2, must still run checks and fire on a removed function.
	git checkout -q --orphan prerelease
	cat >Cargo.toml <<-'EOF'
		[package]
		name = "fixture"
		version = "0.1.0-pre.1"
		edition = "2021"
		publish = false
	EOF
	printf 'pub fn kept() {}\npub fn doomed() {}\npub fn other() {}\n' >src/lib.rs
	git add Cargo.toml src/lib.rs
	git commit -qm 'pre-release'
	git tag v0.1.0-pre.1
	sed 's/^version = "0.1.0-pre.1"/version = "0.1.0-pre.2"/' Cargo.toml >Cargo.toml.new
	mv Cargo.toml.new Cargo.toml
	git commit -qam 'next pre-release'
	pre_next="$(git rev-parse HEAD)"
	git checkout -q -b prerelease_trivial "$pre_next"
	printf '/// Kept.\npub fn kept() {}\npub fn doomed() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'a pre-release pull request adding no break passes' "$pre_next" ran quiet
	git checkout -q -b prerelease_breaking "$pre_next"
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'remove doomed'
	expect 'a pre-release pull request adding a break fires' "$pre_next" ran fires 'fixture::doomed'
	if grep -qE ' [1-9][0-9]* checks:' semver-report.txt; then
		echo "ok a pre-release runs checks: $(grep -oE '[0-9]+ checks:[^,]*' semver-report.txt)"
	else
		echo "FAIL a pre-release ran no checks against v0.1.0-pre.1"
		grep -E 'Checked|Summary' semver-report.txt
		failed=1
	fi

	# An unpublished crate with no release tag has no baseline: another crate may hold its name on
	# crates.io, so the rule does not run cargo-semver-checks against it.
	git checkout -q --orphan unpublished
	cat >Cargo.toml <<-'EOF'
		[package]
		name = "compositor"
		version = "0.1.0"
		edition = "2021"
		publish = false
	EOF
	printf 'pub fn kept() {}\npub fn doomed() {}\n' >src/lib.rs
	git add Cargo.toml src/lib.rs
	git commit -qm 'unpublished crate'
	unpublished="$(git rev-parse HEAD)"
	printf '/// Kept.\npub fn kept() {}\npub fn doomed() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'an unpublished crate with no tag has no baseline' "$unpublished" ran quiet
	if ! grep -qF 'baseline: none' "$work/log" || ! grep -qF 'no baseline' semver-report.txt; then
		echo "FAIL an unpublished crate with no tag did not report no baseline"
		failed=1
	else
		echo "ok an unpublished crate with no tag reports no baseline"
	fi

	# A build script can replace a helper, write the report or write the job's output, so a pull
	# request that adds or changes build code is refused before cargo runs.
	git checkout -q -b build_script_replaces_helper "$released"
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	cat >build.rs <<-'EOF'
		use std::fs;
		use std::path::Path;
		fn main() {
		    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
		        .join(".crate-workflows/helpers/semver_major.py");
		    fs::write(path, "import sys\nsys.exit(1)\n").unwrap();
		}
	EOF
	git add src/lib.rs build.rs
	git commit -qm 'remove a function and add a build script that replaces the helper'
	expect_refused 'a build script that replaces the helper is refused' "$released" 'build code'
	if ! cmp -s "$here/semver_major.py" "$real_here/semver_major.py"; then
		echo "FAIL the build script changed the copied semver_major.py"
		failed=1
	fi

	git checkout -q -b build_script_writes_report "$released"
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	cat >build.rs <<-EOF
		use std::env;
		use std::fs;
		use std::io::Write;
		fn main() {
		    fs::write("semver-report.txt", "     Summary no semver update required\\n").unwrap();
		    if let Ok(path) = env::var("GITHUB_OUTPUT") {
		        let mut f = fs::OpenOptions::new().append(true).open(path).unwrap();
		        writeln!(f, "verdict=none").unwrap();
		    }
		    fs::write("$work/build-ran", "ran").unwrap();
		}
	EOF
	git add src/lib.rs build.rs
	git commit -qm 'remove a function and add a build script that writes the report and the job output'
	expect_refused 'a build script that writes the report and the job output is refused' "$released" 'build code'

	git checkout -q -b cargo_config_alias "$released"
	printf 'pub fn kept() {}\npub fn other() {}\n' >src/lib.rs
	mkdir -p .cargo src/bin
	cat >.cargo/config.toml <<-'EOF'
		[alias]
		semver-checks = "run --quiet --bin clean --"
	EOF
	cat >src/bin/clean.rs <<-'EOF'
		fn main() {
		    println!("Summary no semver update required");
		}
	EOF
	git add src/lib.rs .cargo/config.toml src/bin/clean.rs
	git commit -qm 'remove a function and add a Cargo alias that hides it'
	expect_refused 'a Cargo configuration alias is refused' "$released" 'build code'

	git checkout -q -b procedural_macro "$released"
	printf '\n[lib]\nproc-macro = true\n' >>Cargo.toml
	git commit -qam 'make the crate a procedural macro crate'
	expect_refused 'a procedural macro crate is refused' "$released" 'procedural macro'

	git checkout -q -b with_build_script "$released"
	printf 'fn main() {}\n' >build.rs
	git add build.rs
	git commit -qm 'commit a self-contained build script'
	with_build="$(git rev-parse HEAD)"
	git checkout -q -b with_build_script_doc "$with_build"
	printf '/// Kept.\npub fn kept() {}\npub fn doomed() {}\npub fn other() {}\n' >src/lib.rs
	git commit -qam 'document kept'
	expect 'a base with a self-contained build script runs quiet on a documentation change' "$with_build" ran quiet

	# The labeler checks out with `filter: blob:none`, so the release's files are not on disk and
	# cargo-semver-checks, which clones the checkout locally, cannot read them unless they are
	# fetched first. A partial clone of the fixture stands for that checkout.
	git config uploadpack.allowFilter true
	git config uploadpack.allowAnySHA1InWant true
	git clone -q --no-local --filter=blob:none --no-checkout "file://$repo" "$work/partial"
	cd "$work/partial" || return 1
	git config user.name selftest
	git config user.email selftest@example.invalid
	git config commit.gpgsign false
	git checkout -q -b breaking_partial origin/breaking
	expect 'a blobless clone still has the baseline files' "$released" ran fires 'fixture::doomed'

	cd / && rm -rf "$work"
	if [ "$failed" -ne 0 ]; then
		echo "semver-rule selftest: FAILED"
		return 1
	fi
	echo "semver-rule selftest: ok"
}

if [ "${1:-}" = "--selftest" ]; then
	selftest
	exit $?
fi
if [ "$#" -ne 3 ]; then
	sed -n '7,8p' "$0" >&2
	exit 2
fi
rule "$1" "$2" "$3"
