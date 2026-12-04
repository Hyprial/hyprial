"""Production Claude connector lifecycle through the HarnessLauncher dispatch table."""

import json
import os
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore
from mobe.core.runtime.harness import HarnessLauncher
from mobe.core.runtime.harness.worker_channel import build_worker_channel
from mobe.core.runtime.ports import MemberTerminalKey, ObservedTerminal, TerminalEvidence
from mobe.kernel import HarnessLaunchSpec


class Supervisor:
    def __init__(self):
        self.rows = ()
        self.launches = []
        self.removed = []

    def ensure_running(self):
        return self

    def member_snapshot(self, key):
        return self.rows

    def ensure_running_and_run_terminal(self, argv, **kwargs):
        self.launches.append((argv, kwargs))
        key = MemberTerminalKey(kwargs['agent_id'], kwargs['member'], kwargs['role'])
        row = ObservedTerminal(key, str(len(self.launches)), TerminalEvidence.LIVE,
                               kwargs['spec_digest'], 'core', kwargs['launch_id'].hex, 'fixture', os.getpid())
        self.rows = (*self.rows, row)
        return SimpleNamespace(address=row.ref)

    def stop_member_terminal(self, row, *, ended_only=False):
        current = next(r for r in self.rows if r.ref == row.ref and r.launch_id == row.launch_id)
        if ended_only:
            assert current.evidence is TerminalEvidence.PROGRAM_ENDED
        self.removed.append(current)
        self.rows = tuple(r for r in self.rows if r != current)


@pytest.fixture
def rig(tmp_path_factory):
    from mobe.core.app.terminals.connector import ClaudeMemberConnector

    tmp_path = tmp_path_factory.mktemp('hc')
    desired = DesiredStateStore(tmp_path / 'state' / 'desired.json')
    app = SimpleNamespace(
        agents=SimpleNamespace(require=lambda _: SimpleNamespace(agent_id='durable-id')),
        desired_state=desired, state_dir=tmp_path / 'state', mobe_home=tmp_path, epoch='epoch',
        _agent_session_domains=SimpleNamespace(agent=SimpleNamespace(resolve_workspace_path=lambda _: tmp_path)),
    )
    supervisor = Supervisor()
    spec = HarnessLaunchSpec('claude', 'worker', False, member='editor', cwd=str(tmp_path),
                             command=(str(tmp_path / 'claude'),))
    desired.upsert_harness(spec)
    connectors = []

    def boot():
        connector = ClaudeMemberConnector(app, supervisor_for=lambda _: supervisor)
        connectors.append(connector)
        def channel(spec):
            return build_worker_channel(actor='agent:owner:node:worker', session_ref=spec.session_ref or str(uuid4()),
                                        mobe_home=tmp_path, state_dir=app.state_dir)
        return connector, HarnessLauncher(interactive_connectors={'claude': connector}, worker_channel_factory=channel)

    yield SimpleNamespace(boot=boot, spec=spec, desired=desired, host=supervisor)
    for connector in connectors:
        connector.close()


def test_fresh_adopt_then_fenced_exit(rig):
    from mobe.core.runtime.harness.runtime.ports import EnsureHarnessCommand, HarnessLaunchProjection
    from tests.daemon.lifecycle.lifecycle.ports.support import _request

    rig.desired.remove_harness('claude', 'worker', 'editor')
    request = _request('fresh', 0, EnsureHarnessCommand('member-start', HarnessLaunchProjection(
        'claude', 'worker', False, member='editor', cwd=rig.spec.cwd, command=rig.spec.command)))
    provenance, _ = rig.desired.apply_harness_lifecycle(request)
    connector, launcher = rig.boot()
    process = launcher.start(rig.spec)
    argv, kwargs = rig.host.launches[0]
    assert kwargs['agent_id'] == 'durable-id' and kwargs['member'] == 'editor' and kwargs['keep']
    assert argv[argv.index('--session-id') + 1] == process.session_ref
    assert kwargs['env']['MOBE_WORKER_ACTOR'] == 'agent:owner:node:worker'
    cfg = Path(argv[argv.index('--mcp-config') + 1])
    args = json.loads(cfg.read_bytes())['mcpServers']['mobe']['args']
    relay = Path(args[args.index('--member-relay') + 1])
    assert not relay.exists() and process._current() is None
    durable = replace(rig.spec, session_ref=process.session_ref)
    assert rig.desired.confirm_harness_lifecycle(request.attempt_token, provenance.resource_token, durable)
    assert process.running and relay.exists() and process._current() == process.binding
    assert process.read_run_facts().known is False
    connector.close()
    assert cfg.exists() and not relay.exists() and not rig.host.removed
    next_connector, restarted = rig.boot()
    adopted = restarted.start(durable)
    assert len(rig.host.launches) == 1 and relay.exists() and adopted.session_ref == process.session_ref
    rig.host.rows = (replace(rig.host.rows[0], evidence=TerminalEvidence.PROGRAM_ENDED),)
    assert not adopted.running
    assert not cfg.exists() and not relay.exists()
    assert rig.desired.load().harnesses == (replace(durable, status='stopped'),)
    assert not next_connector.automatic_restore_allowed(durable)
    assert [r.evidence for r in rig.host.removed] == [TerminalEvidence.PROGRAM_ENDED]


