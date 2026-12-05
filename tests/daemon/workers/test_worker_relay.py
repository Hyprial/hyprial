# Decision (2026-12-03): CI run 47033657438 exposed the functional relay
# fixture's 0.5 s deadline during daemon dispatch. Give functional requests 5 s
# and keep the client waiting long enough to report the complete relay frame.
# Half-frame and admission tests retain independent short deadlines.
"""Real Unix clients, daemon dispatch and SQLite inbox behind a scoped relay.

Supervisor projection and mesh transport are synthetic; no worker/model runs.

Decision (2026-12-01): wait for ``relay._threads`` to drain after reading the
error response in ``test_busy_relay_bounds_admission_and_recovers`` because
``BoundWorkerRelay._serve`` writes the reply before releasing ``_slots`` in its
``finally`` block, which can race the recovery request under single-core load.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import socketserver
import stat
import subprocess
import tempfile
import threading
import time
import types
from dataclasses import replace
from pathlib import Path

import anyio
import pytest
from mcp.client._memory import InMemoryTransport
from mcp.client.session import ClientSession

from mobe.kernel import WorkerBinding
from mobe.core.app.application import DaemonApplication
from mobe.kernel import HarnessLaunchSpec
from mobe.kernel.impl.manysys.ipc import local_ipc_backend
from mobe.core.runtime.harness.worker_relay import BoundWorkerRelay
from mobe.core.domain.messaging.inbox.contracts.api import DeliveryLifecycle, InboxMessage
from mobe.core.domain.messaging.inbox.memory import MemoryDeliveryTransport
from mobe.core.domain.messaging.inbox.service import InboxService
from mobe.core.edge.api.mcp import create_mcp_server
from tests.kernel.ipc.local_ipc.recording_backend import RecordingBackend
from mobe.core.edge.api.mcp.proxy import StatelessDaemonProxy
from mobe.core.edge.api.mcp.unix import UnixDaemonConnectionFactory
from mobe.core.app.daemon_wiring import daemon_dependencies as _deep_module_daemon_dependencies
from mobe.cli.commands.common.services import get_services as _cli_get_services
import mobe.cli.runtime.entry  # noqa: F401  (installs the explicit CLI composition)

ACTOR = "agent:test:isolated:alice"
OTHER = "agent:test:isolated:bob"


class SupervisorProjection:
    def __init__(self):
        self.refs = {
            ("codex", "alice"): "alice-session",
            ("codex", "bob"): "bob-session",
        }

    def projected_worker_session_refs(self):
        return self.refs.copy()

    def status(self):
        return ()


class Presence:
    def list(self):
        return ()

    def actor_online(self, actor):
        return False


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    root = Path(
        tempfile.mkdtemp(
            prefix="wrelay-",
            dir="/private/tmp" if os.uname().sysname == "Darwin" else "/tmp",
        )
    ).resolve()
    user_home = root / "user-home"
    user_home.mkdir()
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("MOBE_HOME", str(root / "home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(root / "harness-state"))
    monkeypatch.setenv("HARNESS_SOCKET_PATH", str(root / "isolated.sock"))
    monkeypatch.setenv("MOBE_NETWORK_ISOLATED", "1")
    app = DaemonApplication(
        state_dir=root / "state",
        mobe_home=root / "home",
        socket_path=root / "daemon.sock",
        node_id="isolated",
        owner="test",
    **_deep_module_daemon_dependencies())
    # The batch read runs link admission (design §3.3); this fixture's sender
    # and recipient are both canonical agent URIs, so bind the permissive gate
    # the durable batch fixtures use instead of the fail-closed default.
    app._inbox = InboxService(
        root / "inbox.sqlite",
        MemoryDeliveryTransport(),
    )
    app._harnesses = SupervisorProjection()
    app._presence = Presence()
    for name in ("alice", "bob"):
        app.agents.create(name)
        app.desired_state.upsert_harness(
            HarnessLaunchSpec(
                harness="codex",
                name=name,
                headless=True,
                session_ref=name + "-session",
            )
        )

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            app._serve_connection(self.request)

    server = socketserver.ThreadingUnixStreamServer(str(app.socket_path), Handler)
    server.daemon_threads = True
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}
    )
    thread.start()
    binding = WorkerBinding(app.agents.get("alice").uri, "alice-session", app.epoch)
    try:
        with BoundWorkerRelay(
            directory=root / "relay",
            daemon_socket=app.socket_path,
            binding=binding,
            timeout=getattr(request, "param", 5.0),
        ) as relay:
            yield root, app, relay, binding
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
        app._inbox.close()
        app._agent_session_domains.close()
        app.agents.close()
        shutil.rmtree(root)


def frame(method="identity.whoami", params=None, request_id="test-id"):
    return {"version": 1, "id": request_id, "method": method, "params": params or {}}


def request(path, document):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(6)
        client.connect(str(path))
        client.sendall(json.dumps(document).encode() + b"\n")
        with client.makefile("rb") as stream:
            return json.loads(stream.readline())


def _result_payload(reply):
    assert "result" in reply, f"expected result frame, got {reply!r}"
    return reply["result"]


def test_result_frame_diagnostic_includes_complete_error_frame() -> None:
    reply = {
        "version": 1,
        "id": "test-id",
        "error": {"code": "DAEMON_UNAVAILABLE", "message": "busy"},
    }

    with pytest.raises(AssertionError) as error:
        _result_payload(reply)

    assert repr(reply) in str(error.value)


def _bob(app):
    """Bob's official address: the URI his agent record stores."""

    return app.agents.get("bob").uri


