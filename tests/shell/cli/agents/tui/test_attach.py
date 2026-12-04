"""Exercise the operator command through the installed CLI composition."""

import json
from contextlib import nullcontext

import pytest
from typer.testing import CliRunner

import mobe.cli.runtime.entry  # noqa: F401
from mobe.cli.commands.common import support
from mobe.cli.commands.common.root import app
from mobe.cli.commands.common.services import get_services


@pytest.fixture
def requests(monkeypatch):
    monkeypatch.setattr(get_services(), "require_initialized_mobe_home", lambda: None)
    monkeypatch.setattr(support, "worker_session_binding", lambda: None)
    calls = []

    def bind(replies):
        results = iter(replies)

        def request(method, params, **kwargs):
            calls.append((method, dict(params), kwargs))
            return next(results)

        monkeypatch.setattr(support, "_daemon_request", request)
        return calls

    return bind


def test_interactive_start_without_terminal_returns_reconnect(requests, tmp_path):
    calls = requests([{"ok": True, "launchId": "launch"}])
    result = CliRunner().invoke(
        app,
        [
            "agent",
            "start",
            "claude",
            "--name",
            "worker",
            "--member",
            "reviewer",
            "--cwd",
            str(tmp_path),
            "--resume",
            "session",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert [method for method, _, _ in calls] == ["agent.start"]
    assert calls[0][1] == {
        "name": "worker",
        "member": "reviewer",
        "mode": "interactive",
        "harness": "claude",
        "cwd": str(tmp_path),
        "sessionRef": "session",
    }
    body = json.loads(result.stdout)
    assert (
        body["launchId"] == "launch"
        and body["attachCommand"] == "mobe agent tui attach worker --member reviewer"
    )


def test_explicit_non_tty_reports_query_and_reconnect(requests):
    calls = requests([{"state": "attach", "terminal": "first"}])
    result = CliRunner().invoke(app, ["agent", "tui", "attach", "worker", "--json"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1 and "tty_fd" not in calls[0][2]
    assert json.loads(result.stdout)["attachCommand"] == "mobe agent tui attach worker"


def test_follow_only_new_terminal_after_pending(requests, monkeypatch):
    from mobe.cli.commands.agent import tui

    monkeypatch.setattr(tui, "operator_tty", lambda json_output: nullcontext(42))
    monkeypatch.setattr(tui, "_POLL_INTERVAL", 0)
    calls = requests(
        [
            {"state": "pending"},
            {"state": "attach", "terminal": "first"},
            {"state": "attach", "terminal": "second"},
            {"state": "attach", "terminal": "second"},
        ]
    )
    result = CliRunner().invoke(
        app, ["agent", "tui", "attach", "worker", "--member", "m"]
    )
    assert result.exit_code == 0, result.output
    assert [p.get("previousTerminal") for _, p, _ in calls] == [
        None,
        None,
        "first",
        "second",
    ]
    assert all(p["member"] == "m" and kw["tty_fd"] == 42 for _, p, kw in calls)


def test_interactive_start_enters_attach_and_stops_on_ended(
    requests, tmp_path, monkeypatch
):
    from mobe.cli.commands.agent import tui

    monkeypatch.setattr(tui, "operator_tty", lambda json_output: nullcontext(42))
    calls = requests(
        [
            {"launchId": "x"},
            {"state": "attach", "terminal": "first"},
            {"state": "ended"},
        ]
    )
    result = CliRunner().invoke(
        app, ["agent", "start", "claude", "--name", "worker", "--cwd", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert [m for m, _, _ in calls] == [
        "agent.start",
        "agent.tui.attach",
        "agent.tui.attach",
    ]
    assert (
        calls[-1][1]["previousTerminal"] == "first"
        and "mobe agent start" in result.stdout
    )


def test_worker_binding_refused_before_request(requests, monkeypatch):
    monkeypatch.setattr(support, "worker_session_binding", lambda: ("agent", "session"))
    calls = requests([])
    result = CliRunner().invoke(app, ["agent", "tui", "attach", "worker", "--json"])
    assert (
        result.exit_code == 1
        and json.loads(result.stdout)["code"] == "CALLER_NOT_AUTHORIZED"
    )
    assert not calls


def test_pending_is_bounded(requests, monkeypatch):
    from mobe.cli.commands.agent import tui

    monkeypatch.setattr(tui, "operator_tty", lambda json_output: nullcontext(42))
    monkeypatch.setattr(tui, "_POLL_INTERVAL", 0)
    calls = requests([{"state": "pending"}] * 100)
    result = CliRunner().invoke(app, ["agent", "tui", "attach", "worker"])
    assert result.exit_code == 0, result.output
    assert 1 < len(calls) < 100 and "mobe agent tui attach worker" in result.stdout
