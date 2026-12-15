#!/bin/sh
#
# helpers/requires_linux.sh: refuse a host that is not Linux, and name the container to run instead.
#
#     sh helpers/requires_linux.sh
#
# The tooling expects a Linux host: the helpers read Linux `ps`, Linux signals and GNU patch, and
# every gate was proved there. A non-Linux host runs the same tree in the container that the
# Dockerfile at the repository root builds. Every script/ entry point that runs the helpers calls
# this first. The check is one `uname -s` and a comparison, so a run that passes costs nothing.

set -eu

host="$(uname -s)"
if [ "$host" = Linux ]; then
	exit 0
fi

printf '%s\n' \
	"requires_linux: this tooling expects a Linux host, and this host is $host." \
	"" \
	"The helpers read Linux ps, Linux signals and GNU patch, and every gate was proved there." \
	"Run them in the container the Dockerfile at the repository root builds. From your machine, at" \
	"the repository root:" \
	"" \
	'    docker build -t crate-workflows .' \
	'    docker run --rm -v "$PWD:/work" -w /work crate-workflows' \
	"" \
	"The Dockerfile is not part of the standard, and is maintained only as far as it is used." >&2
exit 1