def message(recipient, message_id):
    return InboxMessage(
        message_id=message_id,
        conversation_id="fixture",
        sender=OTHER,
        recipient=recipient,
        payload=b'{"message":"private"}',
        intent="request",
        lifecycle=DeliveryLifecycle.DURABLE_SERVICE,
        created_at_ms=int(time.time() * 1000),
    )


def test_identity_and_inbox_remain_bound(isolated):
    _, app, relay, binding = isolated
    app._inbox.receive(message(binding.actor, "a"))
    app._inbox.receive(message(_bob(app), "b"))
    identity = _result_payload(request(relay.socket_path, frame()))
    assert identity["actor"] == binding.actor
    assert identity["sessionRegistered"] is True
    reply = request(
        relay.socket_path, frame("message.pending.list", {"fetched": True})
    )
    assert [m["messageId"] for m in _result_payload(reply)["messages"]] == ["a"]
    assert app._inbox.consumption_state("b").value == "pending"


@pytest.mark.parametrize(
    "method,params,code",
    [
        ("identity.whoami", {"actor": OTHER}, "CALLER_NOT_AUTHORIZED"),
        ("identity.whoami", {"sessionRef": "bob-session"}, "CALLER_NOT_AUTHORIZED"),
        ("message.pending.list", {"recipient": OTHER}, "INVALID_ARGUMENT"),
        (
            "message.send",
            {"to": [OTHER], "message": "x", "from": OTHER},
            "INVALID_ARGUMENT",
        ),
        (
            "message.send",
            {"to": [OTHER], "message": "x", "providerMetadata": {"senderId": "fake"}},
            "INVALID_ARGUMENT",
        ),
        (
            "message.send",
            {"to": [OTHER], "message": "x", "resourcePaths": ["/host/secret"]},
            "INVALID_ARGUMENT",
        ),
        (
            "message.send",
            {"to": [OTHER], "message": "x", "idempotencyKey": "forged"},
            "INVALID_ARGUMENT",
        ),
        ("orgfs.read", {"node": "/host/secret"}, "METHOD_NOT_FOUND"),
        ("secrets.list", {}, "METHOD_NOT_FOUND"),
        ("session.register", {}, "METHOD_NOT_FOUND"),
        ("agent.member.carrier.hello", {}, "METHOD_NOT_FOUND"),
        ("agent.member.turn.started", {}, "METHOD_NOT_FOUND"),
        ("agent.member.turn.ended", {}, "METHOD_NOT_FOUND"),
        ("agent.member.turn.refresh", {}, "METHOD_NOT_FOUND"),
        ("agent.tui.attach", {}, "METHOD_NOT_FOUND"),
        ("lifecycle.start", {}, "METHOD_NOT_FOUND"),
        ("message.delegate", {}, "METHOD_NOT_FOUND"),
        ("worker.channel.request", {}, "METHOD_NOT_FOUND"),
    ],
)
def test_rejects_before_business_operation(isolated, method, params, code):
    _, app, relay, binding = isolated
    before = app._inbox.outbox_count()
    result = request(relay.socket_path, frame(method, params))
    assert result["error"]["code"] == code
    # The daemon repeats the same checks even if a defective relay omitted them.
    direct = request(
        app.socket_path,
        frame("worker.channel.request", binding.envelope(frame(method, params))),
    )
    assert direct["error"]["code"] == code
    assert app._inbox.outbox_count() == before
    assert "/host/secret" not in json.dumps(result)


