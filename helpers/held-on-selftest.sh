#!/bin/sh
# shellcheck shell=sh
#
# helpers/held-on-selftest.sh: proves helpers/held-on.jq's form and helpers/held-on-check.sh's
# verdict for each target state, against a stand-in `gh`. Run it from the repository root:
# sh helpers/held-on-selftest.sh

set -eu

cd "$(dirname "$0")/.."
jqf="$PWD/helpers/held-on.jq"
check="$PWD/helpers/held-on-check.sh"
fail=0

# parse <label> <body> <want, space-separated>
parse() {
	got="$(printf '%s' "$2" | jq -Rrs --arg repo o/r -f "$jqf" | tr '\n' ' ' | sed 's/ $//')"
	if [ "$got" != "$3" ]; then
		echo "held-on selftest: $1: got '$got', wanted '$3'" >&2
		fail=1
	fi
}

parse "bare number names this repository" "Held on #12" "o/r#12"
parse "another repository" "Held on example/basalt#56, which carries the pin" "example/basalt#56"
parse "quote, bullet and emphasis prefixes" "x
> Held on #1
- Held on #2
**Held on #3** for now
	 * Held on a.b/c-d_e#4" "o/r#1 o/r#2 o/r#3 a.b/c-d_e#4"
parse "case does not matter" "held ON #5" "o/r#5"
parse "a CRLF body" "$(printf 'Held on #6\r\nHeld on #7\r\n')" "o/r#6 o/r#7"
parse "several lines, repeats once" "Held on #3
held on a/b#4
Held on #3" "o/r#3 a/b#4"
parse "mid-line is a sentence" "We were Held on #7 once" ""
parse "a person is not a target" "Held on the architect: the ruling" ""
parse "the number ends at a word character" "Held on #12abc" ""
parse "punctuation ends the number" "Held on #12." "o/r#12"
parse "one target a line" "Held on #1 and #2" "o/r#1"
parse "Blocked-by is another line" "Blocked-by: #9" ""
parse "no space before the target" "Held on#9" ""

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# The stand-in gh answers `api repos/<o>/<r>/issues/<n> --jq <filter>` from FAKE_<n>, a JSON issue;
# an unset FAKE_<n> is an unreadable target.
cat >"$work/gh" <<'STUB'
#!/bin/sh
n="${2##*/}"
eval "json=\${FAKE_$n:-}"
[ -n "$json" ] || exit 1
printf '%s' "$json" | jq -r "$4"
STUB
chmod +x "$work/gh"

# verdict <label> <body> <want exit> <want output, grep pattern>
verdict() {
	set +e
	out="$(HELD_ON_GH="$work/gh" HELD_ON_BODY="$2" sh "$check" o/r 99)"
	rc=$?
	set -e
	if [ "$rc" != "$3" ] || ! printf '%s\n' "$out" | grep -q -- "$4"; then
		echo "held-on selftest: $1: exit $rc, output:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
}

export FAKE_1='{"state":"closed","pull_request":{"merged_at":"2026-11-29T00:00:00Z"}}'
export FAKE_2='{"state":"open","pull_request":{"merged_at":null}}'
export FAKE_3='{"state":"closed","pull_request":{"merged_at":null}}'
export FAKE_4='{"state":"open"}'

verdict "no line passes" "nothing here" 0 "^$"
verdict "a merged target releases" "Held on #1" 0 "o/r#1 merged"
verdict "an open target holds" "Held on #2" 1 "o/r#2 HOLDS: still open"
verdict "closed without merging holds" "Held on #3" 1 "o/r#3 HOLDS: closed without merging"
verdict "an issue holds" "Held on #4" 1 "o/r#4 HOLDS: it is an issue"
verdict "an unreadable target holds" "Held on #5" 1 "o/r#5 HOLDS: could not read it"
verdict "one held of two fails" "Held on #1
Held on #2" 1 "o/r#2 HOLDS"
verdict "the failure names every held target" "Held on #2
Held on #3" 1 "o/r#3 HOLDS"

[ "$fail" = 0 ] && echo "held-on selftest: ok"
exit "$fail"
