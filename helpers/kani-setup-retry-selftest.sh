#!/bin/sh
#
# Selftest for helpers/kani-setup-retry.sh, run by script/lint. A stub `cargo` on PATH plays a script
# of outcomes, so this needs no network and no Kani. It then runs each `Install Kani` step of
# proofs.yml and selftest.yml, as the workflow writes it, through three HTTP 502s on the helper's
# defaults. No green CI run exercises the retry, so a step that lost it would look exactly like a
# healthy download until the next outage.
#
# Name: provisional.

set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
helper="$root/helpers/kani-setup-retry.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() { echo "kani-setup-retry-selftest: $*" >&2; exit 1; }

# The stub logs each call. On the Nth `cargo kani setup` it plays the Nth line of $work/plan: "ok",
# or "<exit status> <error text>", where "bundle:" stands for kani-verifier's own error line.
mkdir "$work/bin"
cat > "$work/bin/cargo" <<'STUB'
#!/bin/sh
echo "$*" >> "$PLAN.calls"
[ "$*" = "kani setup" ] || exit 0
line=$(sed -n "$(grep -c '^kani setup$' "$PLAN.calls")p" "$PLAN")
[ "$line" = ok ] && { echo "[5/5] Successfully completed Kani first-time setup."; exit 0; }
text=${line#* }
echo "${text#bundle: }" >&2
case "$text" in "bundle: "*) echo "Error: Failed to download Kani release bundle" >&2 ;; esac
exit "${line%% *}"
STUB
# Each wait is logged and skipped, so the default waits can be checked without waiting.
printf '#!/bin/sh\necho "$1" >> "$PLAN.waits"\n' > "$work/bin/sleep"
chmod +x "$work/bin/cargo" "$work/bin/sleep"

# The 2026-12-22 failure, from nifeos/nife run 50935299111.
bad_gateway="1 bundle: curl: (22) The requested URL returned error: 502"

# play COMMAND...: run it against $work/plan; sets $out, $rc and $calls (the setup calls).
play() {
    : > "$work/plan.calls"
    : > "$work/plan.waits"
    set +e
    out=$(PATH="$work/bin:$PATH" PLAN="$work/plan" KANI_SETUP_RETRY_ATTEMPTS="${attempts-3}" \
        KANI_SETUP_RETRY_BACKOFF_SECONDS="${backoff-0}" GITHUB_ACTIONS=true "$@" 2>&1)
    rc=$?
    set -e
    calls=$(grep -c '^kani setup$' "$work/plan.calls" || true)
}
# run PLAN_LINES...: play the helper against a fresh plan.
run() {
    printf '%s\n' "$@" > "$work/plan"
    play "$helper"
}
# expect NAME EXIT CALLS: what the last play must have done.
expect() {
    [ "$rc" -eq "$2" ] || fail "$1: exit $rc, wanted $2 ($out)"
    [ "$calls" -eq "$3" ] || fail "$1: $calls setup calls, wanted $3 ($out)"
}
says() { printf '%s\n' "$out" | grep -q -- "$2" || fail "$1: the output lacks '$2' ($out)"; }

run ok ok
expect "first attempt passes" 0 1

run "$bad_gateway" ok
expect "one HTTP 502" 0 2
says "one HTTP 502" '^curl: (22) The requested URL returned error: 502$'
says "one HTTP 502" 'attempt 1 of 3 failed'

for transient in '(22) The requested URL returned error: 429' '(22) The requested URL returned error: 503' \
    '(5) stub' '(6) stub' '(7) stub' '(16) stub' '(18) stub' '(28) stub' '(35) stub' '(52) stub' \
    '(55) stub' '(56) stub' '(92) stub'; do
    run "1 bundle: curl: $transient" ok
    expect "curl $transient" 0 2
done

run "$bad_gateway" "$bad_gateway" "7 bundle: curl: (22) The requested URL returned error: 502" ok
expect "gives up loudly" 7 3
says "gives up loudly" '^::error title=Kani release bundle download::.*failed 3 of 3 attempts'

# Not transient, so one attempt and setup's own exit status: no such release, a certificate that does
# not verify, a bundle that does not unpack, and a download error from another step of the setup.
for real in 'bundle: curl: (22) The requested URL returned error: 404' \
    'bundle: curl: (60) SSL certificate problem: unable to get local issuer certificate' \
    'Error: Failed to extract the downloaded Kani release bundle' \
    'curl: (22) The requested URL returned error: 502'; do
    run "9 $real" ok
    expect "$real" 9 1
    says "$real" 'not retrying'
done

for bad in 0 03 three -1 99999999999999999999 1000; do
    attempts=$bad
    run ok
    expect "attempts '$bad'" 1 0
    says "attempts '$bad'" KANI_SETUP_RETRY_ATTEMPTS
done
unset attempts
attempts=999
run ok
expect "attempts '999'" 0 1
unset attempts
for bad in 1.5 08 -1; do
    backoff=$bad
    run ok
    expect "backoff '$bad'" 1 0
    says "backoff '$bad'" KANI_SETUP_RETRY_BACKOFF_SECONDS
done
unset backoff

# Each `Install Kani` step of a workflow, run as the runner runs it (bash -eo pipefail). An empty
# setting takes the default, which is what a runner uses: three failures must still pass.
attempts=
backoff=
mkdir "$work/temp"
# play_install_steps WORKFLOW WORKSPACE: play every Install Kani step of WORKFLOW from WORKSPACE.
play_install_steps() {
    workflow="$root/.github/workflows/$1"
    mkdir "$work/$1"
    awk -v out="$work/$1/step" '
        /^      - / { step = ($0 == "      - name: Install Kani"); body = 0; if (step) count++ }
        step && body && (/^          / || /^$/) { print substr($0, 11) > (out count ".sh"); next }
        step { body = ($0 == "        run: |") }
    ' "$workflow"
    steps=0
    for script in "$work/$1"/step*.sh; do
        [ -s "$script" ] || fail "found no Install Kani step in $1"
        steps=$((steps + 1))
        printf '%s\n' "$bad_gateway" "$bad_gateway" "$bad_gateway" ok > "$work/plan"
        play env GITHUB_WORKSPACE="$2" RUNNER_TEMP="$work/temp" \
            bash --noprofile --norc -eo pipefail "$script"
        expect "$1 Install Kani step $steps, three HTTP 502s" 0 4
        waits=$(tr '\n' ' ' < "$work/plan.waits")
        [ "$waits" = "5 15 45 " ] || fail "$1 Install Kani step $steps waited '$waits', wanted '5 15 45 '"
        grep -q "^install --locked kani-verifier --version $(cat "$root/.kani-version")\$" "$work/plan.calls" ||
            fail "$1 Install Kani step $steps does not install the pinned version"
        printf '%s\n' "9 bundle: curl: (22) The requested URL returned error: 404" ok > "$work/plan"
        play env GITHUB_WORKSPACE="$2" RUNNER_TEMP="$work/temp" \
            bash --noprofile --norc -eo pipefail "$script"
        expect "$1 Install Kani step $steps, HTTP 404" 9 1
    done
    named=$(grep -c 'cargo install --locked kani-verifier' "$workflow")
    [ "$steps" -eq "$named" ] || fail "ran $steps Install Kani steps, but $1 installs Kani $named times"
}
# A caller's job has this tree at .crate-workflows; selftest.yml's own job has it as the workspace.
mkdir "$work/workspace"
ln -s "$root" "$work/workspace/.crate-workflows"
play_install_steps proofs.yml "$work/workspace"
play_install_steps selftest.yml "$root"

echo "kani-setup-retry-selftest: ok"
