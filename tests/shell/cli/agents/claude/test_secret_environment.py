"""Granted secrets remain confined to one interactive child launch."""

from __future__ import annotations

import os
import shlex
import stat
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from mobe.core.app.application import DaemonApplication
from mobe.core.runtime.harness.model_provider import (
    AgentProviderCredentialMissing,
)
from mobe.identity import AgentSecretStore
from mobe.core.app.daemon_wiring import (
    daemon_dependencies as _deep_module_daemon_dependencies,
)
from tests.support.runtime._owned_applications import (
    owned_applications as owned_applications,
)
from mobe.cli.commands.common import support as _cli_support
from mobe.cli.commands.common.root import app as _cli_root_app
from mobe.cli.commands.common.services import get_services as _cli_get_services
import subprocess as _cli_subprocess
import mobe.cli.runtime.entry  # noqa: F401  (installs the explicit CLI composition)


CANARY = "MOBE-CANARY-c81e32a1-430a-42d4-a097-41b1c4d1a6be"
SESSION = "11111111-2222-3333-4444-555555555555"


class _Harnesses:
    @staticmethod
    def status() -> tuple[object, ...]:
        return ()


class _Presence:
    @staticmethod
    def actor_online(_actor: str) -> bool:
        return False

    @staticmethod
    def online_actors() -> tuple[str, ...]:
        return ()

    @staticmethod
    def online_mailboxes() -> tuple[str, ...]:
        return ()


def _prepare(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    calls: list[str],
    launch_name: str = "worker",
    old_daemon: bool = False,
) -> DaemonApplication:
    home = tmp_path / "home"
    state = tmp_path / "state"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("MOBE_HOME", str(home))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(_cli_get_services(), "uuid4", lambda: uuid.UUID(SESSION))
    monkeypatch.setattr(_cli_get_services(), "_create_agent_for_start", lambda **_kwargs: {})
    monkeypatch.setattr(
        "mobe.core.edge.api.mcp.channel.ownership._read_process_identity",
        lambda _pid: None,
    )
    app = DaemonApplication(
        state_dir=state,
        socket_path=tmp_path / "daemon.sock",
        node_id="node",
        owner="op",
        mobe_home=home,
        **_deep_module_daemon_dependencies(),
    )
    app._inbox = object()  # type: ignore[assignment]
    app._harnesses = _Harnesses()  # type: ignore[assignment]
    app._presence = _Presence()  # type: ignore[assignment]
    personality = tmp_path / "personality"
    (personality / "native" / "claude").mkdir(parents=True)
    for actor_name in ("worker", "empty"):
        actor_cwd = tmp_path / "workspaces" / actor_name
        actor_cwd.mkdir(parents=True, exist_ok=True)
        app.handle(
            "agent.create",
            {
                "name": actor_name,
                "cwd": str(actor_cwd),
                "config": {
                    "sources": [{"path": str(personality), "required": True}],
                    "discovery": "explicit-only",
                },
            },
        )
    app.handle(
        "agent.secret.provider-write",
        {"entryId": "deepseek", "fieldName": "apiKey", "value": CANARY},
    )
    app.handle(
        "agent.secret.grant",
        {
            "actor": "worker",
            "grantId": "deepseek",
            "source": "user-provider",
            "entryId": "deepseek",
            "fieldName": "apiKey",
            "environmentNames": ["DEEPSEEK_API_KEY"],
            "revision": 1,
        },
    )
    AgentSecretStore(Path(app._agent_registry.home_receipt("worker").path)).set(
        service="deepseek",
        field="DEEPSEEK_API_KEY",
        value=CANARY,
        actor="user:op",
        via="cli",
        at_ms=1,
    )
    from mobe.cli.commands.agent.runtime.interactive import _runtime_context_environment
    monkeypatch.setattr(_cli_get_services(), "_runtime_context_environment", _runtime_context_environment)

    def request(
        method: str, params: dict[str, Any] | None = None, **_kwargs: Any
    ) -> dict[str, Any]:
        calls.append(method)
        if method in {"agent.runtime-launch.acquire", "agent.runtime-launch.release"}:
            result = app.handle(method, params or {})
            if "launch" in (params or {}):
                assert CANARY not in repr(result)
                assert "secretEnvironment" not in result
                assert app.handle("agent.runtime-launch.custody", {"operationId": result["operationId"]})["custody"] == [
                    {"actor": app.agents.require(params["launch"]["name"]).uri,
                     "operationId": result["operationId"], "leaseToken": result["leaseToken"]}
                ]
            if method == "agent.runtime-launch.acquire" and old_daemon:
                result.pop("secretEnvironment", None)
                result.pop("secretGrants", None)
            return result
        if method == "ps":
            return {
                "daemon": {"nodeId": "node", "owner": "op"},
                "interactiveSessions": [
                    {
                        "actor": f"agent:op:node:{launch_name}",
                        "sessionRef": SESSION,
                        "channelConfirmed": True,
                    }
                ],
            }
        raise AssertionError(method)

    monkeypatch.setattr(_cli_support, "_daemon_request", request)
    return app


