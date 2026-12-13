#!/bin/sh
#
# helpers/deny-each-lockfile-selftest.sh (provisional name): offline proof that
# deny-each-lockfile.sh skips what it is told to skip, refuses a lockfile with no manifest, and
# rejects bad options. It never runs cargo-deny.

set -e

here="$(cd "$(dirname "$0")" && pwd)"
engine="$here/deny-each-lockfile.sh"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

fail() {
    echo "deny-each-lockfile-selftest: case $1 failed: $2" >&2
    exit 1
}

cd "$scratch"
git init -q .
mkdir -p a vendor/x b
for d in a vendor/x; do
    echo '[package]' >"$d/Cargo.toml"
    echo 'version = 3' >"$d/Cargo.lock"
done
echo 'version = 3' >b/Cargo.lock
git add -A

# Case 1: a lockfile with no manifest is refused.
status=0
"$engine" --list --skip vendor/ >out 2>err || status=$?
[ "$status" -eq 1 ] || fail 1 "expected exit 1, got $status"
grep -q 'b/Cargo.lock' err || fail 1 "stderr does not name b/Cargo.lock"

# Case 2: with that lockfile gone, the vendored one is skipped.
git -c user.name=t -c user.email=t@example.com rm -q -f b/Cargo.lock
status=0
"$engine" --list --skip vendor/ >out 2>err || status=$?
[ "$status" -eq 0 ] || fail 2 "expected exit 0, got $status"
[ "$(cat out)" = "a/Cargo.toml" ] || fail 2 "expected only a/Cargo.toml, got: $(cat out)"

# Case 3: with no --skip, both manifests are kept.
status=0
"$engine" --list >out 2>err || status=$?
[ "$status" -eq 0 ] || fail 3 "expected exit 0, got $status"
printf 'a/Cargo.toml\nvendor/x/Cargo.toml\n' >want
cmp -s out want || fail 3 "expected both manifests, got: $(cat out)"

# Case 4: an unknown option is a usage error.
status=0
"$engine" --bogus >out 2>err || status=$?
[ "$status" -eq 2 ] || fail 4 "expected exit 2, got $status"

# Case 5: a missing version file stops the run before any cargo-deny call.
status=0
"$engine" --skip vendor/ --version-file does-not-exist >out 2>err || status=$?
[ "$status" -eq 2 ] || fail 5 "expected exit 2, got $status"
grep -q 'no cargo-deny version pinned' err || fail 5 "stderr lacks the pin message"

echo ok
