"""Managed creation prepares a home; only IPC creation composes the Cell runtime."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from hyprial.daemon.impl.cells.runtime import CACHE_FILENAME
from tests.identity.agents.registry.entity.support import (
    NODE,
    OWNER,
    _close_test_applications as _close_test_applications,
    application,
    enable_routines,
)


@pytest.mark.parametrize("with_routines", [False, True])
def test_agent_create_prepares_home_and_cell_independently_of_routines(
    tmp_path: Path, with_routines: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = application(tmp_path)
    if with_routines:
        enable_routines(app, tmp_path)

    assert getattr(app, "_cell_runtime", None) is None
    routes = Mock()
    with monkeypatch.context() as patch:
        patch.setattr(app, "_routes", routes)
        created = app.handle("agent.create", {"name": "delta"})

    assert created["ok"] and "routineWarning" not in created
    agent = app.agents.require("delta")
    routes.ensure.assert_called_once_with(app._actor_route_spec(agent.uri), owner_lease=f"persona:{agent.uri}")
    assert app._agent_registry.home_receipt("delta").entity_token == agent.entity_token
    runtime = app._cell_runtime
    assert runtime is not None and runtime.identity.writer == f"user:{OWNER}"
    assert runtime.lookup(agent.cell_id) is not None
    if with_routines:
        assert app.handle("routine.list", {"actor": f"user:{OWNER}"})["routines"] == []


def test_create_registers_with_a_running_cell_runtime_before_mutation_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = application(tmp_path)
    assert app.handle("agent.create", {"name": "delta"})["created"]
    runtime = app._cell_runtime
    monkeypatch.setattr(app._agent_session_domains, "_notify_mutation", lambda: None)
    assert app.handle("agent.create", {"name": "echo"})["created"]
    assert runtime.lookup(app.agents.require("echo").cell_id) is not None


def test_composition_failure_does_not_fail_agent_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = application(tmp_path)

    def unavailable() -> None:
        raise RuntimeError("orgfs down")

    monkeypatch.setattr(app, "_require_orgfs_runtime", unavailable)
    created = app.handle("agent.create", {"name": "delta"})

    assert created["ok"] is True and "routineWarning" not in created
    assert getattr(app, "_cell_runtime", None) is None
    assert app._agent_registry.home_receipt("delta").status == "ready"


def test_managed_launch_prepares_home_without_cell_or_routine(tmp_path: Path) -> None:
    app = application(tmp_path)
    enable_routines(app, tmp_path)
    agent = app._ensure_agent(f"agent:{OWNER}:{NODE}:foo", harness="pi", interactive=False)
    assert agent is not None
    receipt = app._agent_registry.home_receipt("foo")
    assert receipt.entity_token == agent.entity_token and receipt.status == "ready"
    assert getattr(app, "_cell_runtime", None) is None
    assert list(tmp_path.rglob(CACHE_FILENAME)) == []
    assert app.handle("routine.list", {"actor": f"user:{OWNER}"})["routines"] == []
