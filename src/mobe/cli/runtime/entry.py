# Decision record (W1E-2, 2026-11-21):
# - main() applies the private process umask (0o077 on POSIX, no-op on Windows)
#   once at process entry via kernel.apply_private_umask, covering both interactive CLI
#   commands and every real ``mobe daemon run`` child process (detached
#   start, launchd/systemd service, and manual foreground run).
"""Native Shell process entry for mobe.

The entry owns argv, previous-release machine rewrites, the process exit and
the one composition call.  It does not import command families and it does not
re-export their helpers: command families are composed by
:mod:`mobe.cli.runtime.registration`, and tests patch the owning
module or the explicit service instance.

The installed ``mobe.cli`` module delegates only to the public Shell
``main``.  Request/execute stay on :class:`CliRuntime`; ``support`` is the
owner of the real ports, so replacing ``support._daemon_request`` or
``support._execute`` is the supported test/operator seam.
"""

from __future__ import annotations

from collections.abc import Mapping
import os
import sys
from types import MappingProxyType

# Typer's Rich help renderer treats CI as a terminal and its bundled
# ``NO_COLOR`` handling only removes color styles, not all ANSI styling.  Set
# Typer's own escape hatch before importing Typer so help and errors honor the
# standard no-color contract even in CI capture.
if "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
    os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"

import typer

try:  # Typer 0.27+ vendors Click; older Typer exposes the external class.
    from typer._click.exceptions import ClickException as TyperClickException
except ImportError:  # pragma: no cover - compatibility with older Typer
    from click import ClickException as TyperClickException

try:  # Abort moved out of Typer's vendored exceptions in 0.27.2.
    from typer._click.exceptions import Abort as TyperAbort
except ImportError:  # pragma: no cover - compatibility across Typer layouts
    from click import Abort as TyperAbort

from mobe.error import codes
from mobe.kernel import Candidate, RequestPortError, TIERS
from mobe.cli.commands.common import support
from mobe.cli.commands.common.root import app
from mobe.shell import worker_session_binding
from mobe.cli.output import report_error
from mobe.cli.runtime.composition import CliRuntime
from mobe.cli.runtime.machine_argv import (
    resolve_machine_compatibility,
    run_machine_mcp_entry,
)
from mobe.cli.runtime.registration import build_app
from mobe.cli.runtime.services import install_services


def _workflow_tier_launches() -> Mapping[str, Candidate]:
    return MappingProxyType({tier: pool[0] for tier, pool in TIERS.items()})


# The public composition boundary B/C register against.  Providers read the
# owning support module on every call, so replacing support._daemon_request /
# support._execute is honored without an entry-module lookup authority.
runtime = CliRuntime(
    app=app,
    request_resolver=lambda: support._daemon_request,
    execute_resolver=lambda: support._execute,
    worker_session_resolver=lambda: worker_session_binding(),
    workflow_tier_resolver=_workflow_tier_launches,
)

app = build_app(runtime)
install_services(runtime)


def main() -> None:
    """Installed ``mobe`` entry point."""

    from mobe.kernel import apply_private_umask

    apply_private_umask()
    raw_argv = tuple(sys.argv[1:])
    compatibility = resolve_machine_compatibility(raw_argv)
    if compatibility is not None and compatibility.target == "mcp":
        exit_code = run_machine_mcp_entry(compatibility.argv)
        if exit_code != 0:
            raise SystemExit(exit_code)
        return

    effective_argv = compatibility.argv if compatibility is not None else raw_argv
    json_output = "--json" in effective_argv
    try:
        exit_code = app(
            args=list(effective_argv) if compatibility is not None else None,
            standalone_mode=False,
            obj={"interpreterOwned": True},
        )
    except TyperClickException as error:
        report_error(
            RequestPortError(codes.INVALID_ARGUMENT, error.format_message()),
            json_output=json_output,
        )
        raise SystemExit(error.exit_code) from error
    except (TyperAbort, typer.Abort) as error:  # typer.confirm raises typer.Abort
        report_error(RequestPortError("ABORTED", "operation aborted"), json_output=json_output)
        raise SystemExit(1) from error
    if isinstance(exit_code, int) and exit_code != 0:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()


__all__ = ["main"]
