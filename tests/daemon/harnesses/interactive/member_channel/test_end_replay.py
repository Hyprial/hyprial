"""Member completion receipts across application process replacement in one home."""

from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
import hashlib
import json
import multiprocessing
import os
import secrets

import pytest

from mobe import __version__
from mobe.core.app.application import DaemonApplication
from mobe.core.app.biz_hooks.recap.consumer import RecapHookConsumer
from mobe.core.app.hooks import DaemonHookService
from mobe.core.app.daemon_wiring import daemon_dependencies
from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay
from mobe.core.edge.api.mcp.api import DaemonDisconnected
from mobe.core.edge.api.mcp.unix import UnixDaemonConnection
from mobe.core.runtime.harness.turn_delivery.service import InboxTurnHookInvoker
from mobe.kernel import CHANNEL_PROTOCOL_VERSION, HookBus, process_birth_identity
from tests.daemon.harnesses.interactive.member_channel.inbox_support import open_member_inbox
from tests.support.actor_hosts import new_actor_host
from tests.support.runtime._owned_applications import close_application


_HANDLER = "agent:test-owner:test-node:handler"
_CAPABILITIES = dict(wholeSessionTurns=True, preparation=True, permissionWait=False, producerActivity=False)


def _serve(home, endpoint, binding, verifier, control, crash):
    application = DaemonApplication(
        state_dir=home / "state", mobe_home=home, socket_path=home / "daemon.sock",
        node_id="test-node", owner="test-owner", **daemon_dependencies(),
    )
    events = []
    try:
        with open_member_inbox(application.state_dir, online_handler=_HANDLER) as inbox:
            bus = HookBus(actor_host=new_actor_host())
            recap = RecapHookConsumer(home_for_actor=lambda _: home)
            hooks = DaemonHookService(
                bus=bus, member_turn_inbox=inbox, consumers={"recap": recap},
                config_path_for_agent=lambda actor: home / ("hooks.json" if actor == binding.actor else "absent"),
                handler_notifier=InboxTurnHookInvoker(inbox, callback_actor="agent:test-owner:test-node:hooks").notify,
            )
            def observe(event):
                events.append({"phase": event.event.split(".")[1], **event.payload})

            hooks.register_consumer("capture", SimpleNamespace(observe=observe), ("turn.completed",))
            if crash == "before-ack":
                inbox.ack_member_turn = lambda *args: os._exit(73)
            try:
                hooks.drain_member_turns()
                with MemberCarrierRelay(
                    endpoint, binding, current=lambda: binding, token_digest=verifier, inbox=inbox,
                    daemon_epoch=application.epoch, observe=lambda **event: events.append(event),
                    drain_member_turns=(lambda: os._exit(73)) if crash == "after-commit" else hooks.drain_member_turns,
                ):
                    control.send(application.epoch)
                    control.recv()
                control.send(events)
            finally:
                bus.close(5)
                recap.close()
    finally:
        close_application(application)
        control.close()


@contextmanager
def _generation(home, binding, token, *, crash=None):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    endpoint = home / f"{binding.member}-{binding.launch_id}.sock"
    process = context.Process(target=_serve, args=(
        home, endpoint, binding, hashlib.sha256(token.encode()).digest(), child, crash,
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
        if crash:
            process.join(10)
            assert process.exitcode == 73
        else:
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
        started = report("started", reportId="one")
        original = report("ended", reportIds=["one", "two"])
    assert original["turnCount"] == 2
    assert [event["phase"] for event in original_events] == ["started", "completed", "completed"]

    with _generation(tmp_path, binding, token) as (second_epoch, report, replay_events):
        assert first_epoch != second_epoch
        assert report("refresh", schemaVersion=1, seq=1, capabilities=_CAPABILITIES, openRuns=[])["applied"]
        assert report("started", reportId="one") == started
        replayed = report("ended", reportIds=["one"])
    assert (replayed, replay_events) == (original, [])

    for new_binding in (replace(binding, launch_id="launch-b"), replace(binding, member="reviewer")):
        with _generation(tmp_path, new_binding, secrets.token_hex(32)) as (_, report, fresh_events):
            fresh = report("ended", reportIds=["one"])
        assert fresh["turnCount"] == 1
        assert len(fresh_events) == 1
        assert fresh_events[0]["member"] == new_binding.member
        assert fresh_events[0]["launchId"] == new_binding.launch_id
        assert fresh_events[0]["eventId"] != original_events[1]["eventId"]


@pytest.mark.parametrize("crash", [None, "after-commit", "before-ack"])
def test_one_handler_request_and_one_recap_across_recovery(tmp_path, crash):
    parent_pid = os.getppid()
    binding = MemberCarrierBinding("agent-a", "editor", "launch-a", "session-a", parent_pid,
                                   process_birth_identity(parent_pid))
    token = secrets.token_hex(32)
    (tmp_path / "hooks.json").write_text(json.dumps({"schemaVersion": 2, "hooks": [
        {"events": ["turn.completed"], "consumer": "recap"},
        {"events": ["turn.completed"], "handler": _HANDLER},
    ]}), encoding="utf-8")
    with _generation(tmp_path, binding, token, crash=crash) as (_, report, _events):
        if crash:
            with pytest.raises(DaemonDisconnected):
                report("ended", reportIds=["r1"])
        else:
            assert report("ended", reportIds=["r1"])["turnCount"] == 1
    recap = tmp_path / "state" / "recaps.jsonl"
    with open_member_inbox(tmp_path / "state") as inbox:
        assert len(inbox.pending_member_turns()) == int(crash is not None)
        assert len(inbox.pending_messages(_HANDLER)) == int(crash != "after-commit")
    if crash == "after-commit":
        assert not recap.exists()
    else:
        assert len(recap.read_text().splitlines()) == 1
    with _generation(tmp_path, binding, token) as (_, report, _events):
        assert report("ended", reportIds=["r1"])["turnCount"] == 1
    with open_member_inbox(tmp_path / "state") as inbox:
        assert not inbox.pending_member_turns()
        messages = inbox.pending_messages(_HANDLER)
        assert len(messages) == 1
        document = json.loads(json.loads(messages[0].payload)["message"])
    lines = recap.read_text().splitlines()
    assert len(lines) == 1
    payload = document["payload"]
    assert json.loads(lines[0])["eventId"] == payload["eventId"]
    assert (payload["member"], payload["launchId"], payload["reportId"]) == ("editor", "launch-a", "r1")
