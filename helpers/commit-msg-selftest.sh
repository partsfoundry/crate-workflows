#!/bin/sh
#
# helpers/commit-msg-selftest.sh: prove scaffold/.githooks/commit-msg asks the Co-Authored-By:
# trailer of an agent's commit only and passes everything else, against a scratch repository (no
# tree state, no cargo).
#
#     helpers/commit-msg-selftest.sh
#
# Cases, each a way the hook would silently stop gating:
#   1. a person's commit, with no harness variable set: accepted without a trailer.
#   2. an agent's commit for each harness marker (CLAUDECODE=1, OPENCODE=1, HERMES_SESSION_ID):
#      refused without a trailer.
#   3. a marker that is not 1 (CLAUDECODE=0): accepted without a trailer.
#   4. the trailer present on an agent's commit: passes, in any case.
#   5. a trailer only inside a '#' comment line: refused on an agent's commit.
#   6. an empty trailer value: refused on an agent's commit.
#   7. an empty message, which is an editor preparing one: passes.
#   8. a merge in progress (MERGE_HEAD exists): accepted without a trailer on an agent's commit.
#   9. end to end: a real `git commit` through core.hooksPath refuses an agent's unsigned commit,
#      accepts its signed commit, and accepts a person's unsigned commit.

set -e
cd "$(dirname "$0")/.."
hook="$(pwd)/scaffold/.githooks/commit-msg"
[ -x "$hook" ] || { echo "commit-msg-selftest: $hook is missing or not executable" >&2; exit 1; }
dir="$(mktemp -d "${TMPDIR:-/tmp}/commit-msg-selftest.XXXXXX")"
trap 'rm -rf "$dir"' EXIT
fail() { echo "commit-msg-selftest: $1" >&2; exit 1; }

git init -q "$dir/repo"
cd "$dir/repo"

# expect <pass|refuse> <label> <env> <message>: run the hook with no harness variable set, then
# with the one NAME=value assignment in <env> (or none when <env> is '-').
expect() {
    want="$1"; label="$2"; envspec="$3"; body="$4"
    printf '%s\n' "$body" >"$dir/msg"
    got=pass
    if [ "$envspec" = "-" ]; then
        env -u CLAUDECODE -u OPENCODE -u HERMES_SESSION_ID "$hook" "$dir/msg" >/dev/null 2>&1 || got=refuse
    else
        env -u CLAUDECODE -u OPENCODE -u HERMES_SESSION_ID "$envspec" "$hook" "$dir/msg" >/dev/null 2>&1 || got=refuse
    fi
    [ "$got" = "$want" ] || fail "$label: wanted $want, got $got"
}

plain="why this change

body text"

expect pass "a person's commit" - "$plain"
expect refuse "Claude Code agent" CLAUDECODE=1 "$plain"
expect refuse "opencode agent" OPENCODE=1 "$plain"
expect refuse "Hermes agent" HERMES_SESSION_ID=ses_x "$plain"
expect pass "marker not 1" CLAUDECODE=0 "$plain"
expect pass "agent with trailer" CLAUDECODE=1 "$plain

Co-Authored-By: Example Model <noreply@example.com>"
expect pass "agent with lowercase trailer" CLAUDECODE=1 "$plain

co-authored-by: Another Model <noreply@example.com>"
expect refuse "trailer only in a comment" CLAUDECODE=1 "$plain
# Co-Authored-By: Example Model <noreply@example.com>"
expect refuse "empty trailer value" CLAUDECODE=1 "$plain

Co-Authored-By:"
expect pass "an empty message" CLAUDECODE=1 ""
expect pass "an untouched editor template" CLAUDECODE=1 "# Please enter the commit message for your changes."

merge_head="$(git rev-parse --git-dir)/MERGE_HEAD"
: >"$merge_head"
expect pass "merge in progress" CLAUDECODE=1 "$plain"
rm -f "$merge_head"

# End to end through core.hooksPath, the way a new crate wires it.
git config core.hooksPath "$(dirname "$hook")"
git config user.email t@example.com; git config user.name t
echo a >f; git add f
if env -u CLAUDECODE -u OPENCODE -u HERMES_SESSION_ID CLAUDECODE=1 git commit -q -m "unsigned" 2>/dev/null; then
    fail "end to end: an agent's unsigned commit was accepted"
fi
env -u CLAUDECODE -u OPENCODE -u HERMES_SESSION_ID CLAUDECODE=1 git commit -q -m "signed

Co-Authored-By: Example Model <noreply@example.com>" ||
    fail "end to end: an agent's signed commit was refused"
echo b >g; git add g
env -u CLAUDECODE -u OPENCODE -u HERMES_SESSION_ID git commit -q -m "by a person" ||
    fail "end to end: a person's commit was refused"
echo "commit-msg-selftest: ok"
