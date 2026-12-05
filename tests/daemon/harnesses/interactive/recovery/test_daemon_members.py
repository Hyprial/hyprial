"""Daemon restore and attach use the private host and the current durable member."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from mobe.core.app.application import DaemonApplication
from mobe.core.app.composition.cells.reconcile import AppMemberEffectPort
from mobe.core.app.terminals.client.rpc import HcClient
from mobe.core.app.terminals.supervisor.naming import member_terminal_name, member_terminal_labels
from mobe.kernel import HarnessLaunchSpec, hc_core_socket_path, DaemonRequestError
from tests.daemon.application.restore.test_daemon_harness_recovery import _application, _RecordingHarnesses
from tests.daemon.terminals.fake_hc.server import FakeHcServer


@pytest.fixture
def member(tmp_path_factory, own_daemon_application, monkeypatch):
    app = own_daemon_application(_application(tmp_path_factory.mktemp("hc")))
    row = HarnessLaunchSpec("claude", "writer", False, member="editor", session_ref=uuid4().hex)
    app.desired_state.upsert_harness(row)
    agent = SimpleNamespace(agent_id="local-agent", actor="writer")
    monkeypatch.setattr(app.agents, "get", lambda name: agent if name == "writer" else None)
    monkeypatch.setattr(app, "_classify_restore_specs", lambda specs: specs)
    app._harnesses = _RecordingHarnesses()
    endpoint = hc_core_socket_path(app.mobe_home)
    parts = agent.agent_id, row.member, "tui"
    with FakeHcServer(endpoint) as server:
        def launch():
            labels = member_terminal_labels(*parts, "config")
            labels["mobe.launch_id"] = uuid4().hex
            return HcClient(endpoint).terminal_run(["claude"], labels=labels, name=member_terminal_name(*parts))
        yield app, row, launch, server


def test_supervisor_keeps_live_terminal_while_launch_receipt_is_pending(member):
    from mobe.core.app.terminals.members import member_supervisor
    from mobe.core.runtime.harness.runtime.ports import EnsureHarnessCommand, HarnessLaunchProjection
    from tests.daemon.lifecycle.lifecycle.ports.support import _request

    app, row, launch, _ = member
    app.desired_state.remove_harness(row.harness, row.name, row.member)
    request = _request("pending", 0, EnsureHarnessCommand("start", HarnessLaunchProjection(
        row.harness, row.name, False, member=row.member)))
    app.desired_state.apply_harness_lifecycle(request)
    terminal = launch()
    member_supervisor(app).ensure_running()
    assert HcClient(hc_core_socket_path(app.mobe_home)).terminal_get(terminal.address).state == "live"


def test_daemon_shelves_ended_terminal_before_harness_restore(member):
    app, row, launch, server = member
    server.finish_terminal(launch().address, exit_code=0, reason="exited")
    app._restore_harnesses()
    assert app._harnesses.calls == 0
    (retained,) = app.desired_state.load().harnesses
    assert (retained.status, retained.session_ref) == ("stopped", row.session_ref)
    assert not HcClient(hc_core_socket_path(app.mobe_home)).terminal_list(all=True)


def test_daemon_defers_if_terminal_snapshot_unavailable(member):
    app, row, _, server = member
    server.close()
    app._restore_harnesses()
    assert app._harnesses.calls == 0
    assert app.desired_state.load().harnesses == (row,)


def test_cell_compares_the_configuration_used_by_the_live_terminal(member):
    app, row, launch, _ = member
    launch()
    intent = SimpleNamespace(agent_id="local-agent", fence=SimpleNamespace(member=row.member))
    desired = SimpleNamespace(env_ref=None, launch_member_name=row.member)
    effect = SimpleNamespace(_app=app)
    assert AppMemberEffectPort._digest_of(effect, intent, desired, row, None) == "config"


def test_member_process_cannot_query_or_open_an_operator_viewer(member):
    app, row, launch, _ = member
    launch()
    params = {"name": row.name, "member": row.member}
    ref = app._ipc_agent_tui_attach(params)["terminal"]
    app._claude_member_connector = SimpleNamespace(owns_peer=lambda pid: pid == 27, close=lambda: None)
    app._ipc_peer.pid = 27
    with pytest.raises(DaemonRequestError, match="operator"):
        app._ipc_agent_tui_attach(params)
    with pytest.raises(DaemonRequestError, match="operator"):
        app._start_operator_tty_attach(params, ref, -1, 27)


def test_attach_ref_does_not_rebind_to_replacement(member):
    app, row, launch, server = member
    params = {"name": row.name, "member": row.member}
    first = launch()
    result = app._ipc_agent_tui_attach(params)
    assert result["state"] == "attach" and result["terminal"] != first.address
    assert app._ipc_agent_tui_attach(params) == result
    server.finish_terminal(first.address, exit_code=0, reason="exited")
    assert app._ipc_agent_tui_attach(params) == {"state": "ended"}
    launch()
    assert app._ipc_agent_tui_attach(params)["terminal"] != result["terminal"]
    with pytest.raises(DaemonRequestError):
        DaemonApplication._start_operator_tty_attach(app, params, result["terminal"], -1, 1)
