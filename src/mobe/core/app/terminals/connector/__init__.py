"""Production Claude member terminal launch, adoption, and daemon observation."""

from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from mobe.core.app.composition.cells.member_rows.rows import live_member_digest
from mobe.core.app.composition.cells.reconcile import AppLocalMemberFacts, launch_member_name
from mobe.core.app.plugins import claude_plan, load_manifest, materialize_claude_skill_plugin
from mobe.core.edge.adapters.harness.claude.interface import prepare_claude_terminal
from mobe.core.runtime.harness import reconcile_snapshot
from mobe.core.runtime.ports import MemberTerminalKey, TerminalEvidence
from mobe.kernel import (
    DaemonRequestError, hc_core_socket_path, ipc_errors, process_birth_identity,
    process_parent_pid, read_private_file, write_private_file_atomic,
)

from ..members import launch_resource_token, member_supervisor
from .process import MemberProcess


def _row(state, spec):
    return next((row for row in state.harnesses if row.harness == spec.harness and row.name == spec.name
                 and row.member == spec.member and not row.headless), None)


def _launch_digest(app, agent, spec, channel):
    member = launch_member_name(agent, spec)
    facts = AppLocalMemberFacts(app).facts_for(agent.agent_id, member)
    policy = None if channel.authority is None else channel.authority.digest
    return live_member_digest(app, agent_id=agent.agent_id, member=member, live_spec=spec,
                              env_ref=facts.env_ref if facts else None, policy_digest=policy)


