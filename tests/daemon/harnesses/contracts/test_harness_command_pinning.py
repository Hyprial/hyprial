"""Registration-time absolute command pinning (task D) + service PATH (E).

Postmortem 2026-08-23: the launchd-spawned daemon had a PATH without
~/.local/bin, so the bare command name ``codex`` was unresolvable exactly at
autoupdate-restart time.  Task D pins the absolute binary path into desired
state at registration; task E adds ~/.local/bin to the rendered unit PATH as
the band-aid layer (legacy entries registered before D exist).
"""

from __future__ import annotations

import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hyprial.kernel.impl.contracts.daemon.lifecycle_budgets import (
    LIFECYCLE_IPC_MARGIN_SECONDS,
    LIFECYCLE_OPERATION_DEADLINE_SECONDS,
    LIFECYCLE_WAIT_MARGIN_SECONDS,
)
from hyprial.kernel import DesiredStateError
from hyprial.kernel import HarnessLaunchSpec
from hyprial.shell.impl.cli.commands.common import support as _cli_support
from hyprial.shell.impl.cli.commands.common.root import app as _cli_root_app
import hyprial.shell.impl.cli.runtime.entry  # noqa: F401  (installs the explicit CLI composition)


def _spec_json(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "provider": "codex",
        "name": "worker",
        "headless": True,
    }
    record.update(overrides)
    return record


def test_command_round_trips_through_desired_state_json() -> None:
    spec = HarnessLaunchSpec.from_json(
        _spec_json(command=["/Users/x/.local/bin/codex"]), "providers[0]"
    )
    assert spec.command == ("/Users/x/.local/bin/codex",)
    encoded = spec.to_json()
    assert encoded["command"] == ["/Users/x/.local/bin/codex"]
    reread = HarnessLaunchSpec.from_json(encoded, "providers[0]")
    assert reread.command == spec.command


def test_command_is_omitted_when_absent_and_unknown_keys_are_tolerated() -> None:
    # Skew contract: a file written by a newer build must still load on an
    # older one (tolerant reader), and an old file has no command key.
    spec = HarnessLaunchSpec.from_json(
        _spec_json(command=["/abs/codex"], futureField={"anything": 1}),
        "providers[0]",
    )
    assert "futureField" not in spec.to_json()
    legacy = HarnessLaunchSpec.from_json(_spec_json(), "providers[0]")
    assert legacy.command == ()
    assert "command" not in legacy.to_json()


def test_relative_command_is_rejected() -> None:
    with pytest.raises(DesiredStateError, match="absolute"):
        HarnessLaunchSpec.from_json(_spec_json(command=["codex"]), "providers[0]")


def test_non_string_command_entries_are_rejected() -> None:
    with pytest.raises(DesiredStateError, match="command"):
        HarnessLaunchSpec.from_json(
            _spec_json(command=["/abs/codex", 3]), "providers[0]"
        )


def test_resolved_command_prefers_the_pinned_absolute_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = HarnessLaunchSpec("codex", "w", True, command=("/pinned/codex",))
    monkeypatch.setattr(shutil, "which", lambda name: "/other/codex")
    assert spec.resolved_command(("codex",)) == ("/pinned/codex",)


def test_resolved_command_legacy_entry_uses_live_path_then_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = HarnessLaunchSpec("codex", "w", True)
    monkeypatch.setattr(
        shutil, "which", lambda name: "/live/path/codex" if name == "codex" else None
    )
    assert legacy.resolved_command(("codex",)) == ("/live/path/codex",)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert legacy.resolved_command(("codex",)) == ("codex",)


def test_resolved_command_preserves_default_tail_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = HarnessLaunchSpec("pi", "w", True)
    monkeypatch.setattr(shutil, "which", lambda name: "/opt/homebrew/bin/pi")
    assert legacy.resolved_command(("pi", "--rpc")) == (
        "/opt/homebrew/bin/pi",
        "--rpc",
    )


