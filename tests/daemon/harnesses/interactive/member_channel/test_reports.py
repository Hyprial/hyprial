import os
from dataclasses import replace

import pytest

from mobe import __version__
from mobe.core.edge.api.mcp.api import DaemonRequestRejected
from mobe.core.edge.api.mcp.unix import UnixDaemonConnection
from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.kernel import (
    CHANNEL_PROTOCOL_VERSION,
    DaemonRequestError,
    ipc_errors,
    process_birth_identity,
)


HELLO = "agent.member.carrier.hello"
START = "agent.member.turn.started"
END = "agent.member.turn.ended"
REFRESH = "agent.member.turn.refresh"
IDENTITY = {
    "actor": "agent-a",
    "member": "editor",
    "sessionRef": "session-a",
    "producerEpoch": "producer-a",
}
CAPS = {
    "wholeSessionTurns": True,
    "preparation": True,
    "permissionWait": False,
    "producerActivity": False,
}
HANDSHAKE = {
    "channelProtocolVersion": CHANNEL_PROTOCOL_VERSION,
    "channelBuildVersion": __version__,
    "capabilities": CAPS,
}


@pytest.mark.parametrize("method", [HELLO, START, END, REFRESH])
@pytest.mark.parametrize("origin", [None, "ipc", "local-gui", "worker", "member-relay"])
def test_public_dispatch_cannot_report(method, origin):
    with pytest.raises(DaemonRequestError) as failure:
        METHOD_REGISTRY.invoke(
            object(), method, IDENTITY, trusted_message_origin=origin
        )
    assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
    assert not METHOD_REGISTRY.get(method).spec.http_exposed


def test_two_members_sharing_an_actor_keep_separate_receipts(tmp_path):
    from contextlib import ExitStack
    from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay

    pid = os.getppid()
    clients = []
    with ExitStack() as stack:
        for member in ("editor", "reviewer"):
            binding = MemberCarrierBinding("agent-a", member, member, "same-session", pid, process_birth_identity(pid))
            path = tmp_path / member
            relay = stack.enter_context(MemberCarrierRelay(path, binding, current=lambda b=binding: b, daemon_epoch="epoch"))
            request = UnixDaemonConnection(path)._request_sync
            identity = {**IDENTITY, "member": member, "sessionRef": binding.session_ref}
            request(HELLO, {**identity, **HANDSHAKE}, None)
            clients.append((relay, request, {**identity, "reportId": "same-run", "daemonEpoch": "epoch"}))
        editor, reviewer = clients
        editor[1](START, editor[2], None)
        assert editor[0].reports.snapshot().open_count == 1
        assert reviewer[0].reports.snapshot().open_count == 0
        with pytest.raises(DaemonRequestRejected) as failure:
            editor[1](START, reviewer[2], None)
        assert failure.value.code == ipc_errors.SESSION_SUPERSEDED
        reviewer[1](START, reviewer[2], None)
        assert reviewer[0].reports.snapshot().open_count == 1


def test_private_relay_checks_live_binding_and_orders_reports(tmp_path):
    from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay

    pid = os.getppid()
    bound = MemberCarrierBinding(
        "agent-a", "editor", "launch-one", "session-a", pid, process_birth_identity(pid)
    )
    current = bound
    path = tmp_path / "carrier.sock"
    relay = MemberCarrierRelay(
        path, bound, current=lambda: current, daemon_epoch="daemon-a"
    )
    client = UnixDaemonConnection(path)

    def call(method, **changes):
        return client._request_sync(method, {**IDENTITY, **changes}, None)

    with relay:
        with pytest.raises(DaemonRequestRejected) as failure:
            call(HELLO, **HANDSHAKE, member="wrong")
        assert failure.value.code == ipc_errors.SESSION_SUPERSEDED
        current = None
        with pytest.raises(ipc_errors.DaemonUnavailableError):
            call(HELLO, **HANDSHAKE)
        current = bound
        with pytest.raises(DaemonRequestRejected) as failure:
            call("agent.tui.attach", name="helper")
        assert failure.value.code == ipc_errors.METHOD_NOT_FOUND
        assert call(HELLO, **HANDSHAKE)["daemonEpoch"] == "daemon-a"
        epoch = {"daemonEpoch": "daemon-a"}
        started = call(START, **epoch, reportId="run")
        assert call(START, **epoch, reportId="run") == started
        assert call(END, **epoch, reportIds=["run"])["turnCount"] == 1
        assert call(END, **epoch, reportIds=["run"])["turnCount"] == 1
        state = {"schemaVersion": 1, "seq": 1, "openRuns": [], "capabilities": CAPS}
        assert (
            call(REFRESH, **state, daemonEpoch="old")["rejectionReason"]
            == "stale_daemon_epoch"
        )
        assert call(REFRESH, **epoch, **state)["applied"]
        assert call(REFRESH, **epoch, **state)["rejectionReason"] == "stale_sequence"
        call(HELLO, **HANDSHAKE, producerEpoch="replacement")
        with pytest.raises(DaemonRequestRejected) as failure:
            call(START, **epoch, reportId="late")
        assert failure.value.code == ipc_errors.SESSION_SUPERSEDED
        current = replace(bound, launch_id="next-launch")
        with pytest.raises(DaemonRequestRejected) as failure:
            call(HELLO, **HANDSHAKE)
        assert failure.value.code == ipc_errors.SESSION_SUPERSEDED
    with MemberCarrierRelay(
        path, bound, current=lambda: bound, daemon_epoch="daemon-b"
    ):
        with pytest.raises(DaemonRequestRejected) as failure:
            call(START, daemonEpoch="daemon-a", reportId="survived")
        assert failure.value.code == ipc_errors.STALE_SESSION
        assert call(HELLO, **HANDSHAKE)["refreshRequired"]
        assert call(REFRESH, **state, daemonEpoch="daemon-b")["applied"]
    foreign = replace(
        bound,
        process_pid=os.getpid(),
        process_identity=process_birth_identity(os.getpid()),
    )
    with MemberCarrierRelay(
        path, foreign, current=lambda: foreign, daemon_epoch="daemon-b"
    ):
        with pytest.raises(DaemonRequestRejected) as failure:
            call(HELLO, **HANDSHAKE)
        assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
