# Node 24 uses a newer libc than manylinux2014. npm runs in the official Node
# filesystem. Cargo, Go, CPython and the wheel backend use the manylinux root.
ARG MANYLINUX_IMAGE
FROM node:24-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS node
FROM ${MANYLINUX_IMAGE}
COPY --from=node / /opt/node-root/
RUN printf '%s\n' '#!/bin/sh' 'exec chroot /opt/node-root /usr/bin/env -i -C /work/gui HOME=/root PATH=/usr/local/bin:/usr/bin:/bin CI=true npm "$@"' > /usr/local/bin/npm && chmod 755 /usr/local/bin/npm
ENV PATH="/opt/rust/bin:/opt/go/bin:/opt/python/cp312-cp312/bin:${PATH}" \
    UV_PYTHON="/opt/python/cp312-cp312/bin/python" UV_PYTHON_DOWNLOADS=never \
    CARGO_TARGET_DIR=/tmp/mobe-cargo-target GOTOOLCHAIN=local
WORKDIR /opt/node-root/work