@pytest.mark.parametrize("change", ["epoch", "session", "removed", "interactive_only"])
def test_expired_binding_never_renews(isolated, change):
    _, app, relay, binding = isolated
    if change == "epoch":
        app.epoch = "replacement-daemon"
    elif change == "session":
        app._harnesses.refs[("codex", "alice")] = "new-session"
    else:
        app._harnesses.refs.pop(("codex", "alice"))
        if change == "interactive_only":
            app.handle(
                "session.register",
                {
                    "actor": ACTOR,
                    "sessionRef": binding.session_ref,
                    "cwd": str(app.mobe_home),
                    "command": ["codex"],
                    "source": "codex-app-server",
                },
            )
    result = request(relay.socket_path, frame())
    assert result["error"]["code"] == "STALE_SESSION"
    sent = request(
        relay.socket_path, frame("message.send", {"to": [OTHER], "message": "x"})
    )
    assert sent["error"]["code"] == "STALE_SESSION"
    assert app._inbox.outbox_count() == 0


def test_send_retry_and_cross_worker_id_namespace(isolated):
    root, app, relay, binding = isolated
    sent = frame("message.send", {"to": [_bob(app)], "summary": "hello", "message": "hello"})
    first = _result_payload(request(relay.socket_path, sent))
    second = _result_payload(request(relay.socket_path, sent))
    assert first["messageId"] == second["messageId"]
    assert app._inbox.outbox_count() == 1
    row = app._inbox.outbox_item(first["messageId"])
    assert row.message.sender == binding.actor
    with BoundWorkerRelay(
        directory=root / "other",
        daemon_socket=app.socket_path,
        binding=replace(binding, actor=_bob(app), session_ref="bob-session"),
    ) as other:
        third = _result_payload(request(other.socket_path, sent))
    assert third["messageId"] != first["messageId"]
    assert app._inbox.outbox_count() == 2
    assert (
        request(
            relay.socket_path,
            frame("message.send", {"to": [_bob(app)], "summary": "x", "message": "x"}, None),
        )["error"]["code"]
        == "INVALID_REQUEST"
    )



@pytest.fixture
def enforced_isolated(monkeypatch, request):
    monkeypatch.setenv("MOBE_SENDER_AUTH_MODE", "enforce")
    return request.getfixturevalue("isolated")


def test_enforced_sender_auth_preserves_scoped_relay_identity_and_retry(enforced_isolated):
    """The worker relay's fenced sender must survive the sender-auth rollout."""
    _, app, relay, binding = enforced_isolated
    assert app._sender_auth_enforced is True
    sent = frame("message.send", {"to": [_bob(app)], "summary": "relay-auth", "message": "relay-auth"})
    first = _result_payload(request(relay.socket_path, sent))
    retry = _result_payload(request(relay.socket_path, sent))
    assert retry["messageId"] == first["messageId"]
    assert app._inbox.outbox_count() == 1
    row = app._inbox.outbox_item(first["messageId"])
    assert row.message.sender == binding.actor
    assert json.loads(row.message.payload)["origin"] == {"via": "session"}
    assert request(relay.socket_path, frame("message.send", {
        "to": [_bob(app)], "summary": "spoof", "message": "spoof", "onBehalfOf": _bob(app),
    }))["error"]["code"] == "INVALID_ARGUMENT"
    app._harnesses.refs[("codex", "alice")] = "replacement-session"
    assert request(relay.socket_path, sent)["error"]["code"] == "STALE_SESSION"
    assert app._inbox.outbox_count() == 1

def test_python_and_typescript_clients_use_same_socket(isolated, monkeypatch):
    root, _, relay, binding = isolated
    monkeypatch.setenv("HARNESS_STATE_DIR", str(relay.directory))
    monkeypatch.setenv("MOBE_HOME", str(root / "wrong-home"))
    monkeypatch.setenv("HARNESS_SOCKET_PATH", str(root / "wrong.sock"))
    assert _cli_get_services()._socket_path() == relay.socket_path

    async def call():
        return await StatelessDaemonProxy(
            UnixDaemonConnectionFactory(_cli_get_services()._socket_path())
        ).call(
            actor=binding.actor,
            session_ref=binding.session_ref,
            method="identity.whoami",
            params={},
            mutation=False,
        )

    assert anyio.run(call)["actor"] == binding.actor
    if shutil.which("node") is None:
        pytest.skip("Node unavailable: actual TS carrier NOT_RUN")
    version = subprocess.check_output(["node", "--version"], text=True).strip()
    major, minor = [int(part) for part in version.lstrip("v").split(".")[:2]]
    if (major, minor) < (22, 6):
        pytest.skip("Node lacks native TypeScript stripping: actual TS carrier NOT_RUN")
    source = (
        Path(__file__).resolve().parents[3] / 'src/mobe/core/edge/adapters/harness/pi/resources/pi_daemon_ipc.ts'
    )
    script = f"import {{daemonSocketPath,callDaemon}} from {json.dumps(source.as_uri())}; console.log(JSON.stringify({{socket:daemonSocketPath(), result:await callDaemon('identity.whoami',{{actor:{json.dumps(binding.actor)},sessionRef:{json.dumps(binding.session_ref)}}},false)}}));"
    result = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    parsed = json.loads(result.stdout)
    assert parsed["socket"] == str(relay.socket_path)
    assert parsed["result"]["actor"] == binding.actor


