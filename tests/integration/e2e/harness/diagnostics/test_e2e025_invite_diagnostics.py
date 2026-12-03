"""Exercise E2E-025's subprocess verdicts and public diagnostics."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from hyprial.kernel import RequestPortError, ipc_errors

SCENARIO = Path(__file__).resolve().parents[5] / "contract/e2e/run-tailcat-org-invite-join.py"
SENSITIVE_MARKER = "synthetic-private-diagnostic-marker"


@pytest.fixture(scope="module")
def scenario() -> dict[str, Any]:
    return runpy.run_path(str(SCENARIO))


@pytest.mark.parametrize("action", ["invite", "join"])
@pytest.mark.parametrize("exit_code", [0, 1])
def test_success_requires_both_zero_exit_and_success_payload(
    scenario, monkeypatch, tmp_path, action, exit_code,
) -> None:
    daemon = scenario["IsolatedDaemon"](Path(sys.executable), tmp_path, "test-node")
    payload = {"ok": True}
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess([], exit_code, json.dumps(payload), ""),
    )
    command = scenario["_invite_command"]
    if exit_code == 0:
        assert command(daemon, action) == payload
    else:
        with pytest.raises(AssertionError, match=rf"^org {action}: command exited with status 1$"):
            command(daemon, action)


@pytest.mark.parametrize(
    ("exit_code", "code", "diagnostic"),
    [
        (1, "AUTHORITY_UNREACHABLE", "AUTHORITY_UNREACHABLE"),
        (1, SENSITIVE_MARKER, "unclassified failure"),
        (1, [SENSITIVE_MARKER], "unclassified failure"),
        (2, "IPC_TIMEOUT", "IPC_TIMEOUT"),
    ],
)
def test_command_reports_only_public_codes(
    scenario, monkeypatch, tmp_path, exit_code, code, diagnostic,
) -> None:
    daemon = scenario["IsolatedDaemon"](Path(sys.executable), tmp_path, "test-node")
    payload = {"ok": False, "code": code, "error": SENSITIVE_MARKER, "data": SENSITIVE_MARKER}
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            [], exit_code, json.dumps(payload), SENSITIVE_MARKER,
        ),
    )
    with pytest.raises(AssertionError) as failed:
        scenario["_invite_command"](daemon, "join", "-", link=SENSITIVE_MARKER)
    assert str(failed.value) == f"org join: {diagnostic}"


def test_invite_command_handles_transient_exception(scenario, monkeypatch, tmp_path) -> None:
    daemon = scenario["IsolatedDaemon"](Path(sys.executable), tmp_path, "test-node")

    def fail(*args, **kwargs):
        raise ipc_errors.IpcTimeoutError(SENSITIVE_MARKER)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(AssertionError) as failed:
        scenario["_invite_command"](daemon, "join", "-", link=SENSITIVE_MARKER)
    assert str(failed.value) == "org join: IPC_TIMEOUT"


@pytest.mark.parametrize(
    ("code", "diagnostic"),
    [("ORG_ACTION_NOT_AUTHORIZED", "ORG_ACTION_NOT_AUTHORIZED"),
     (SENSITIVE_MARKER, "unclassified failure")],
)
def test_org_state_read_uses_its_own_error_declarations(
    scenario, monkeypatch, tmp_path, code, diagnostic,
) -> None:
    daemon = scenario["IsolatedDaemon"](Path(sys.executable), tmp_path, "test-node")

    def fail(method, params, *, socket_path, timeout):
        assert method == "org.network"
        assert socket_path == tmp_path / "state/daemon.sock"
        raise RequestPortError(code, SENSITIVE_MARKER, {"message": SENSITIVE_MARKER})

    monkeypatch.setitem(scenario["_org_request"].__globals__, "daemon_request_once", fail)
    with pytest.raises(AssertionError) as failed:
        scenario["_org_request"](daemon, "org.network", {"org": "group-test"})
    assert str(failed.value) == f"org.network: {diagnostic}"


def test_transient_at_entrypoint_emits_single_safe_failure_line(tmp_path: Path) -> None:
    program = """
import runpy
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).parent))
import _daemon_runner


def fail():
    daemon = _daemon_runner.IsolatedDaemon(Path(sys.executable), Path(sys.argv[3]), 'test-node')
    subprocess.run = lambda *args, **kwargs: subprocess.CompletedProcess(
        [], 2, '{"ok":false,"code":"IPC_TIMEOUT"}', sys.argv[2],
    )
    daemon.command('org', 'create', 'group-test', '--json')
    raise AssertionError('transient fixture did not fail')


_daemon_runner.hyprial_executable = fail
signal.SIGALRM = getattr(signal, 'SIGALRM', 0)
signal.signal = lambda *args: None
signal.alarm = lambda *args: None
runpy.run_path(sys.argv[1], run_name='__main__')
"""
    completed = subprocess.run(
        [sys.executable, "-c", program, str(SCENARIO), SENSITIVE_MARKER, str(tmp_path)],
        env={**os.environ, "HYPRIAL_TAILCAT_BINARY": sys.executable,
             "HYPRIAL_TAILCAT_LABRELAY": sys.executable},
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert completed.returncode == 1
    assert completed.stdout.strip() == "RESULT FAIL E2E-025 tailcat-org-invite-join scenario: IPC_TIMEOUT"
    assert completed.stderr == ""
