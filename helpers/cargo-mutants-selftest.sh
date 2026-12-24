#!/bin/sh
# shellcheck shell=sh
# helpers/cargo-mutants-selftest.sh: prove helpers/cargo-mutants.sh keeps cargo-mutants' exit
# status, names MUTANTS_TEST_MEMORY_BYTES when the unmutated baseline fails under its limit, and
# passes on a signal while waiting for cargo-mutants to end.
#
#     helpers/cargo-mutants-selftest.sh

set -eu
cd "$(dirname "$0")/.."
helper="$(pwd)/helpers/cargo-mutants.sh"
dir="$(mktemp -d "${TMPDIR:-/tmp}/cargo-mutants-selftest.XXXXXX")"
trap 'rm -rf "$dir"' EXIT
fail() { echo "cargo-mutants-selftest: $1" >&2; exit 1; }

unset MUTANTS_TEST_MEMORY_BYTES CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER

mkdir "$dir/bin"
cat >"$dir/bin/rustc" <<'RUSTC'
#!/bin/sh
printf '%s\n' 'rustc 1.83.0 (stand-in)' 'host: x86_64-unknown-linux-gnu'
RUSTC
cat >"$dir/bin/prlimit" <<'PRLIMIT'
#!/bin/sh
exit 0
PRLIMIT
cat >"$dir/bin/cargo" <<'CARGO'
#!/bin/sh
if [ -n "${FAKE_ENDED:-}" ]; then
	trap 'sleep 1; : >"$FAKE_ENDED"; exit 1' TERM
fi
if [ -n "${FAKE_RUNNER:-}" ]; then
	printf '%s\n' "${CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER-}" >"$FAKE_RUNNER"
fi
if [ -n "${FAKE_ARGS:-}" ]; then
	printf '%s\n' "$@" >"$FAKE_ARGS"
fi
if [ -n "${FAKE_STARTED:-}" ]; then
	: >"$FAKE_STARTED"
fi
if [ -n "${FAKE_ENDED:-}" ]; then
	sleep 30 &
	wait $!
	exit 1
fi
exit "${FAKE_STATUS:-0}"
CARGO
chmod +x "$dir/bin/rustc" "$dir/bin/prlimit" "$dir/bin/cargo"

cat >"$dir/want-args" <<'ARGS'
mutants
--exclude-re
verification::
--exclude-re
proofs::
--exclude-re
interleavings::
--exclude
**/src/**/proofs.rs
--exclude
**/src/**/verification.rs
--exclude
**/src/**/interleavings.rs
--jobs
2
--list
ARGS
want_args="$(cat "$dir/want-args")"

# 1. A baseline failure under a limit the script set exits 4 and says how to raise the limit.
rc=0
MUTANTS_TEST_MEMORY_BYTES=1073741824 FAKE_STATUS=4 \
	FAKE_RUNNER="$dir/runner1" FAKE_ARGS="$dir/args1" \
	PATH="$dir/bin:$PATH" sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err1" || rc=$?
[ "$rc" -eq 4 ] || fail "case 1: helper exited $rc, expected 4"
[ "$(cat "$dir/runner1")" = 'prlimit --as=1073741824 --' ] ||
	fail "case 1: runner is '$(cat "$dir/runner1")'"
[ "$(cat "$dir/args1")" = "$want_args" ] ||
	fail "case 1: cargo-mutants arguments were '$(cat "$dir/args1")'"
grep -q '1024 MiB' "$dir/err1" || fail "case 1: stderr names no 1024 MiB limit"
grep -q 'unmutated baseline' "$dir/err1" ||
	fail "case 1: stderr has no baseline-limit line"
grep -q 'MUTANTS_TEST_MEMORY_BYTES' "$dir/err1" ||
	fail "case 1: the baseline-limit line does not name MUTANTS_TEST_MEMORY_BYTES"

# 2. Other statuses pass through unchanged, with no baseline-limit line.
for status in 0 2 3; do
	rc=0
	MUTANTS_TEST_MEMORY_BYTES=1073741824 FAKE_STATUS="$status" \
		FAKE_RUNNER="$dir/runner2-$status" FAKE_ARGS="$dir/args2-$status" \
		PATH="$dir/bin:$PATH" sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err2-$status" || rc=$?
	[ "$rc" -eq "$status" ] ||
		fail "case 2: helper exited $rc for cargo-mutants status $status"
	if grep -Eq 'unmutated baseline|MUTANTS_TEST_MEMORY_BYTES' "$dir/err2-$status"; then
		fail "case 2: status $status printed a baseline-limit line"
	fi
