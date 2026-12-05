"""Member completion receipts across application process replacement in one home."""

from contextlib import contextmanager
import hashlib
import multiprocessing
import os
import secrets

from mobe import __version__
from mobe.core.app.application import DaemonApplication
from mobe.core.app.daemon_wiring import daemon_dependencies
from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay
from mobe.core.edge.api.mcp.unix import UnixDaemonConnection
from mobe.kernel import CHANNEL_PROTOCOL_VERSION, process_birth_identity
from tests.support.runtime._owned_applications import close_application


_CAPABILITIES = dict(wholeSessionTurns=True, preparation=True, permissionWait=False, producerActivity=False)


def _serve(home, endpoint, binding, verifier, control):
    application = DaemonApplication(
        state_dir=home / "state", mobe_home=home, socket_path=home / "daemon.sock",
        node_id="test-node", owner="test-owner", **daemon_dependencies(),
    )
    events = []
    try:
        with MemberCarrierRelay(
            endpoint, binding, current=lambda: binding, token_digest=verifier,
            daemon_epoch=application.epoch, observe=lambda **event: events.append(event),
        ):
            control.send(application.epoch)
            control.recv()
        control.send(events)
    finally:
        close_application(application)
        control.close()


@contextmanager
def _generation(home, binding, token):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    endpoint = home / f"{binding.member}-{binding.launch_id}.sock"
    process = context.Process(target=_serve, args=(
        home, endpoint, binding, hashlib.sha256(token.encode()).digest(), child,
    ))
    process.start()
    child.close()
    events = []
    try:
        assert parent.poll(30), "relay process did not become ready"
        epoch = parent.recv()
        request = UnixDaemonConnection(endpoint)._request_sync
        identity = dict(actor=binding.actor, member=binding.member, sessionRef=binding.session_ref,
                        producerEpoch="carrier-1", reportToken=token)
        hello = request("agent.member.carrier.hello", {
            **identity, "channelBuildVersion": __version__, "channelProtocolVersion": CHANNEL_PROTOCOL_VERSION,
            "capabilities": _CAPABILITIES,
        }, None)
        assert hello["ready"] and hello["daemonEpoch"] == epoch

        def report(suffix, **params):
            return request(f"agent.member.turn.{suffix}", {**identity, "daemonEpoch": epoch, **params}, None)

        yield epoch, report, events
        parent.send("stop")
        assert parent.poll(10), "relay process did not return observations"
        events.extend(parent.recv())
        process.join(10)
        assert process.exitcode == 0
    finally:
        parent.close()
        if process.is_alive():
            process.terminate()
            process.join(10)
        process.close()


def test_replay_after_process_reconstruction_preserves_completed_receipts(tmp_path):
    parent_pid = os.getppid()
    binding = MemberCarrierBinding("agent-a", "editor", "launch-a", "session-a", parent_pid,
                                   process_birth_identity(parent_pid))
    token = secrets.token_hex(32)
    with _generation(tmp_path, binding, token) as (first_epoch, report, original_events):
        report("started", reportId="one")
        original = report("ended", reportIds=["one", "two"])
    assert original["turnCount"] == 2
    assert [event["phase"] for event in original_events] == ["started", "completed", "completed"]

    with _generation(tmp_path, binding, token) as (second_epoch, report, replay_events):
        assert first_epoch != second_epoch
        assert report("refresh", schemaVersion=1, seq=1, capabilities=_CAPABILITIES, openRuns=[])["applied"]
        replayed = report("ended", reportIds=["one"])
    assert (replayed, replay_events) == (original, [])
