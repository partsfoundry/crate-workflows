# A container for a host that is not Linux.
#
# This file is not part of the standard: the tooling is written for a Linux host, and
# helpers/requires_linux.sh refuses any other. The image exists so such a host runs the same tree
# with the same tools, and it is maintained only as far as it is used. No workflow builds it.
#
#     docker build -t crate-workflows .
#     docker run --rm -v "$PWD:/work" -w /work crate-workflows
#
# It carries the tools the python and shell gates name: python 3.12 with PyYAML at the version in
# helpers/lint-requirements.txt, ShellCheck 0.9.0-1 as Ubuntu 24.04 packages it, actionlint 1.7.12
# through helpers/install_actionlint.sh (which holds that pin and its checksum), git and GNU patch.
# It carries no Rust toolchain and no typos, so `script/lint` runs its shell checks and its python
# selftests down to the first helper that runs `cargo`, and stops there. A run that needs the rest
# of the gate needs those installed beside this image.
#
# helpers/install_shellcheck.sh, which would hold the ShellCheck version and checksum the way its
# actionlint sibling does, is #283's and lands with it; the line below then names that installer
# instead of the archive.

FROM docker.io/library/ubuntu:24.04@sha256:68ee22004a9109b44973313b02ff7b1de250f1de0f5ecb628d73f579aaff33ac

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
	&& apt-get install --yes --no-install-recommends \
		ca-certificates \
		curl \
		git \
		patch \
		python3 \
		python3-pip \
		shellcheck=0.9.0-1 \
	&& rm -rf /var/lib/apt/lists/*

COPY helpers/lint-requirements.txt /tmp/lint-requirements.txt
RUN python3 -m pip install --no-input --no-cache-dir --break-system-packages \
	-r /tmp/lint-requirements.txt

COPY helpers/install_actionlint.sh /tmp/install_actionlint.sh
RUN sh /tmp/install_actionlint.sh /usr/local/bin && rm /tmp/install_actionlint.sh

WORKDIR /work
CMD ["sh", "script/lint"]
