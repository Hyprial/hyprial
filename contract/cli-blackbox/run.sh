#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/../.." && pwd)
RESOLVER=$SCRIPT_DIR/../python-resolver.sh
if [ -f "$RESOLVER" ]; then
    # Resolved relative to this entry point at runtime.
    # shellcheck disable=SC1090
    . "$RESOLVER"
    mobe_resolve_python "$REPO_ROOT"
else
    # Keep the language-neutral black-box directory independently copyable.
    if [ "${MOBE_PYTHON+x}" = x ]; then
        if [ -z "$MOBE_PYTHON" ]; then
            printf '%s\n' 'contract Python error: MOBE_PYTHON is empty' >&2
            exit 1
        fi
    else
        MOBE_PYTHON=$(command -v python3 2>/dev/null || true)
        if [ -z "$MOBE_PYTHON" ]; then
            printf '%s\n' 'contract Python error: python3 was not found on PATH' >&2
            exit 1
        fi
    fi
    case $MOBE_PYTHON in
        */*) ;;
        *)
            mobe_standalone_python=$(command -v "$MOBE_PYTHON" 2>/dev/null || true)
            if [ -z "$mobe_standalone_python" ]; then
                printf 'contract Python error: MOBE_PYTHON does not exist on PATH: %s\n' \
                    "$MOBE_PYTHON" >&2
                exit 1
            fi
            MOBE_PYTHON=$mobe_standalone_python
            ;;
    esac
    if [ -L "$MOBE_PYTHON" ] && [ ! -e "$MOBE_PYTHON" ]; then
        printf 'contract Python error: selected interpreter does not exist (broken symlink): %s\n' \
            "$MOBE_PYTHON" >&2
        exit 1
    fi
    if [ ! -e "$MOBE_PYTHON" ]; then
        printf 'contract Python error: selected interpreter does not exist: %s\n' \
            "$MOBE_PYTHON" >&2
        exit 1
    fi
    if [ ! -f "$MOBE_PYTHON" ]; then
        printf 'contract Python error: selected interpreter is not a file: %s\n' \
            "$MOBE_PYTHON" >&2
        exit 1
    fi
    if [ ! -x "$MOBE_PYTHON" ]; then
        printf 'contract Python error: selected interpreter is not executable: %s\n' \
            "$MOBE_PYTHON" >&2
        exit 1
    fi
    mobe_standalone_identity=$(
        "$MOBE_PYTHON" -c \
            'import sys; print("mobe-contract-python-v1", *sys.version_info[:3], sep=":")' \
            2>&1
    ) || {
        printf 'contract Python error: selected interpreter failed the Python identity probe (%s): %s\n' \
            "$mobe_standalone_identity" "$MOBE_PYTHON" >&2
        exit 1
    }
    mobe_standalone_old_ifs=$IFS
    IFS=:
    # shellcheck disable=SC2086
    set -- $mobe_standalone_identity
    IFS=$mobe_standalone_old_ifs
    if [ "$#" -ne 4 ] || [ "$1" != mobe-contract-python-v1 ]; then
        printf 'contract Python error: selected interpreter did not emit the exact Python identity (got: %s): %s\n' \
            "$mobe_standalone_identity" "$MOBE_PYTHON" >&2
        exit 1
    fi
    for mobe_standalone_part in "$2" "$3" "$4"; do
        case $mobe_standalone_part in
            ''|*[!0-9]*)
                printf 'contract Python error: selected interpreter did not emit the exact Python identity (got: %s): %s\n' \
                    "$mobe_standalone_identity" "$MOBE_PYTHON" >&2
                exit 1
                ;;
        esac
    done
    if [ "$2" -lt 3 ] || { [ "$2" -eq 3 ] && [ "$3" -lt 12 ]; }; then
        printf 'contract Python error: selected interpreter requires Python >=3.12 (got Python %s.%s.%s): %s\n' \
            "$2" "$3" "$4" "$MOBE_PYTHON" >&2
        exit 1
    fi
    export MOBE_PYTHON
fi
exec "$MOBE_PYTHON" "$SCRIPT_DIR/run.py" "$@"