def test_lost_reservation_reply_releases_only_its_own_lease(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from mobe.cli.commands.agent.runtime.interactive import _InteractiveLaunch

    app = _prepare(monkeypatch, tmp_path, calls=[])
    descriptor = {"name": "worker", "harness": "claude", "cwd": str(tmp_path / "workspaces" / "worker")}
    held = app.handle("agent.runtime-launch.acquire", {"operationId": "other", "launch": descriptor})

    def request(method: str, params: dict[str, Any]) -> dict[str, Any]:
        result = app.handle(method, params)
        if method == "agent.runtime-launch.acquire":
            raise ConnectionError("reservation reply interrupted")
        return result

    monkeypatch.setattr(_cli_support, "_daemon_request", request)
    try:
        with pytest.raises(ConnectionError, match="reservation reply interrupted"):
            _InteractiveLaunch().reserve(descriptor)
        custody = app.handle("agent.runtime-launch.custody", {})["custody"]
        assert [(item["operationId"], item["leaseToken"]) for item in custody] == [("other", held["leaseToken"])]
    finally:
        app.handle("agent.runtime-launch.release", {"operationId": "other", "leaseToken": held["leaseToken"]})


@pytest.mark.parametrize(
    "old_daemon", [False, True], ids=["empty-map", "missing-field"]
)
def test_r2_no_grant_refuses_interactive_claude_with_named_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, old_daemon: bool
) -> None:
    calls: list[str] = []
    _prepare(
        monkeypatch,
        tmp_path,
        calls=calls,
        launch_name="empty",
        old_daemon=old_daemon,
    )
    monkeypatch.setattr(
        _cli_subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("credential refusal must precede spawn"),
    )

    with pytest.raises(
        AgentProviderCredentialMissing,
        match="requires an agent-owned DEEPSEEK_API_KEY",
    ):
        _cli_get_services()._start_interactive_claude(
            name="empty",
            nickname=None,
            cwd=tmp_path / "workspaces" / "empty",
            resume=None,
            runtime_args=(),
            model_provider="deepseek",
            model="deepseek-flash",
            json_output=True,
        )

    assert calls.count("agent.runtime-launch.acquire") == 2
    assert calls.count("agent.runtime-launch.release") == 1
    assert CANARY not in os.environ.values()
    source = tmp_path / "home" / "secrets" / "providers" / "deepseek.json"
    sqlite_store = tmp_path / "home" / "agents" / "worker" / "secrets.sqlite"
    contaminated = [
        path
        for path in tmp_path.rglob("*")
        if path.is_file()
        and path not in {source, sqlite_store}
        and CANARY.encode() in path.read_bytes()
    ]
    assert contaminated == []


def test_t5_secret_exists_only_in_spawn_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    _prepare(monkeypatch, tmp_path, calls=calls)
    observed: dict[str, object] = {}
    ambient = dict(os.environ)

    class Process:
        @classmethod
        def __class_getitem__(cls, _item: object) -> type[Process]:
            return cls

        def __init__(self, argv: list[str], **kwargs: object) -> None:
            assert dict(os.environ) == ambient
            observed.update(argv=list(argv), env=dict(kwargs["env"]))  # type: ignore[arg-type]
            self.returncode: int | None = None

        def poll(self) -> int | None:
            return self.returncode

        def wait(self, timeout: float | None = None) -> int:
            assert timeout is None
            self.returncode = 0
            return 0

    monkeypatch.setattr(_cli_subprocess, "Popen", Process)

    result = _cli_get_services()._start_interactive_claude(
        name="worker",
        nickname=None,
        cwd=tmp_path / "workspaces" / "worker",
        resume=None,
        runtime_args=(),
        model_provider="deepseek",
        model="deepseek-flash",
        json_output=True,
    )

    environment = observed["env"]
    assert isinstance(environment, dict)
    assert environment["DEEPSEEK_API_KEY"] == CANARY
    assert environment["ANTHROPIC_AUTH_TOKEN"] == CANARY
    assert all(CANARY not in item for item in observed["argv"])  # type: ignore[union-attr]
    assert dict(os.environ) == ambient
    assert result["ok"] is True
    assert calls.count("agent.runtime-launch.acquire") == 2
    assert calls.count("agent.runtime-launch.release") == 1


def test_t6_real_child_receives_grant_and_provider_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    _prepare(monkeypatch, tmp_path, calls=calls)
    output = tmp_path / "popen.env"
    stub = tmp_path / "claude-stub"
    stub.write_text(
        f"#!/bin/sh\numask 077\nenv > {shlex.quote(str(output))}\nsleep 0.2\n",
        encoding="utf-8",
    )
    stub.chmod(0o700)
    monkeypatch.setenv("HARNESS_CLAUDE_BIN", str(stub))

    _cli_get_services()._start_interactive_claude(
        name="worker",
        nickname=None,
        cwd=tmp_path / "workspaces" / "worker",
        resume=None,
        runtime_args=(),
        model_provider="deepseek",
        model="deepseek-flash",
        json_output=True,
    )

    deadline = time.monotonic() + 3.0
    while not output.exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    child_environment = dict(
        line.split("=", 1)
        for line in output.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    assert child_environment["DEEPSEEK_API_KEY"] == CANARY
    assert child_environment["ANTHROPIC_AUTH_TOKEN"] == CANARY
    assert child_environment["ANTHROPIC_BASE_URL"].endswith("/anthropic")
    assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_t7_spawn_failure_text_json_and_state_do_not_contain_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    _prepare(monkeypatch, tmp_path, calls=calls)
    monkeypatch.setattr(
        _cli_subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("spawn failed")),
    )

    result = CliRunner().invoke(
        _cli_root_app,
        [
            "agent",
            "start",
            "claude",
            "--name",
            "worker",
            "--cwd",
            str(tmp_path / "workspaces" / "worker"),
            "--provider",
            "deepseek",
            "--model",
            "deepseek-flash",
            "--json",
        ],
    )

    assert result.exit_code == 1
    assert "spawn failed" in result.output
    assert CANARY not in result.output
    assert calls.count("agent.runtime-launch.release") == 1
    contaminated = [
        path
        for path in (tmp_path / "state").rglob("*")
        if path.is_file() and CANARY.encode() in path.read_bytes()
    ]
    assert contaminated == []