class ClaudeMemberConnector:
    def __init__(self, app, *, supervisor_for=member_supervisor, observe=None):
        self.app = app
        self.desired = app.desired_state
        self.supervisor_for = supervisor_for
        self.observe = observe
        self._processes = set()
        self._guard = Lock()
        self._closed = False

    def automatic_restore_allowed(self, spec):
        if spec.headless or spec.harness != 'claude':
            return True
        try:
            row = _row(self.desired.load(), spec)
        except Exception:
            return False
        return row is not None and row.status == 'running'

    def __call__(self, spec, channel, launch, gateway):
        if channel is None:
            raise RuntimeError('Claude member terminal requires a worker channel')
        with self._guard:
            if self._closed:
                raise RuntimeError('Claude member connector is closed')
        app = self.app
        agent = app.agents.require(spec.name)
        key = MemberTerminalKey(agent.agent_id, spec.member, 'tui')
        state = self.desired.load()
        token = launch_resource_token(state, spec)
        if not token:
            raise RuntimeError('Member launch no longer owns its lifecycle resource')
        row = _row(state, spec)
        supervisor = self.supervisor_for(app)
        snapshot = supervisor.member_snapshot(key)
        if snapshot is None:
            supervisor.ensure_running()
            snapshot = supervisor.member_snapshot(key)
        decision = reconcile_snapshot(key, 'running', snapshot)
        if decision.action == 'defer':
            raise RuntimeError('Cannot verify the current member terminal')
        session_ref = spec.session_ref or (row.session_ref if row else None)
        prepared = None
        observed = None
        if decision.action == 'adopt':
            observed = next(item for item in snapshot if item.ref == decision.observed_ref)
            if not session_ref or not observed.launch_id or not observed.core_id:
                raise RuntimeError('Member terminal has no verified session or generation')
            launch_id = UUID(hex=observed.launch_id)
            directory = app.state_dir / f'claude-member-{launch_id.hex}'
            retained, _ = read_private_file(directory / 'session-ref', max_bytes=64)
            if retained.decode() != session_ref:
                raise RuntimeError('Live member terminal belongs to a different session')
        else:
            if decision.action == 'retain-stopped' and row is not None and row.status == 'running':
                self.desired.shelve_terminal_launch(row, token)
                raise RuntimeError('Member program ended and requires explicit resume')
            launch_id = uuid4()
            directory = app.state_dir / f'claude-member-{launch_id.hex}'
        endpoint = hc_core_socket_path(app.mobe_home).with_name('m-' + launch_id.hex[:20])
        native_ref = session_ref or channel.session_ref
        running_spec = replace(spec, session_ref=native_ref, status='running')
        if observed is None:
            command = spec.command or ()
            environment = dict(gateway if launch is None else launch.environment.for_exec())
            executable = command[0] if command else environment.get('MOBE_CLAUDE_EXECUTABLE')
            if not executable:
                resolved = spec.resolved_command(('claude',))
                executable = resolved[0]
            if len(command) > 1:
                raise ValueError('A Claude member terminal requires a pinned executable without command arguments')
            cwd = Path(spec.cwd or app._agent_session_domains.agent.resolve_workspace_path(spec.name))
            digest = _launch_digest(app, agent, spec, channel)
            plan = claude_plan(load_manifest(app.mobe_home))
            if any(server.get('env') for server in plan.mcp_servers.values()):
                raise ValueError('Interactive plugin MCP configuration cannot carry environment values')
            skills = directory / 'skills-plugin'
            plugins = (skills, *plan.plugin_dirs) if plan.skill_dirs else plan.plugin_dirs
            configs = (directory / 'plugins.json',) if plan.mcp_servers else ()
            prepared = prepare_claude_terminal(
                spec, agent_id=key.agent_id, actor=channel.actor, member=key.member,
                session_ref=native_ref, mode='resume' if session_ref else 'fresh',
                config_digest=digest, carrier_endpoint=endpoint, executable=Path(executable), cwd=cwd,
                mobe_home=channel.mobe_home, state_dir=channel.state_dir, launch_id=launch_id,
                allowed_tools=channel.allowed_tools, disallowed_tools=channel.disallowed_tools,
                plugin_dirs=plugins, plugin_mcp_configs=configs,
            )
            try:
                if plan.skill_dirs:
                    materialize_claude_skill_plugin(plan.skill_dirs, skills)
                if configs:
                    write_private_file_atomic(configs[0], json.dumps({'mcpServers': plan.mcp_servers}).encode(), exclusive=True)
                context = getattr(launch, 'runtime_context', None)
                custody = nullcontext() if context is None else app._agent_runtime_launch_custody(context)
                with custody:
                    terminal = supervisor.ensure_running_and_run_terminal(
                        prepared.argv, agent_id=key.agent_id, member=key.member, role=key.role,
                        spec_digest=digest, launch_id=launch_id, cwd=str(cwd), keep=True,
                        env={**environment, **prepared.environment},
                    )
            except BaseException:
                records = supervisor.member_snapshot(key)
                if records is not None and not any(r.launch_id == launch_id.hex for r in records):
                    prepared.cleanup()
                raise
            records = supervisor.member_snapshot(key)
            observed = next((r for r in records or () if r.ref == terminal.address and r.launch_id == launch_id.hex), None)
            if observed is None:
                raise RuntimeError('Member launch acknowledgement has no verified terminal generation')
        process = None
        try:
            if observed.evidence is not TerminalEvidence.LIVE:
                raise RuntimeError('Member program did not reach a live terminal')
            process = MemberProcess(self, supervisor, observed, running_spec, token, channel, directory, endpoint)
            process.bind_if_confirmed()
            with self._guard:
                if self._closed:
                    raise RuntimeError('Claude member connector is closed')
                self._processes.add(process)
            return process
        except BaseException:
            if process is not None:
                process.detach()
            if prepared is not None:
                supervisor.stop_member_terminal(observed)
                prepared.cleanup()
            raise

    def owns_peer(self, pid: int) -> bool:
        with self._guard:
            markers = {process.pid: process.binding.process_identity for process in self._processes}
        if not markers:
            return False
        visited = set()
        for _ in range(64):
            if pid is None or pid in visited:
                break
            if pid <= 1:
                return False
            if pid in markers:
                birth = process_birth_identity(pid)
                if birth is None:
                    break
                if birth == markers[pid]:
                    return True
            visited.add(pid)
            pid = process_parent_pid(pid)
        raise DaemonRequestError(ipc_errors.CALLER_NOT_AUTHORIZED, 'Cannot establish operator ancestry')

    def forget(self, process):
        with self._guard:
            self._processes.discard(process)

    def close(self):
        with self._guard:
            self._closed = True
            processes = tuple(self._processes)
        for process in processes:
            process.detach()
