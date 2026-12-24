#!/bin/sh
#
# Run `cargo kani setup`, retrying a failed download of the Kani release bundle, and fail loudly when
# every attempt has.
#
#     helpers/kani-setup-retry.sh
#
# # Why this exists
#
# `cargo kani setup` downloads its release bundle from GitHub with one curl attempt. On 2026-12-22 one
# HTTP 502 there failed two jobs in nifeos/nife and ejected a pull request from the merge queue. Every
# Kani and falsify shard of proofs.yml makes the same download, so each crate has the same exposure.
#
# # What it retries, and what it does not
#
# Only a failure whose output carries both kani-verifier's `Failed to download Kani release bundle`
# and a transient curl error: HTTP 429 or 5xx, or a transport error (a name lookup, connection, TLS
# connect, timeout, or a transfer cut short). Anything else fails on the first attempt with setup's
# own output and exit status: a version with no release (HTTP 404), a certificate that does not verify
# (curl 60), a bundle that does not unpack, a toolchain that does not install. The retry runs the same
# command again, so it fetches the same version from the same address with the same checks.
#
# KANI_SETUP_RETRY_ATTEMPTS (default 4) bounds the attempts. KANI_SETUP_RETRY_BACKOFF_SECONDS
# (default 5) is the first wait, tripled after each failure: 5, 15, 45. Each must be a whole number
# with no leading zero, and the attempts from 1 to 999. curl sets no limit of its own on a transfer
# that stalls, so there the job's timeout is the bound.
#
# helpers/kani-setup-retry-selftest.sh, run by script/lint, holds all of this against a stub cargo.
#
# Name: provisional.

set -eu

attempts=${KANI_SETUP_RETRY_ATTEMPTS:-4}
wait=${KANI_SETUP_RETRY_BACKOFF_SECONDS:-5}

# A value the loop's comparison cannot read, or one with more than three digits that can exceed
# the shell's integer type, would be false every time, and the loop would never end.
case "$attempts" in
0* | ????* | *[!0-9]*)
    echo "kani-setup-retry: KANI_SETUP_RETRY_ATTEMPTS must be a whole number above zero with at most three digits, found '$attempts'" >&2
    exit 1
    ;;
esac
case "$wait" in
0?* | *[!0-9]*)
    echo "kani-setup-retry: KANI_SETUP_RETRY_BACKOFF_SECONDS must be a whole number, found '$wait'" >&2
    exit 1
    ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

transient='curl: \((22\) The requested URL returned error: (429|5[0-9][0-9])|(5|6|7|16|18|28|35|52|55|56|92)\))'

n=1
while :; do
    # setup's output still streams to the job log; the copy is what the classifier reads. The exit
    # status crosses the pipe through a file because POSIX sh has no pipefail.
    {
        rc=0
        cargo kani setup 2>&1 || rc=$?
        echo "$rc" > "$work/rc"
    } | tee "$work/out"
    rc=$(cat "$work/rc")
    [ "$rc" -eq 0 ] && exit 0

    if ! grep -q 'Failed to download Kani release bundle' "$work/out" || ! grep -qE "$transient" "$work/out"; then
        echo "kani-setup-retry: \`cargo kani setup\` failed (exit $rc) with an error that is not a transient download; not retrying" >&2
        exit "$rc"
    fi

    if [ "$n" -ge "$attempts" ]; then
        msg="kani-setup-retry: \`cargo kani setup\` failed $n of $attempts attempts at the Kani release bundle download"
        echo "$msg" >&2
        # The annotation puts the line on the run's summary page, where a reader of a red check looks
        # first.
        [ -z "${GITHUB_ACTIONS:-}" ] || echo "::error title=Kani release bundle download::$msg"
        exit "$rc"
    fi

    echo "kani-setup-retry: attempt $n of $attempts failed at the Kani release bundle download; retrying in ${wait}s" >&2
    sleep "$wait"
    wait=$((wait * 3))
    n=$((n + 1))
done
