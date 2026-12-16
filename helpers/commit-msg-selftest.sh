#!/bin/sh
#
# helpers/commit-msg-selftest.sh: prove scaffold/.githooks/commit-msg refuses a commit with no
# Co-Authored-By: trailer and passes everything else, against a scratch repository (no tree state,
# no cargo).
#
#     helpers/commit-msg-selftest.sh
#
# Cases, each a way the hook would silently stop gating:
#   1. a message with a subject and no trailer: refused.
#   2. the trailer present: passes, in any case.
#   3. a trailer only inside a '#' comment line: refused.
#   4. an empty message, which is an editor preparing one: passes.
#   5. end to end: a real `git commit` through core.hooksPath is refused, then accepted.

set -e
cd "$(dirname "$0")/.."
hook="$(pwd)/scaffold/.githooks/commit-msg"
[ -x "$hook" ] || { echo "commit-msg-selftest: $hook is missing or not executable" >&2; exit 1; }
dir="$(mktemp -d "${TMPDIR:-/tmp}/commit-msg-selftest.XXXXXX")"
trap 'rm -rf "$dir"' EXIT
fail() { echo "commit-msg-selftest: $1" >&2; exit 1; }

git init -q "$dir/repo"
cd "$dir/repo"

# expect <pass|refuse> <label> <message>
expect() {
    want="$1"; label="$2"; body="$3"
    printf '%s\n' "$body" >"$dir/msg"
    "$hook" "$dir/msg" >/dev/null 2>&1 && got=pass || got=refuse
    [ "$got" = "$want" ] || fail "$label: wanted $want, got $got"
}

plain="why this change

body text"

expect refuse "no trailer" "$plain"
expect pass "trailer" "$plain

Co-Authored-By: Example Model <noreply@example.com>"
expect pass "lowercase trailer" "$plain

co-authored-by: Another Model <noreply@example.com>"
expect refuse "trailer only in a comment" "$plain
# Co-Authored-By: Example Model <noreply@example.com>"
expect pass "an empty message" ""

# End to end through core.hooksPath, the way a new crate wires it.
git config core.hooksPath "$(dirname "$hook")"
git config user.email t@example.com; git config user.name t
echo a >f; git add f
if git commit -q -m "unsigned" 2>/dev/null; then fail "end to end: an unsigned commit was accepted"; fi
git commit -q -m "signed

Co-Authored-By: Example Model <noreply@example.com>" || fail "end to end: a signed commit was refused"
echo "commit-msg-selftest: ok"
