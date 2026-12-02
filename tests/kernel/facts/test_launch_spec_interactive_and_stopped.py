from dataclasses import replace
from types import SimpleNamespace

import pytest

from hyprial.daemon.impl.cells.reconcile.effects import (
    LocalMemberLaunchFacts,
    resolve_member_desired_spec,
)
from hyprial.daemon.impl.cells.reconcile.policy import policy_digest
from hyprial.daemon.impl.cells.structure import StructureMember
from hyprial.daemon.impl.composition.cells.member_rows.rows import live_member_digest
from hyprial.daemon.impl.composition.cells.reconcile import AppLocalMemberFacts
from hyprial.kernel import DesiredStateError, HarnessLaunchSpec


@pytest.mark.parametrize("status", ["running", "failed", "stopped"])
def test_interactive_launch_round_trips(status):
    spec = HarnessLaunchSpec("pi", "agent", False, status=status, session_ref="saved-session")
    record = spec.to_json()
    assert record["headless"] is False
    assert record.get("status") == (None if status == "running" else status)
    assert HarnessLaunchSpec.from_json(record, "launch") == spec


def test_legacy_launch_record_serialization_is_unchanged():
    record = {"provider": "pi", "name": "agent", "headless": True, "args": [], "ownership": "managed"}
    assert list(HarnessLaunchSpec.from_json(record, "launch").to_json().items()) == list(record.items())
    with pytest.raises(DesiredStateError, match="launch.headless"):
        HarnessLaunchSpec.from_json({"provider": "pi", "name": "agent"}, "launch")


@pytest.mark.parametrize("invalid", ["paused", None, []])
def test_unknown_status_is_refused_in_both_entry_points(invalid):
    with pytest.raises(DesiredStateError, match="status"):
        HarnessLaunchSpec("pi", "agent", False, status=invalid)
    with pytest.raises(DesiredStateError, match="launch.status"):
        HarnessLaunchSpec.from_json(
            {"provider": "pi", "name": "agent", "headless": True, "status": invalid}, "launch"
        )


@pytest.mark.parametrize("invalid", ["false", 0, 1, None])
def test_headless_must_be_a_boolean(invalid):
    with pytest.raises(DesiredStateError, match="headless"):
        HarnessLaunchSpec("pi", "agent", invalid)
    with pytest.raises(DesiredStateError, match="launch.headless"):
        HarnessLaunchSpec.from_json({"provider": "pi", "name": "agent", "headless": invalid}, "launch")


def test_member_mode_is_used_for_launch_and_digests():
    facts = LocalMemberLaunchFacts(
        "agent-id", "worker", harness="claude", cwd="/workspace", command=("claude",),
        args=("--verbose",), model_vendor="anthropic", model="example-model",
    )
    member = StructureMember("worker", "harness", allow=("Read",))
    headless, error = resolve_member_desired_spec(facts.agent_id, member, facts)
    assert error is None and headless is not None
    assert headless.base_digest == "5ad6ca2511d81c3c5eda40dc5bcbc49d50c2a5e89db55c5982e6dafa065b2c9f"
    assert headless.config_digest == "6d1aaea3ab6cd175202bdc4486ed073389a44d09059f7d41789768c41622639e"
    assert headless.policy_digest == "4bcd4257aab1775f046771eb3773bc903c24de8d426e0a46fabdfcae9462bcb9"
    assert headless.to_launch_spec("agent").headless is True

    interactive, error = resolve_member_desired_spec(facts.agent_id, member, replace(facts, headless=False))
    assert error is None and interactive is not None
    assert interactive.base_digest != headless.base_digest
    assert interactive.config_digest != headless.config_digest
    assert interactive.policy_digest == policy_digest(harness="claude", headless=False, allow=("Read",), deny=())
    live_spec = interactive.to_launch_spec("agent")
    assert live_spec.headless is False
    app = SimpleNamespace(
        agents=SimpleNamespace(list=lambda: [SimpleNamespace(agent_id=facts.agent_id, actor="agent")]),
        desired_state=SimpleNamespace(
            load=lambda: SimpleNamespace(harnesses=(live_spec,)),
            model_binding_store=SimpleNamespace(status=lambda *_: SimpleNamespace(cleanup=None, pending=None, binding=None)),
        ),
    )
    assert AppLocalMemberFacts(app).facts_for(facts.agent_id, member.name).headless is False
    for expected in (headless, interactive):
        assert live_member_digest(
            app, agent_id=facts.agent_id, member=member.name, env_ref=facts.env_ref,
            policy_digest=expected.policy_digest, live_spec=expected.to_launch_spec("agent"),
        ) == expected.config_digest
