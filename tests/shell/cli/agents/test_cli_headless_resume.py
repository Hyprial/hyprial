"""The CLI side of headless resume: ``--resume`` becomes ``sessionRef``, nothing else."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from hyprial.kernel import (
    LIFECYCLE_IPC_MARGIN_SECONDS,
    LIFECYCLE_OPERATION_DEADLINE_SECONDS,
    LIFECYCLE_WAIT_MARGIN_SECONDS,
)
from hyprial.shell.impl.cli.commands.common import support as _cli_support
from hyprial.shell.impl.cli.commands.common.root import app as _cli_root_app
from hyprial.shell.impl.cli.commands.common.services import get_services as _cli_get_services
import shutil as _cli_shutil
import hyprial.shell.impl.cli.runtime.entry  # noqa: F401  (installs the explicit CLI composition)

PLAIN_START_WAIT = (
    LIFECYCLE_OPERATION_DEADLINE_SECONDS
    + LIFECYCLE_WAIT_MARGIN_SECONDS
    + LIFECYCLE_IPC_MARGIN_SECONDS
)


@pytest.fixture
def calls(monkeypatch) -> list[tuple[str, dict[str, object], float | None]]:
    seen: list[tuple[str, dict[str, object], float | None]] = []

    def daemon(method: str, params: dict[str, object] | None = None, **kwargs: object) -> dict[str, object]:
        seen.append((method, dict(params or {}), kwargs.get("timeout")))  # type: ignore[arg-type]
        assert method == "agent.start"
        return {"ok": True, "id": "x", "sessionRef": (params or {}).get("sessionRef")}

    monkeypatch.setattr(_cli_support, "_daemon_request", daemon)
    monkeypatch.setattr(_cli_get_services(), "require_initialized_hyprial_home", lambda: None)
    monkeypatch.setattr(_cli_shutil, "which", lambda name: f"/usr/bin/{name}")
    return seen


@pytest.mark.parametrize("harness", ["claude", "pi", "codex"])
def test_headless_resume_sends_the_ref_and_waits_long_enough(calls, harness: str) -> None:
    result = CliRunner().invoke(
        _cli_root_app,
        ["agent", "start", harness, "--name", "wk", "--headless", "--resume", " sess-1 ", "--json"],
    )
    assert result.exit_code == 0, result.output
    method, params, timeout = calls[-1]
    assert [item[0] for item in calls] == ["agent.start"]
    assert params["sessionRef"] == "sess-1"
    # The resume adds a readiness check and a possible undo operation; the IPC
    # wait must outlast both or a correct refusal arrives as IPC_TIMEOUT.
    assert timeout is not None and timeout > PLAIN_START_WAIT


def test_removed_switch_is_refused_even_with_resume(calls) -> None:
    """The obsolete switch cannot pass through as a harness argument."""

    result = CliRunner().invoke(
        _cli_root_app,
        [
            "agent",
            "start",
            "pi",
            "--name",
            "wk",
            "--headless",
            "--resume",
            "sess-switch",
            "--replace-interactive",
            "--json",
        ],
    )
    assert result.exit_code != 0
    assert "--replace-interactive" in result.output
    assert calls == []


@pytest.mark.parametrize("json_output", [True, False])
def test_headless_start_warning_is_in_json_or_stderr(calls, monkeypatch, json_output):
    warning = "Codex skills/list reported loader errors: missing YAML frontmatter delimited by ---"
    original = _cli_support._daemon_request

    def daemon(method, params=None, **kwargs):
        result = original(method, params, **kwargs)
        if method == "agent.start":
            result["warnings"] = [warning]
        return result

    monkeypatch.setattr(_cli_support, "_daemon_request", daemon)
    argv = ["agent", "start", "codex", "--name", "squire", "--headless"]
    result = CliRunner().invoke(_cli_root_app, argv + (["--json"] if json_output else []))
    assert result.exit_code == 0, result.output
    if json_output:
        assert json.loads(result.stdout)["warnings"] == [warning]
    else:
        assert warning in result.stderr


def test_a_plain_headless_start_is_unchanged(calls) -> None:
    result = CliRunner().invoke(_cli_root_app, ["agent", "start", "pi", "--name", "wk", "--headless", "--json"])
    assert result.exit_code == 0, result.output
    method, params, timeout = calls[-1]
    assert "sessionRef" not in params
    assert timeout == PLAIN_START_WAIT + LIFECYCLE_OPERATION_DEADLINE_SECONDS + 2 * LIFECYCLE_WAIT_MARGIN_SECONDS


def test_member_resume_is_a_single_request(calls, tmp_path):
    result = CliRunner().invoke(_cli_root_app, ["agent", "start", "pi", "--headless", "--name", "wk",
        "--member", "editor", "--resume", "sess", "--cwd", str(tmp_path), "--json", "--", "--approve"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    method, params, _ = calls[0]
    assert method == "agent.start"
    assert params == {"name": "wk", "harness": "pi", "mode": "headless", "member": "editor", "sessionRef": "sess",
                      "cwd": str(tmp_path), "args": ["--approve"]}


@pytest.mark.parametrize(
    "argv",
    [
        ["agent", "start", "jev", "--name", "wk", "--headless", "--resume", "s"],
        ["agent", "start", "agy", "--name", "wk", "--headless", "--resume", "s"],
        ["agent", "start", "claude", "--name", "wk", "--headless", "--resume", "  "],
    ],
)
def test_unsupported_resume_is_refused_before_contacting_the_daemon(calls, argv) -> None:
    result = CliRunner().invoke(_cli_root_app, [*argv, "--json"])
    assert result.exit_code != 0
    assert calls == []


def test_agy_headless_start_routes_to_agent_start(calls, monkeypatch) -> None:
    monkeypatch.setattr(_cli_shutil, "which", lambda name: f"/test/bin/{name}")
    result = CliRunner().invoke(
        _cli_root_app,
        ["agent", "start", "agy", "--name", "wk", "--headless", "--json"],
    )
    assert result.exit_code == 0, result.output
    assert calls[0][0] == "agent.start"
    assert calls[0][1] == {"name": "wk", "harness": "agy", "mode": "headless"}
