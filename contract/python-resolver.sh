#!/bin/sh
# Shared Python selection for contract shell entry points. This file is sourced.

mobe_python_fail() {
    printf 'contract Python error: %s\n' "$*" >&2
    return 1
}

mobe_resolve_python() {
    mobe_repo_root=$1

    if [ "${MOBE_PYTHON+x}" = x ]; then
        if [ -z "$MOBE_PYTHON" ]; then
            mobe_python_fail 'MOBE_PYTHON is empty; set it to a Python >=3.12 executable'
            return 1
        fi
        mobe_python_candidate=$MOBE_PYTHON
        mobe_python_source=MOBE_PYTHON
    elif [ -e "$mobe_repo_root/.venv/bin/python" ] || [ -L "$mobe_repo_root/.venv/bin/python" ]; then
        mobe_python_candidate=$mobe_repo_root/.venv/bin/python
        mobe_python_source='repository .venv/bin/python'
    elif [ -n "${VIRTUAL_ENV:-}" ]; then
        mobe_python_candidate=$VIRTUAL_ENV/bin/python
        mobe_python_source='asserted VIRTUAL_ENV/bin/python'
    else
        mobe_python_candidate=$(command -v python3 2>/dev/null || true)
        mobe_python_source='python3 on PATH'
        if [ -z "$mobe_python_candidate" ]; then
            mobe_python_fail 'python3 was not found; run uv sync --extra test or set MOBE_PYTHON'
            return 1
        fi
    fi

    case $mobe_python_candidate in
        */*)
            ;;
        *)
            mobe_python_path=$(command -v "$mobe_python_candidate" 2>/dev/null || true)
            if [ -z "$mobe_python_path" ]; then
                mobe_python_fail "$mobe_python_source does not exist on PATH: $mobe_python_candidate"
                return 1
            fi
            mobe_python_candidate=$mobe_python_path
            ;;
    esac
    if [ -L "$mobe_python_candidate" ] && [ ! -e "$mobe_python_candidate" ]; then
        mobe_python_fail "$mobe_python_source does not exist (broken symlink): $mobe_python_candidate"
        return 1
    fi
    if [ ! -e "$mobe_python_candidate" ]; then
        mobe_python_fail "$mobe_python_source does not exist: $mobe_python_candidate"
        return 1
    fi
    if [ ! -f "$mobe_python_candidate" ]; then
        mobe_python_fail "$mobe_python_source is not a file: $mobe_python_candidate"
        return 1
    fi
    if [ ! -x "$mobe_python_candidate" ]; then
        mobe_python_fail "$mobe_python_source is not executable: $mobe_python_candidate"
        return 1
    fi

    mobe_python_identity=$(
        "$mobe_python_candidate" -c \
            'import sys; print("mobe-contract-python-v1", *sys.version_info[:3], sep=":")' \
            2>&1
    ) || {
        mobe_python_fail "$mobe_python_source failed the Python identity probe ($mobe_python_identity): $mobe_python_candidate"
        return 1
    }

    mobe_python_old_ifs=$IFS
    IFS=:
    # The probe must emit exactly four colon-delimited fields on one line.
    # shellcheck disable=SC2086
    set -- $mobe_python_identity
    IFS=$mobe_python_old_ifs
    if [ "$#" -ne 4 ] || [ "$1" != mobe-contract-python-v1 ]; then
        mobe_python_fail "$mobe_python_source did not emit the exact Python identity (got: $mobe_python_identity): $mobe_python_candidate"
        return 1
    fi
    for mobe_python_part in "$2" "$3" "$4"; do
        case $mobe_python_part in
            ''|*[!0-9]*)
                mobe_python_fail "$mobe_python_source did not emit the exact Python identity (got: $mobe_python_identity): $mobe_python_candidate"
                return 1
                ;;
        esac
    done
    if [ "$2" -lt 3 ] || { [ "$2" -eq 3 ] && [ "$3" -lt 12 ]; }; then
        mobe_python_fail "$mobe_python_source requires Python >=3.12 (got Python $2.$3.$4): $mobe_python_candidate"
        return 1
    fi

    MOBE_PYTHON=$mobe_python_candidate
    export MOBE_PYTHON
}

mobe_require_project_dependencies() {
    mobe_repo_root=$1
    mobe_missing_modules=$(
        PYTHONPATH="$mobe_repo_root/src${PYTHONPATH:+:$PYTHONPATH}" \
            "$MOBE_PYTHON" -c '
import importlib.util
modules = ("zenoh", "lark_oapi", "mcp", "typer", "rich")
missing = [name for name in modules if importlib.util.find_spec(name) is None]
print(", ".join(missing))
raise SystemExit(bool(missing))
' 2>/dev/null
    ) || {
        if [ -z "$mobe_missing_modules" ]; then
            mobe_missing_modules='dependency probe failed before it could identify modules'
        fi
        mobe_python_fail "missing required project dependencies for $MOBE_PYTHON: $mobe_missing_modules; run 'uv sync --extra test' in $mobe_repo_root"
        return 1
    }
}
