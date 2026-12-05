"""Daemon composition starts the teleport target: purge, register, close.

The lightest fixture that holds the production registry, home and identity is
a constructed (not started) ``DaemonApplication`` with explicit temp
directories and a loopback-only listen endpoint, as in
``tests/daemon/application/composition/composition``.  Booting the full
startup graph needs a live transport and harness actors, so the startup call
site is pinned by reading the startup wiring source instead.

Contract pinned here:

- ``DaemonApplication._start_teleport_target(transport)`` builds the real
  ``RegistryTargetHost`` from the application (``node_id``, ``owner``, its
  agent registry, ``mobe_home``, and ``runtime_available(h) =
  shutil.which(h) is not None``), calls ``start_teleport_target(transport,
  host=..., mobe_home=app.mobe_home)`` and keeps the result as
  ``app._teleport_target``.
- ``DaemonApplication._start_runtime`` passes the runtime graph to
  ``_startup_finalize_runtime``, which starts the teleport target with
  ``graph.transport``.
- ``DaemonApplication._close()`` closes the teleport registration.
"""

from __future__ import annotations

import ast
import inspect
import os
import socket
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent

import pytest

from mobe.core.app.application import DaemonApplication
from mobe.core.engine.transfer.archive.envelope import (
    ensure_recipient_key,
    recipient_key_path,
)
from mobe.core.edge.adapters.storage.bundle_stream.interface import unpack_stream
from mobe.core.edge.adapters.transport.transport import KeySpace
from mobe.core.app.daemon_wiring import daemon_dependencies

from ..support import teleport
from ..target.support import RecordingSession, key, prepare_request, protocol

NODE = "node-teleport"
OWNER = "owner"


def _application(tmp_path: Path) -> DaemonApplication:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        endpoint = f"tcp/127.0.0.1:{probe.getsockname()[1]}"
    app = DaemonApplication(
        state_dir=tmp_path / "state",
        socket_path=tmp_path / "daemon.sock",
        node_id=NODE,
        owner=OWNER,
        mobe_home=tmp_path / "home",
        zenoh_listen=(endpoint,),
        zenoh_connect=(),
        **daemon_dependencies(),
    )
    app.network_isolated = True
    return app


@pytest.fixture
def app(tmp_path: Path, request) -> DaemonApplication:
    application = _application(tmp_path)

    def close() -> None:
        application._close()
        application._close_home_lease()

    request.addfinalizer(close)
    return application


def _prepare(session: RecordingSession, operation_id: str, **overrides) -> dict:
    k = key("prepare", operation_id, node=NODE)
    request = prepare_request(operation_id, **{"target_node": NODE, "owner": OWNER, **overrides})
    replies = session.handler()(k, protocol().encode_prepare_request(request))
    assert len(replies) == 1
    assert replies[0][0] == k
    return teleport().decode_reply(replies[0][1]).header


def test_start_purges_staging_and_registers_the_handler(app: DaemonApplication) -> None:
    root = teleport().staging_root(app.mobe_home, app.state_dir)
    (root / "op-stale").mkdir(parents=True)
    (root / "op-stale" / "stream").write_bytes(b"left by a previous daemon")
    session = RecordingSession()
    app._start_teleport_target(session)
    assert list(root.iterdir()) == []
    assert [declared for declared, _handler in session.declared] == [
        KeySpace().agent_teleport_all(NODE)
    ]
    assert app._teleport_target.registration is session.registrations[0]
    assert app._teleport_target.service._unpack_stream is unpack_stream


def test_registered_service_speaks_for_this_daemon(
    app: DaemonApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "claude"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}{os.environ.get('PATH', '')}")
    app.agents.create("taken")
    session = RecordingSession()
    app._start_teleport_target(session)

    wrong_owner = _prepare(session, "op-owner", owner="owner-other", dry_run=True)
    assert wrong_owner["error"]["code"] == "TELEPORT_OWNER_MISMATCH"

    exists = _prepare(session, "op-exists", agent="taken", dry_run=True)
    assert exists["error"]["code"] == "TELEPORT_AGENT_EXISTS"

    ok = _prepare(session, "op-ok", agent="fresh", dry_run=True)
    assert ok["ok"] is True
    reply = protocol().decode_prepare_reply(teleport().encode_frame(ok))
    assert reply.target_node == NODE
    assert reply.recipient_public_key == ensure_recipient_key(
        recipient_key_path(app.mobe_home)
    )[1]
    assert list(teleport().staging_root(app.mobe_home, app.state_dir).iterdir()) == []


def test_close_closes_the_teleport_registration(app: DaemonApplication) -> None:
    session = RecordingSession()
    app._start_teleport_target(session)
    app._close()
    assert session.registrations[0].closed is True


def _direct_calls(method: Callable[..., None]) -> set[str]:
    (definition,) = ast.parse(dedent(inspect.getsource(method))).body
    assert isinstance(definition, ast.FunctionDef)
    return {
        ast.unparse(statement.value)
        for statement in definition.body
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
    }


def test_startup_wiring_calls_the_teleport_target_start() -> None:
    assert "self._startup_finalize_runtime(graph)" in _direct_calls(
        DaemonApplication._start_runtime
    )
    assert "self._start_teleport_target(graph.transport)" in _direct_calls(
        DaemonApplication._startup_finalize_runtime
    )
