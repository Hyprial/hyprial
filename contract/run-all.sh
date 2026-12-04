#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)
# Resolved relative to this entry point at runtime.
# shellcheck disable=SC1091
. "$SCRIPT_DIR/python-resolver.sh"
mobe_resolve_python "$REPO_ROOT"
mobe_require_project_dependencies "$REPO_ROOT"

# An explicit --mobe remains argparse's highest-priority selection. Otherwise
# preserve an explicit MOBE_BIN, then prefer the executable built by this
# checkout before allowing the standalone CLI runner to fall back to PATH.
mobe_cli_argument_present=false
for mobe_contract_arg do
    case $mobe_contract_arg in
        --mobe|--mobe=*) mobe_cli_argument_present=true ;;
    esac
done
if [ "$mobe_cli_argument_present" = false ] && [ "${MOBE_BIN+x}" != x ]; then
    mobe_repo_cli=$REPO_ROOT/.venv/bin/mobe
    if [ -e "$mobe_repo_cli" ] || [ -L "$mobe_repo_cli" ]; then
        if [ -L "$mobe_repo_cli" ] && [ ! -e "$mobe_repo_cli" ]; then
            printf 'contract CLI error: repository .venv/bin/mobe does not exist (broken symlink): %s\n' \
                "$mobe_repo_cli" >&2
            exit 1
        fi
        if [ ! -f "$mobe_repo_cli" ]; then
            printf 'contract CLI error: repository .venv/bin/mobe is not a file: %s\n' \
                "$mobe_repo_cli" >&2
            exit 1
        fi
        if [ ! -x "$mobe_repo_cli" ]; then
            printf 'contract CLI error: repository .venv/bin/mobe is not executable: %s\n' \
                "$mobe_repo_cli" >&2
            exit 1
        fi
        MOBE_BIN=$mobe_repo_cli
        export MOBE_BIN
    fi
fi

"$SCRIPT_DIR/cli-blackbox/run.sh" "$@"
"$MOBE_PYTHON" "$SCRIPT_DIR/wire/golden/validate.py"
"$MOBE_PYTHON" "$SCRIPT_DIR/e2e/validate.py"
"$MOBE_PYTHON" "$SCRIPT_DIR/daemon-lifecycle/run.py"
"$MOBE_PYTHON" "$SCRIPT_DIR/http-request/validate.py"
"$MOBE_PYTHON" "$SCRIPT_DIR/mcp-tools/run.py"
"$MOBE_PYTHON" "$SCRIPT_DIR/workers/python-worker/validate.py"
