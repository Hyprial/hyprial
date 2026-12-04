"""Local operator presentation for daemon-owned member terminals."""

from contextlib import contextmanager
import os
import shlex
import sys
import time

import typer

from mobe.cli.commands.common.groups import group
from mobe.cli.commands.common.services import get_services
from mobe.error import codes


tui_app = group(help="Access a member terminal on this machine.", no_args_is_help=True)
_POLL_INTERVAL = 0.25
_MAX_PENDING = 20


@contextmanager
def operator_tty(json_output):
    fd = None
    if not json_output and sys.stdin.isatty() and sys.stdout.isatty():
        stdin = sys.stdin.fileno()
        if hasattr(os, "ttyname"):
            if os.fstat(stdin).st_rdev == os.fstat(sys.stdout.fileno()).st_rdev:
                fd = os.open(os.ttyname(stdin), os.O_RDWR | getattr(os, "O_NOCTTY", 0))
                if not os.isatty(fd) or os.fstat(fd).st_rdev != os.fstat(stdin).st_rdev:
                    os.close(fd)
                    raise get_services().CliError(
                        codes.INVALID_ARGUMENT, "The local terminal changed."
                    )
        else:
            fd = os.dup(stdin)
    try:
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def member_terminal(name, member, *, json_output, started=None):
    services = get_services()
    params = {"name": name}
    argv = ["mobe", "agent", "tui", "attach", name]
    if member is not None:
        params["member"] = member
        argv.extend(["--member", member])
    receipt = {**(started or {}), "attachCommand": shlex.join(argv)}
    with operator_tty(json_output) as fd:
        if fd is None and started is not None:
            return receipt
        if services.runtime.worker_session_binding() is not None:
            raise services.CliError(
                codes.CALLER_NOT_AUTHORIZED,
                "Terminal attach requires a local operator.",
            )
        pending = 0
        while True:
            result = services.runtime.request(
                "agent.tui.attach", params, restore_wait=0, tty_fd=fd
            )
            state = result.get("state") if isinstance(result, dict) else None
            ref = result.get("terminal") if state == "attach" else None
            if state not in ("attach", "pending", "ended") or (
                state == "attach" and not (isinstance(ref, str) and ref)
            ):
                raise services.CliError(
                    codes.INVALID_RESPONSE, "Invalid member terminal response."
                )
            if state == "ended":
                return {
                    **receipt,
                    "terminalState": state,
                    "nextSteps": ["Use mobe agent start to restart this member."],
                }
            if fd is None or (
                state == "attach" and ref == params.get("previousTerminal")
            ):
                return {**receipt, "terminalState": state}
            if state == "attach":
                params = {**params, "previousTerminal": ref}
                pending = 0
            else:
                pending += 1
                if pending >= _MAX_PENDING:
                    return {**receipt, "terminalState": "pending"}
                time.sleep(_POLL_INTERVAL)


@tui_app.command("attach")
def attach(
    name: str = typer.Argument(..., help="Agent name or URI."),
    member: str | None = typer.Option(
        None, "--member", help="Select the harness member."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Report terminal state without opening a viewer."
    ),
):
    """Attach to a running member terminal on this machine."""
    get_services().runtime.execute(
        lambda: member_terminal(name, member, json_output=json_output),
        json_output=json_output,
        ensure_daemon=False,
    )
