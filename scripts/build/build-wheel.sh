#!/usr/bin/env bash
# D1: stable uses the committed VERSION. Local, nightly and internal builds
# stamp the first seven hex characters of HEAD and restore VERSION on exit.
# Usage: MOBE_RELEASE_TRACK=stable scripts/build/build-wheel.sh [outdir]

set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
OUTDIR="${1:-dist}"
cd "${ROOT}"
BASE_VERSION="$(git show HEAD:VERSION)"
if ! [[ "${BASE_VERSION}" =~ ^[0-9]+(\.[0-9]+)+$ ]]; then
    echo "expected a numeric release number in VERSION" >&2
    exit 1
fi

case "${MOBE_RELEASE_TRACK:-internal}" in
    stable)
        if [ -n "$(git status --porcelain --untracked-files=normal)" ]; then
            echo "stable wheels require a clean source tree" >&2
            exit 1
        fi
        version="${BASE_VERSION}"
        ;;
    internal|nightly)
        if [ -n "$(git status --porcelain -- VERSION pyproject.toml uv.lock)" ]; then
            echo "VERSION/pyproject.toml/uv.lock have uncommitted changes; refusing to stamp" >&2
            exit 1
        fi
        if [ -n "$(git status --porcelain)" ]; then
            echo "warning: wheel source tree has uncommitted changes" >&2
        fi
        sha="$(git rev-parse HEAD)"
        version="${BASE_VERSION}+g${sha:0:7}"
        trap 'git restore --worktree -- VERSION' EXIT
        printf '%s\n' "${version}" > VERSION
        ;;
    *)
        echo "MOBE_RELEASE_TRACK must be stable, nightly or internal" >&2
        exit 1
        ;;
esac
uv build --wheel --out-dir "${OUTDIR}"
echo "built ${version} -> ${OUTDIR}/"