@pytest.mark.parametrize("isolated", [0.5], indirect=True)
def test_half_frame_deadline_and_close_revoke_connections(isolated):
    _, _, relay, binding = isolated
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(2)
    client.connect(str(relay.socket_path))
    client.sendall(b'{"version":')
    assert json.loads(client.recv(4096))["error"]["code"] == "DAEMON_UNAVAILABLE"
    client.close()
    assert _result_payload(request(relay.socket_path, frame()))["actor"] == binding.actor
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as old:
        old.connect(str(relay.socket_path))
        old.sendall(b"{")
        relay.close()
    assert not relay.socket_path.exists()
    assert not relay._threads
    with pytest.raises(RuntimeError):
        relay.start()


@pytest.mark.parametrize(
    "value",
    (
        pytest.param([], id="array"),
        pytest.param(None, id="null"),
        pytest.param({**frame(), "version": True}, id="boolean-version"),
        pytest.param({**frame(), "id": []}, id="invalid-id"),
        pytest.param({**frame(), "params": []}, id="invalid-params"),
        pytest.param({**frame(), "extra": 1}, id="unknown-field"),
    ),
)
def test_limit_and_unknown_payloads_leave_channel_usable(isolated, monkeypatch, value):
    _, _, relay, binding = isolated
    import mobe.core.runtime.harness.turn_delivery.channel.worker_relay as module

    monkeypatch.setattr(module, "MAX_FRAME_BYTES", 4096)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(6)
        peer.connect(str(relay.socket_path))
        peer.sendall(b"x" * 4097)
        with peer.makefile("rb") as stream:
            assert json.loads(stream.readline())["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert "error" in request(relay.socket_path, value)
    assert _result_payload(request(relay.socket_path, frame()))["actor"] == binding.actor != ACTOR


def test_worker_mcp_read_crosses_bound_relay_and_returns_daemon_batch(isolated):
    _, app, relay, binding = isolated
    app._inbox.receive(message(binding.actor, "batch-private"))
    server = create_mcp_server(
        StatelessDaemonProxy(UnixDaemonConnectionFactory(relay.socket_path)),
        actor=binding.actor,
        session_ref=binding.session_ref,
    )

    async def call() -> dict[str, object]:
        async with (
            InMemoryTransport(server) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as client,
        ):
            await client.initialize()
            result = await client.call_tool("harness_read", {})
        assert result.is_error is not True
        assert isinstance(result.structured_content, dict)
        return result.structured_content

    payload = anyio.run(call)

    assert payload["format"] == "inbox-batch-v1"
    assert payload["itemCount"] == 1
    assert payload["items"][0]["messageId"] == "batch-private"  # type: ignore[index]
    delivery = payload["delivery"]
    assert isinstance(delivery, dict)
    assert delivery["text"].startswith("[Harness Network inbox batch")
    assert "private" in delivery["text"]


def test_existing_paths_permissions_and_no_unrelated_cleanup(isolated):
    root, _, relay, binding = isolated
    assert stat.S_IMODE(relay.directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(relay.socket_path.stat().st_mode) == 0o600
    existing = root / "existing"
    existing.mkdir()
    for path in (existing, root / "link"):
        if path.name == "link":
            path.symlink_to(existing, target_is_directory=True)
        with pytest.raises(FileExistsError):
            BoundWorkerRelay(
                directory=path, daemon_socket=relay.daemon_socket, binding=binding
            ).start()
        assert existing.is_dir()
    preserved = relay.directory / "unrelated"
    preserved.write_text("keep")
    relay.close()
    assert preserved.read_text() == "keep"


def test_daemon_errors_do_not_disclose_paths(isolated):
    _, app, relay, _ = isolated
    # A valid method with invalid business data reaches the real daemon; its
    # diagnostic may contain this string, but the guest only receives a code.
    result = request(
        relay.socket_path,
        frame("message.reply", {"messageId": "/private/host/secret", "message": "x"}),
    )
    assert "error" in result
    assert "/private/host/secret" not in json.dumps(result)


def test_cannot_ack_or_reply_to_other_workers_message(isolated):
    _, app, relay, _ = isolated
    app._inbox.receive(message(OTHER, "other-private"))
    for method, params in (
        ("message.ack", {"messageId": "other-private"}),
        ("message.reply", {"messageId": "other-private", "message": "forged"}),
    ):
        result = request(relay.socket_path, frame(method, params))
        assert "error" in result or _result_payload(result).get("ok") is False, result
    assert app._inbox.consumption_state("other-private").value == "pending"
    assert app._inbox.outbox_count() == 0


def test_unreachable_daemon_has_no_ambient_fallback(isolated, monkeypatch):
    root, app, relay, _ = isolated
    monkeypatch.setenv("HARNESS_SOCKET_PATH", str(app.socket_path))
    relay.daemon_socket = root / "missing.sock"
    result = request(relay.socket_path, frame())
    assert result["error"]["code"] == "DAEMON_UNAVAILABLE"
    assert str(root) not in json.dumps(result)


def test_busy_relay_bounds_admission_and_recovers(isolated):
    root, app, _, binding = isolated
    with BoundWorkerRelay(
        directory=root / "small",
        daemon_socket=app.socket_path,
        binding=binding,
        max_clients=1,
        timeout=0.3,
    ) as relay:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as first:
            first.settimeout(2)
            first.connect(str(relay.socket_path))
            first.sendall(b"{")
            deadline = time.monotonic() + 1
            while not relay._threads and time.monotonic() < deadline:
                time.sleep(0.005)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as excess:
                excess.settimeout(2)
                excess.connect(str(relay.socket_path))
                assert excess.recv(1) == b""
            assert "error" in json.loads(first.recv(4096))
        deadline = time.monotonic() + 1
        while relay._threads and time.monotonic() < deadline:
            time.sleep(0.005)
        assert not relay._threads
        assert _result_payload(request(relay.socket_path, frame()))["actor"] == binding.actor


def test_listen_and_forward_go_through_the_ipc_seam(isolated):
    """The relay's listener and its daemon forward both use the seam entry points."""

    root, app, relay, binding = isolated
    recorder = RecordingBackend()
    with local_ipc_backend(recorder):
        with BoundWorkerRelay(
            directory=root / "seam",
            daemon_socket=app.socket_path,
            binding=binding,
        ) as seam_relay:
            assert (
                _result_payload(request(seam_relay.socket_path, frame()))["actor"]
                == binding.actor
            )
    assert recorder.listens == [(seam_relay.socket_path, 4)]
    assert recorder.connects == [app.socket_path]


def test_close_never_unlinks_a_socket_the_relay_did_not_bind(isolated):
    """The recorded (st_dev, st_ino) gates the close-time unlink."""

    _, _, relay, _ = isolated
    info = relay.socket_path.lstat()
    assert relay._socket_identity == (info.st_dev, info.st_ino)
    relay.socket_path.unlink()
    replacement = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    replacement.bind(str(relay.socket_path))
    replacement.listen(1)
    try:
        relay.close()
        assert relay.socket_path.exists()
    finally:
        replacement.close()
        relay.socket_path.unlink(missing_ok=True)


def test_close_does_not_unlink_a_rebind_that_reuses_the_freed_inode(
    isolated, monkeypatch: pytest.MonkeyPatch
):
    """A rebind racing close() cannot borrow the relay's identity once freed.

    ext4 hands a just-freed inode number to the next socket file at the same
    path; the ``lstat`` seam reports that collision on every filesystem.
    """

    _, _, relay, _ = isolated
    server = relay._server
    recorded = relay._socket_identity
    replacement = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    class RebindWhenListenerCloses:
        def __getattr__(self, name):
            return getattr(server, name)

        def close(self):
            server.close()
            relay.socket_path.unlink(missing_ok=True)
            replacement.bind(str(relay.socket_path))
            replacement.listen(1)

    real_lstat = Path.lstat

    def lstat_reusing_freed_inode(path):
        info = real_lstat(path)
        if path != relay.socket_path or not stat.S_ISSOCK(info.st_mode):
            return info
        return types.SimpleNamespace(
            st_mode=info.st_mode, st_dev=recorded[0], st_ino=recorded[1]
        )

    relay._server = RebindWhenListenerCloses()
    monkeypatch.setattr(Path, "lstat", lstat_reusing_freed_inode)
    try:
        relay.close()
        assert relay.socket_path.exists()
    finally:
        monkeypatch.undo()
        relay._server = server
        replacement.close()
        relay.socket_path.unlink(missing_ok=True)
