import hashlib
import os
import secrets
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
    assert failure.value.code == ipc_errors.METHOD_NOT_FOUND
    assert METHOD_REGISTRY.get(method) is None


def test_two_members_sharing_an_actor_keep_separate_receipts(tmp_path, member_inbox):
    from contextlib import ExitStack
    from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay

    pid = os.getppid()
    clients = []
    with ExitStack() as stack:
        for member in ("editor", "reviewer"):
            binding = MemberCarrierBinding("agent-a", member, member, "same-session", pid, process_birth_identity(pid))
            path = tmp_path / member
            token = secrets.token_hex(32)
            relay = stack.enter_context(MemberCarrierRelay(
                path, binding, current=lambda b=binding: b, daemon_epoch="epoch",
                token_digest=hashlib.sha256(token.encode()).digest(),
                inbox=member_inbox, drain_member_turns=lambda: None,
            ))
            request = UnixDaemonConnection(path)._request_sync
            identity = {**IDENTITY, "member": member, "sessionRef": binding.session_ref, "reportToken": token}
            request(HELLO, {**identity, **HANDSHAKE}, None)
            clients.append((relay, request, {**identity, "reportId": "same-run", "daemonEpoch": "epoch"}))
        editor, reviewer = clients
        editor[1](START, editor[2], None)
        assert editor[0].reports.snapshot().open_count == 1
        assert reviewer[0].reports.snapshot().open_count == 0
        with pytest.raises(DaemonRequestRejected) as failure:
            editor[1](START, reviewer[2], None)
        assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
        reviewer[1](START, reviewer[2], None)
        assert reviewer[0].reports.snapshot().open_count == 1


def test_reporter_replacement_waits_for_previous_process_to_end(tmp_path, monkeypatch, member_inbox):
    from mobe.core.app.terminals import carrier

    token = secrets.token_hex(32)
    bound = carrier.MemberCarrierBinding("agent-a", "editor", "launch", "session-a", 10, "parent")
    relay = carrier.MemberCarrierRelay(
        tmp_path / "relay", bound, current=lambda: bound, daemon_epoch="epoch",
        token_digest=hashlib.sha256(token.encode()).digest(),
        inbox=member_inbox, drain_member_turns=lambda: None,
    )
    identities = {10: "parent", 11: "first", 12: "second"}
    monkeypatch.setattr(carrier, "process_parent_pid", lambda _: 10)
    monkeypatch.setattr(carrier, "process_birth_identity", identities.get)
    method = HELLO
    monkeypatch.setattr(carrier, "_read_report", lambda _: {
        "version": 1, "id": None, "method": method,
        "params": {**IDENTITY, **HANDSHAKE, "reportToken": token},
    })
    assert relay._response(None, 11)["result"]["ready"]
    assert relay._response(None, 12)["error"]["code"] == ipc_errors.CALLER_NOT_AUTHORIZED
    del identities[11]
    monkeypatch.setattr(carrier, "probe_process", lambda _: None)
    assert relay._response(None, 12)["error"]["code"] == ipc_errors.CALLER_NOT_AUTHORIZED

    def gone(_):
        raise ProcessLookupError

    monkeypatch.setattr(carrier, "probe_process", gone)
    method = START
    assert relay._response(None, 12)["error"]["code"] == ipc_errors.CALLER_NOT_AUTHORIZED
    method = HELLO
    assert relay._response(None, 12)["result"]["ready"]


def test_replayed_commit_closes_projection_after_lost_authority_response(tmp_path, member_inbox, monkeypatch):
    from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay

    pid = os.getppid()
    binding = MemberCarrierBinding("agent-a", "editor", "launch", "session-a", pid, process_birth_identity(pid))
    reports = MemberCarrierRelay(
        tmp_path / "relay", binding, current=lambda: binding, token_digest=secrets.token_bytes(32),
        daemon_epoch="epoch", inbox=member_inbox, drain_member_turns=lambda: None,
    ).reports
    reports.hello({**IDENTITY, **HANDSHAKE})
    reports.turn_started({**IDENTITY, "daemonEpoch": "epoch", "reportId": "r1"})
    end = {**IDENTITY, "daemonEpoch": "epoch", "reportIds": ["r1"]}
    commit = member_inbox.complete_member_turns

    def lose_response(*args, **kwargs):
        commit(*args, **kwargs)
        raise TimeoutError("completion response lost")

    with monkeypatch.context() as patch:
        patch.setattr(member_inbox, "complete_member_turns", lose_response)
        with pytest.raises(TimeoutError):
            reports.turn_ended(end)
    assert reports.turn_ended(end)["turnCount"] == 1
    assert reports.snapshot().open_count == 0
    assert len(member_inbox.pending_member_turns()) == 1

    recovered = MemberCarrierRelay(
        tmp_path / "relay", binding, current=lambda: binding, token_digest=secrets.token_bytes(32),
        daemon_epoch="next", inbox=member_inbox, drain_member_turns=lambda: None,
    ).reports
    recovered.hello({**IDENTITY, **HANDSHAKE})
    assert recovered.turn_refresh({
        **IDENTITY, "daemonEpoch": "next", "seq": 1, "capabilities": CAPS,
        "openRuns": [{"reportId": "r1", "phase": "executing"}, {"reportId": "r2", "phase": "executing"}],
    })["applied"]
    assert recovered.snapshot().open_count == 1


def test_private_relay_checks_live_binding_and_orders_reports(tmp_path, member_inbox):
    from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay

    pid = os.getppid()
    bound = MemberCarrierBinding(
        "agent-a", "editor", "launch-one", "session-a", pid, process_birth_identity(pid)
    )
    current = bound
    path = tmp_path / "carrier.sock"
    token = secrets.token_hex(32)
    verifier = hashlib.sha256(token.encode()).digest()
    relay = MemberCarrierRelay(
        path, bound, current=lambda: current, daemon_epoch="daemon-a", token_digest=verifier,
        inbox=member_inbox, drain_member_turns=lambda: None,
    )
    client = UnixDaemonConnection(path)

    def call(method, **changes):
        return client._request_sync(method, {**IDENTITY, "reportToken": token, **changes}, None)

    with relay:
        with pytest.raises(DaemonRequestRejected) as failure:
            client._request_sync(HELLO, {**IDENTITY, **HANDSHAKE}, None)
        assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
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
        path, bound, current=lambda: bound, daemon_epoch="daemon-b", token_digest=verifier,
        inbox=member_inbox, drain_member_turns=lambda: None,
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
        path, foreign, current=lambda: foreign, daemon_epoch="daemon-b", token_digest=verifier,
        inbox=member_inbox, drain_member_turns=lambda: None,
    ):
        with pytest.raises(DaemonRequestRejected) as failure:
            call(HELLO, **HANDSHAKE)
        assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
