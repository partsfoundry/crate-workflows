#!/bin/sh
#
# helpers/install_shellcheck.sh DIR: download the pinned ShellCheck release into DIR, verify its
# SHA-256 and unpack the binary there. `--version` prints the pinned version and does nothing else.
#
# This is the one place the ShellCheck pin lives. script/lint reads the version from here and hands
# the binary to actionlint with -shellcheck, and the selftest workflow's lint job installs through
# it. Only linux x86_64 is supported: the checksum below is that archive's. A bump changes VERSION
# and SHA256 together, then re-runs script/lint; the note beside the -ignore patterns in
# helpers/install_actionlint.sh sends the next bump here too.

set -eu

VERSION=0.12.0
SHA256=28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754

if [ "${1:-}" = "--version" ]; then
	echo "$VERSION"
	exit 0
fi
[ $# -eq 1 ] || {
	echo "usage: helpers/install_shellcheck.sh DIR | --version" >&2
	exit 2
}
dir="$1"

archive="shellcheck-v${VERSION}.linux.x86_64.tar.xz"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
curl --fail --silent --show-error --location --retry 3 \
	--output "$tmp/$archive" \
	"https://github.com/koalaman/shellcheck/releases/download/v${VERSION}/${archive}"
echo "${SHA256}  $tmp/$archive" | sha256sum -c - >/dev/null || {
	echo "install_shellcheck: checksum mismatch for $archive" >&2
	exit 1
}
mkdir -p "$dir"
tar -xJf "$tmp/$archive" -C "$dir" --strip-components=1 "shellcheck-v${VERSION}/shellcheck"
echo "installed shellcheck $VERSION into $dir"
