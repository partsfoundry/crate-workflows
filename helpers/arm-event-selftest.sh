#!/bin/sh
# shellcheck shell=sh
#
# helpers/arm-event-selftest.sh (name provisional): proves which events start the arm workflow, and
# whose act counts on each. It takes the first step of the judge job out of
# .github/workflows/arm.yml, runs it on made-up events, and gives the sender it prints to
# helpers/bot_pull_request.py decide with the verdict `arm` or `review`. No network.
# Run it from the repository root: sh helpers/arm-event-selftest.sh

set -eu

cd "$(dirname "$0")/.."

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

failures=0
fail() {
	echo "FAIL $1"
	failures=$((failures + 1))
}

types='    types: [opened, reopened, synchronize, ready_for_review]'
for caller in scaffold/caller-workflows/arm.yml .github/workflows/arm-this-repository.yml; do
	grep -qxF "$types" "$caller" || fail "$caller does not start on:$types"
done

awk '
	/^      - / { step = ($0 == "      - name: the pull request to judge"); script = 0 }
	step && script { sub(/^          /, ""); print }
	step && /^        run: \|$/ { script = 1 }
' .github/workflows/arm.yml >"$work/step.sh"
grep -q 'event_head=' "$work/step.sh" || {
	echo "FAIL arm.yml has no step \"the pull request to judge\" that prints event_head"
	exit 1
}

# The cases below set the step's environment and pass its sender on by hand, so hold the lines of
# arm.yml that do both.
while IFS= read -r line; do
	[ "$(grep -cxF -- "$line" .github/workflows/arm.yml)" -eq 1 ] || fail "arm.yml does not hold once: $line"
done <<'EOF'
          EVENT_ACTION: ${{ github.event.action }}
          SENDER: ${{ github.event.sender.login }}
          SENDER: ${{ steps.target.outputs.sender }}
          if [ -n "$SENDER" ]; then
            arguments+=(--sender "$SENDER")
EOF

head=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa

# step <input number> <dry run> <event number> <action> <author> <sender>: the step's exit code
step() {
	: >"$work/out"
	INPUT_NUMBER="$1" DRY_RUN="$2" EVENT_NUMBER="$3" EVENT_HEAD="$head" EVENT_ACTION="$4" \
		AUTHOR="$5" SENDER="$6" GITHUB_OUTPUT="$work/out" bash "$work/step.sh" >"$work/log" 2>&1
}

# case_verdict <name> <action> <author> <sender> <want sender> <verdict> <want decision>
case_verdict() {
	if ! step 0 false 7 "$2" "$3" "$4"; then
		fail "$1: the step exited non-zero: $(cat "$work/log")"
		return
	fi
	grep -qx "sender=$5" "$work/out" || fail "$1: want sender=$5, got $(grep '^sender=' "$work/out")"
	printf '{"user": {"login": "%s"}, "labels": [], "auto_merge": null}' "$3" >"$work/pull.json"
	actual="$(sed -n 's/^sender=//p' "$work/out")"
	decision="$(python3 helpers/bot_pull_request.py decide --verdict "$6" --head "$head" \
		--event-head "$head" --pull-request-json "$work/pull.json" ${actual:+--sender "$actual"})"
	case "$decision" in
	"action: $7
"*) ;;
	*) fail "$1: want action: $7, got $decision" ;;
	esac
}

# case_ <name> <action> <author> <sender> <want sender> <want decision>
case_() {
	case_verdict "$1" "$2" "$3" "$4" "$5" arm "$6"
}

app="$(python3 helpers/organization.py app-logins | head -n 1)"
dependabot='dependabot[bot]'

# grep reads a login's [bot] as a bracket expression, so the wanted sender escapes it.
quoted() { printf '%s' "$1" | sed 's/[][]/\\&/g'; }

case_ "our app opens" opened "$app" "$app" '' arm
case_ "our app pushes" synchronize "$app" "$app" "$(quoted "$app")" arm
case_ "a person pushes to our app's" synchronize "$app" someone someone none
case_ "a person reopens our app's" reopened "$app" someone someone none
case_ "a person marks our app's ready" ready_for_review "$app" someone someone none
case_ "our app marks its own ready" ready_for_review "$app" "$app" "$(quoted "$app")" arm
case_ "an event no caller names, on our app's" labeled "$app" someone someone none
case_ "a person pushes to Dependabot's" synchronize "$dependabot" someone someone review
case_ "a person reopens Dependabot's" reopened "$dependabot" someone '' arm
case_ "a person marks Dependabot's ready" ready_for_review "$dependabot" someone '' arm
case_ "a person marks a person's ready" ready_for_review someone someone someone none
case_ "our app pushes to Dependabot's" synchronize "$dependabot" "$app" "$(quoted "$app")" arm
case_verdict "our app pushes a forged commit to Dependabot's" synchronize "$dependabot" "$app" \
	"$(quoted "$app")" review review
case_verdict "a person reopens after a forged commit on Dependabot's" reopened "$dependabot" \
	someone '' review review

if ! step 9 true 7 ready_for_review "$app" someone || ! grep -qx 'number=9' "$work/out" ||
	! grep -qx 'sender=' "$work/out"; then
	fail "a dry run of another pull request takes no sender"
fi
if step 9 false 7 ready_for_review "$app" someone; then
	fail "another pull request without a dry run is refused"
fi
if step 0 false '' '' '' ''; then
	fail "an event with no pull request is refused"
fi

if [ "$failures" -ne 0 ]; then
	echo "arm-event selftest: $failures case(s) failed"
	exit 1
fi
echo "arm-event selftest: all cases pass"