done

# 3. A zero limit sets no runner and prints neither line.
rc=0
MUTANTS_TEST_MEMORY_BYTES=0 FAKE_STATUS=4 \
	FAKE_RUNNER="$dir/runner3" FAKE_ARGS="$dir/args3" \
	PATH="$dir/bin:$PATH" sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err3" || rc=$?
[ "$rc" -eq 4 ] || fail "case 3: helper exited $rc, expected 4"
[ -z "$(cat "$dir/runner3")" ] || fail "case 3: runner is '$(cat "$dir/runner3")'"
[ ! -s "$dir/err3" ] || fail "case 3: stderr is '$(cat "$dir/err3")'"

# 4. A runner the caller set is kept, with neither line.
rc=0
MUTANTS_TEST_MEMORY_BYTES=1073741824 \
	CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER='caller-runner --' \
	FAKE_STATUS=4 FAKE_RUNNER="$dir/runner4" FAKE_ARGS="$dir/args4" \
	PATH="$dir/bin:$PATH" sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err4" || rc=$?
[ "$rc" -eq 4 ] || fail "case 4: helper exited $rc, expected 4"
[ "$(cat "$dir/runner4")" = 'caller-runner --' ] ||
	fail "case 4: caller's runner became '$(cat "$dir/runner4")'"
[ ! -s "$dir/err4" ] || fail "case 4: stderr is '$(cat "$dir/err4")'"

# 5. With no override and no caller runner, the share comes from the host.
[ -r /proc/meminfo ] && command -v nproc >/dev/null ||
	fail "case 5: this host has no /proc/meminfo or nproc"
rc=0
FAKE_STATUS=4 FAKE_RUNNER="$dir/runner5" FAKE_ARGS="$dir/args5" \
	PATH="$dir/bin:$PATH" sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err5" || rc=$?
[ "$rc" -eq 4 ] || fail "case 5: helper exited $rc, expected 4"
runner5="$(cat "$dir/runner5")"
case "$runner5" in
'prlimit --as='*' --')
	bytes=${runner5#'prlimit --as='}
	bytes=${bytes%' --'}
	case "$bytes" in
	'' | *[!0-9]*) fail "case 5: runner has no byte count: $runner5" ;;
	esac
	;;
*) fail "case 5: runner is '$runner5'" ;;
esac
grep -q 'unmutated baseline' "$dir/err5" ||
	fail "case 5: stderr has no baseline-limit line"

# 6. timeout ends the helper, which passes TERM on to cargo-mutants.
rc=0
FAKE_ENDED="$dir/ended6" FAKE_STARTED="$dir/started6" \
	MUTANTS_TEST_MEMORY_BYTES=1073741824 PATH="$dir/bin:$PATH" \
	timeout --kill-after=10s 1s sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err6" || rc=$?
[ "$rc" -eq 124 ] || fail "case 6: timeout exited $rc, expected 124"
[ -e "$dir/ended6" ] || fail "case 6: the stand-in cargo did not get TERM"

# 7. TERM to the helper alone still reaches cargo-mutants.
FAKE_ENDED="$dir/ended7" FAKE_STARTED="$dir/started7" \
	MUTANTS_TEST_MEMORY_BYTES=1073741824 PATH="$dir/bin:$PATH" \
	sh "$helper" --jobs 2 --list >/dev/null 2>"$dir/err7" &
helper_pid=$!
i=0
while [ ! -e "$dir/started7" ] && [ "$i" -lt 100 ]; do
	sleep 0.1
	i=$((i + 1))
done
if [ ! -e "$dir/started7" ]; then
	kill -TERM "$helper_pid" 2>/dev/null || :
	wait "$helper_pid" || :
	fail "case 7: the stand-in cargo never started"
fi
kill -TERM "$helper_pid"
rc=0
wait "$helper_pid" || rc=$?
[ "$rc" -eq 1 ] || fail "case 7: helper exited $rc after TERM, expected 1"
[ -e "$dir/ended7" ] || fail "case 7: the stand-in cargo did not get TERM"

echo "cargo-mutants selftest: ok"
