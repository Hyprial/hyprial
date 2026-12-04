#!/usr/bin/env bash
# The hosted runner and the image must agree on the target architecture. Mount
# only the checked-out inputs, the selected toolchains and the wheel output.
set -euo pipefail
image=${1:?manylinux image required}
directory=${2:?wheel output directory required}
test "$(go env GOHOSTARCH)" = "${MOBE_TAILCAT_TARGET#linux/}"
rust_bin=$(rustup which --toolchain "$RUSTUP_TOOLCHAIN" rustc)
mkdir -p "$directory"
docker build --build-arg "MANYLINUX_IMAGE=$image" --tag mobe-manylinux-builder - < scripts/build/wheel-manylinux.Dockerfile
docker run --rm \
  -v "$PWD:/opt/node-root/work" \
  -v "$directory:/out" \
  -v "$(go env GOROOT):/opt/go:ro" \
  -v "$(dirname "$(dirname "$rust_bin")"):/opt/rust:ro" \
  -v "$(realpath "$(command -v uv)"):/usr/local/bin/uv:ro" \
  -v /dev/null:/opt/node-root/dev/null \
  -v /proc:/opt/node-root/proc:ro \
  -e MOBE_TAILCAT_TARGET -e MOBE_RELEASE_TRACK -e MOBE_BUILD_SOURCE_REMOTE \
  -e SOURCE_SHA -e RUSTUP_TOOLCHAIN mobe-manylinux-builder bash -euc '
    cp /etc/resolv.conf /opt/node-root/etc/resolv.conf
    git config --global --add safe.directory /opt/node-root/work
    test "$(git rev-parse HEAD)" = "$SOURCE_SHA"
    test "$(go env GOHOSTOS)/$(go env GOHOSTARCH)" = "$MOBE_TAILCAT_TARGET"
    test "$(getconf GNU_LIBC_VERSION)" = "glibc 2.17"
    chroot /opt/node-root /usr/local/bin/node --version
    go version
    cargo --version
    rustc --version
    uv --version
    bash scripts/build/build-wheel.sh /out
  '
