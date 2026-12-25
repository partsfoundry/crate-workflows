#!/bin/sh
#
# helpers/tests-32-bit.sh MANIFEST_PATH TOOLCHAIN
#
# A crate's tests, doc tests included, built for and run on a 32-bit target, where `usize` holds 32
# bits. A sum that wraps, or a cast that cuts a value short, only there passes every 64-bit run.
#
# The target is i686-unknown-linux-musl. An x86-64 Linux host runs its programs directly, and
# rustup's copy of the target holds the C library, so with the linker that the toolchain carries
# (rust-lld) nothing is installed from the system's packages.
#
# Exit codes: cargo's own, or 2 for a mistake in the arguments.
#
# Limits. The target is little-endian and aligns `u64` to 4 bytes, so a defect that needs another
# byte order or alignment is not found. A dependency that compiles C code needs a 32-bit C compiler,
# which the script does not install.
#
# Name: provisional, for partsfoundry/crate-workflows#488.

set -eu

if [ "$#" -ne 2 ] || [ -z "$2" ]; then
	echo "usage: tests-32-bit.sh MANIFEST_PATH TOOLCHAIN" >&2
	exit 2
fi
if [ ! -f "$1" ]; then
	echo "tests-32-bit: no manifest at $1" >&2
	exit 2
fi

target=i686-unknown-linux-musl
rustup target add --toolchain "$2" "$target"
export CARGO_TARGET_I686_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
exec cargo +"$2" test --manifest-path "$1" --target "$target"
