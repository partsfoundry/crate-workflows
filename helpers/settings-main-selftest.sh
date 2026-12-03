#!/bin/sh
# shellcheck shell=sh
#
# helpers/settings-main-selftest.sh: runs script/apply-settings (dry run) and script/check-settings
# end to end, against the real settings file and a stand-in `gh`, so the topics and the description
# each reach the output of the whole script and not only their helper functions. Run it from the
# repository root: sh helpers/settings-main-selftest.sh

set -eu

cd "$(dirname "$0")/.."
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fail=0
repo=partsfoundry/rsext4

# The stand-in answers `gh api` from the files in $work: live.json for the repository read, cargo.toml
# for the raw Cargo.toml, an empty list for a list and an empty object for anything else.
mkdir "$work/bin"
cat >"$work/bin/gh" <<'STUB'
#!/bin/sh
for last; do :; done
case "$last" in
repos/partsfoundry/rsext4) cat "$STUB_DIR/live.json" ;;
repos/partsfoundry/rsext4/contents/Cargo.toml) cat "$STUB_DIR/cargo.toml" ;;
*/rulesets | *labels*) echo '[]' ;;
*) echo '{}' ;;
esac
STUB
chmod +x "$work/bin/gh"
printf '[package]\nname = "rsext4"\ndescription = "A stand-in description"\n' >"$work/cargo.toml"

# check <label> <live topics as a JSON list> <live description> <metadata.topics wanted: yes|no> <metadata.description wanted: yes|no>
check() {
	printf '{"topics": %s, "description": "%s"}\n' "$2" "$3" >"$work/live.json"
	rc=0
	out="$(STUB_DIR="$work" PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
	# Exit 0 is a match and 1 is a difference; anything else, or a traceback, is a crash.
	if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: $1: check-settings crashed (exit $rc):" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	for pair in "topics:$4" "description:$5"; do
		key="metadata.${pair%%:*}"
		want="${pair##*:}"
		if printf '%s' "$out" | grep -q "$key"; then got=yes; else got=no; fi
		if [ "$got" != "$want" ]; then
			echo "settings-main selftest: $1: finding for $key is '$got', wanted '$want'" >&2
			fail=1
		fi
	done
}

shared='"rust","no-std","formal-verification","kani"'
check "own and shared topics read back" "[$shared,\"filesystem\"]" "A stand-in description" no no
check "a lost own topic is reported" "[$shared]" "A stand-in description" yes no
check "an unlisted live topic is reported" "[$shared,\"filesystem\",\"riscv\"]" "A stand-in description" yes no
check "a changed description is reported" "[$shared,\"filesystem\"]" "Something else" no yes

# apply <label> <topic list wanted in the output> [extra arguments]
apply() {
	label="$1"
	want="$2"
	shift 2
	rc=0
	out="$(python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" "$@" 2>&1)" || rc=$?
	# A dry run refuses nothing, so it must exit 0 and show no traceback.
	if [ "$rc" != 0 ] || printf '%s' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: apply-settings, $label: exit $rc, wanted a clean dry run:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if ! printf '%s\n' "$out" | grep -qF "topics will be $want"; then
		echo "settings-main selftest: apply-settings, $label: wanted 'topics will be $want' in:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
}

apply "shared and own topics" "['rust', 'no-std', 'formal-verification', 'kani', 'filesystem']"
apply "a --topic is added last" "['rust', 'no-std', 'formal-verification', 'kani', 'filesystem', 'extra']" --topic extra

[ "$fail" = 0 ] || exit 1
echo "settings-main selftest: ok"