def test_resume_host_loss_and_stale_exit(rig):
    spec = replace(rig.spec, session_ref=str(uuid4()))
    rig.desired.upsert_harness(spec)
    connector, launcher = rig.boot()
    process = launcher.start(spec)
    argv, _ = rig.host.launches[0]
    assert argv[argv.index('--resume') + 1] == spec.session_ref
    live = rig.host.rows[0]
    rig.host.rows = None
    assert process.running and process.liveness().state == 'unknown'
    rig.host.rows = (replace(live, evidence=TerminalEvidence.HOST_LOST),)
    assert not process.running and connector.automatic_restore_allowed(spec)
    replacement = launcher.start(spec)
    second = rig.host.rows[-1]
    rig.desired.remove_harness('claude', 'worker', 'editor')
    rig.desired.upsert_harness(spec)
    rig.host.rows = (replace(second, evidence=TerminalEvidence.PROGRAM_ENDED),)
    assert not replacement.running
    assert rig.desired.load().harnesses == (spec,)


def test_own_member_digest_uses_cell_name_env_and_launched_policy(rig, monkeypatch):
    import mobe.core.app.terminals.connector as module
    from mobe.core.app.composition.cells.member_rows.rows import live_member_digest
    from mobe.core.runtime.harness.worker_channel import WorkerAuthorityPolicy

    connector, _ = rig.boot()
    agent = SimpleNamespace(agent_id='durable-id', actor='worker', uri='agent:owner:node:worker')
    connector.app.agents.require = lambda _: agent
    spec = replace(rig.spec, member='worker')
    rig.desired.upsert_harness(spec)
    monkeypatch.setattr(module.AppLocalMemberFacts, 'facts_for', lambda *args: SimpleNamespace(env_ref='env-a'))
    channel = build_worker_channel(actor=agent.uri, session_ref=str(uuid4()), mobe_home=connector.app.mobe_home,
                                   state_dir=connector.app.state_dir, authority=WorkerAuthorityPolicy(
                                       {'allowedTools': ['Read']}, 2, 'granted-policy'))
    connector(spec, channel, None, {})
    _, kwargs = rig.host.launches[0]
    assert kwargs['member'] == 'worker'
    assert kwargs['spec_digest'] == live_member_digest(connector.app, agent_id=agent.agent_id,
        member=agent.uri, env_ref='env-a', policy_digest='granted-policy', live_spec=spec)


def test_member_peer_ancestry_requires_live_generation_and_birth(rig, monkeypatch):
    import mobe.core.app.terminals.connector as module

    spec = replace(rig.spec, session_ref=str(uuid4()))
    rig.desired.upsert_harness(spec)
    connector, launcher = rig.boot()
    process = launcher.start(spec)
    parents = {543201: 543202, 543202: process.pid, 543203: 1, process.pid: 1}
    monkeypatch.setattr(module, 'process_parent_pid', parents.get)
    assert connector.owns_peer(543201) and connector.owns_peer(process.pid)
    assert not connector.owns_peer(543203)
    with pytest.raises(module.DaemonRequestError):
        connector.owns_peer(543204)
    monkeypatch.setattr(module, 'process_birth_identity', lambda _: 'other-generation')
    assert not connector.owns_peer(543201)


def test_actor_confirmed_session_stays_stopped_across_ticks(rig):
    from mobe.core.runtime.harness.actor.actor import HarnessRuntimeActor
    from mobe.core.runtime.harness.actor.facade import HarnessRuntimeFacade
    from mobe.core.runtime.harness.runtime.ports import EnsureHarnessCommand, HarnessLaunchProjection
    from mobe.kernel import LifecycleMutationCompleted, PortAdmission
    from tests.daemon.lifecycle.lifecycle.ports.support import _Events, _request

    rig.desired.remove_harness('claude', 'worker', 'editor')
    connector, launcher = rig.boot()
    events = _Events()
    actor = HarnessRuntimeActor(launcher, event_sink=events, desired_state=rig.desired,
                                automatic_restore_allowed=connector.automatic_restore_allowed)
    facade = HarnessRuntimeFacade(actor)
    request = _request('actor-start', 0, EnsureHarnessCommand('start', HarnessLaunchProjection(
        'claude', 'worker', False, member='editor', cwd=rig.spec.cwd, command=rig.spec.command)))
    try:
        assert actor.submit(request) is PortAdmission.ACCEPTED
        assert isinstance(events.wait(request.correlation_id), LifecycleMutationCompleted)
        row, = rig.desired.load().harnesses
        argv, _ = rig.host.launches[0]
        assert row.session_ref == argv[argv.index('--session-id') + 1]
        rig.host.rows = (replace(rig.host.rows[0], evidence=TerminalEvidence.PROGRAM_ENDED),)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and rig.desired.load().harnesses[0].status == 'running':
            facade.reconcile()
            time.sleep(0.01)
        for _ in range(3):
            facade.reconcile()
        assert rig.desired.load().harnesses == (replace(row, status='stopped'),)
        assert len(rig.host.launches) == 1
    finally:
        assert actor.close_runtime(3)


def test_explicit_stop_only_addresses_its_own_live_generation(rig):
    _, launcher = rig.boot()
    process = launcher.start(rig.spec)
    live = rig.host.rows[0]
    rig.host.rows = (replace(live, launch_id=uuid4().hex),)
    process.stop()
    assert not rig.host.removed


def test_explicit_stop_removes_its_terminal_and_ends_relay(rig):
    _, launcher = rig.boot()
    process = launcher.start(rig.spec)
    live = rig.host.rows[0]
    process.stop()
    process.stop()
    assert rig.host.removed == [live] and not process.running
