"""Exercise the private socket from enumeration through the runtime decision."""

import pytest

from mobe.core.app.terminals.acquisition.lock import load_bundled_hc_lock
from mobe.core.app.terminals.client.rpc import HcClient
from mobe.core.app.terminals.supervisor.naming import member_terminal_labels, member_terminal_name
from mobe.core.app.terminals.supervisor.supervisor import PrivateCoreSupervisor
from mobe.core.runtime.harness.terminal.recovery import MemberTerminalKey, RestoreDecision, reconcile_snapshot
from mobe.kernel import hc_core_socket_path
from tests.daemon.terminals.fake_hc.server import FakeHcServer


KEY = MemberTerminalKey("agent-a", "editor", "tui")
DIGEST = "current-spec"


@pytest.fixture
def host(tmp_path_factory):
    home = tmp_path_factory.mktemp("hc")
    supervisor = PrivateCoreSupervisor(home, lock=load_bundled_hc_lock(), source_env={})
    endpoint = hc_core_socket_path(home)
    try:
        with FakeHcServer(endpoint) as server:
            yield supervisor, HcClient(endpoint), server
    finally:
        supervisor.close_for_daemon_shutdown()


def launch(client, *, key=KEY, name=None, digest=DIGEST):
    parts = (key.agent_id, key.member, key.role)
    return client.terminal_run(["claude"], name=name or member_terminal_name(*parts),
                               labels=member_terminal_labels(*parts, digest))


def decision(host):
    return reconcile_snapshot(KEY, "running", host.member_snapshot(KEY))


@pytest.mark.parametrize(("reason", "expected"), [
    ("exited", "retain-stopped"), ("signaled", "retain-stopped"), ("killed", "retain-stopped"),
    ("server_stop", "relaunch"), ("holder_lost", "relaunch"), ("host_shutdown", "relaunch"),
    ("stopped_by_restart", "relaunch"), ("spawn_pending", "defer"), ("future", "defer"),
])
def test_finished_member_uses_reason(host, reason, expected):
    supervisor, client, server = host
    record = launch(client)
    server.finish_terminal(record.address, exit_code=1, reason=reason)
    target = None if expected == "defer" else record.address
    assert decision(supervisor) == RestoreDecision(expected, target)


def test_ignores_sibling_and_adopts_one_live_replacement(host):
    supervisor, client, server = host
    launch(client, key=MemberTerminalKey(KEY.agent_id, "writer", KEY.role))
    assert decision(supervisor) == RestoreDecision("relaunch")
    old = launch(client)
    server.finish_terminal(old.address, exit_code=0, reason="exited")
    live = launch(client)
    assert decision(supervisor) == RestoreDecision("adopt", live.address)


def test_config_drift_preserves_member_ownership_and_observed_digest(host):
    supervisor, client, _ = host
    live = launch(client, digest="previous-config")
    assert decision(supervisor) == RestoreDecision("adopt", live.address)
    (observed,) = supervisor.member_snapshot(KEY)
    assert observed.spec_digest == "previous-config"


@pytest.mark.parametrize("mismatch", ["name", "labels"])
def test_conflicting_member_identity_defers(host, mismatch):
    supervisor, client, _ = host
    target_name = member_terminal_name(KEY.agent_id, KEY.member, KEY.role)
    if mismatch == "name":
        launch(client, name="another-name")
    else:
        client.terminal_run(["claude"], name=target_name)
    assert decision(supervisor) == RestoreDecision("defer")


def test_unreachable_host_defers_without_starting_it(host):
    supervisor, _, server = host
    server.close()
    assert decision(supervisor) == RestoreDecision("defer")