def test_launcher_default_factory_resolves_the_pinned_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default codex app-server factory must hand the pinned absolute
    command to the process constructor.  Injecting a fake factory would
    bypass the very wiring under test, so the fake sits at the
    CodexAppServerProcess symbol the default lambda constructs."""

    import hyprial.daemon.impl.harnesses.runtime.launcher as launcher_mod

    seen: list[object] = []

    class _CapturingProcess:
        running = True
        pid = None
        last_error = None

        def __init__(self, spec: HarnessLaunchSpec, **kwargs: object) -> None:
            seen.append(kwargs.get("command"))

        def wait_ready(self, *, timeout: float | None = None) -> bool:
            return True

        def stop(self) -> None:
            pass

    monkeypatch.setattr(launcher_mod, "CodexAppServerProcess", _CapturingProcess)
    launcher = launcher_mod.HarnessLauncher()
    pinned = HarnessLaunchSpec(
        "codex", "w", True, command=("/Users/x/.local/bin/codex",)
    )
    launcher.start(pinned)
    assert seen == [("/Users/x/.local/bin/codex",)]


@pytest.mark.parametrize("available", [False, True], ids=["missing", "resolved"])
def test_cli_start_resolves_binary_through_daemon(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, available: bool
) -> None:
    from tests.daemon.ipc.contracts.agent.inventory.enumeration import _application, _wire_af_unix

    daemon_app = _application(tmp_path)
    calls = []
    launches = []

    def request(method, params, **kwargs):
        calls.append((method, params, kwargs))
        response = _wire_af_unix(daemon_app, method, params)
        if "error" in response:
            error = response["error"]
            raise _cli_support.CliError(error["code"], error["message"], error.get("data"))
        return response["result"]

    binary = str(tmp_path / "codex") if available else None
    monkeypatch.setattr(shutil, "which", lambda name: binary)
    monkeypatch.setattr(_cli_support, "_daemon_request", request)
    monkeypatch.setattr(
        daemon_app, "_ipc_lifecycle_start",
        lambda method, params: launches.append(params) or {},
    )
    try:
        result = CliRunner().invoke(
            _cli_root_app, ["agent", "start", "codex", "--name", "w", "--headless", "--json"]
        )
        assert calls == [(
            "agent.start", {"name": "w", "harness": "codex", "mode": "headless"},
            {"timeout": (
                2 * LIFECYCLE_OPERATION_DEADLINE_SECONDS
                + 3 * LIFECYCLE_WAIT_MARGIN_SECONDS
                + LIFECYCLE_IPC_MARGIN_SECONDS
            )},
        )]
        if binary is None:
            assert result.exit_code == 1, result.output
            assert "HARNESS_BINARY_MISSING" in result.output
            assert "not found on PATH" in result.output
            assert daemon_app.agents.get("w") is None
            assert daemon_app.desired_state.load().harnesses == ()
            assert launches == []
        else:
            assert result.exit_code == 0, result.output
            assert len(launches) == 1
            assert launches[0]["command"] == [binary]
    finally:
        daemon_app._close()
        daemon_app._close_home_lease()


def test_service_config_default_path_env_includes_user_local_bin() -> None:
    from hyprial.daemon.impl.operations.service import ServiceConfig

    config = ServiceConfig(
        executable=Path("/x/hyprial"),
        home=Path("/x"),
        hyprial_home=Path("/x/.hyprial"),
        state_dir=Path("/x/.hyprial/state"),
    )
    assert str(Path.home() / ".local" / "bin") in config.path_env.split(":")


def test_pinned_absolute_binary_spawns_without_path(tmp_path: Path) -> None:
    """End of the D chain: an executable pinned by absolute path runs even
    with an empty PATH (the launchd condition)."""

    binary = tmp_path / "fake-codex"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)

    result = subprocess.run(
        [str(binary)], env={"PATH": "/nonexistent"}, capture_output=True
    )
    assert result.returncode == 0


def test_bare_binary_does_not_spawn_without_path() -> None:
    """The control for the test above: the bare name really is unresolvable
    under the launchd PATH condition (keeps the positive test honest)."""

    with pytest.raises(FileNotFoundError):
        subprocess.run(
            ["definitely-not-a-real-binary-hyprial"],
            env={"PATH": "/nonexistent"},
            capture_output=True,
        )
