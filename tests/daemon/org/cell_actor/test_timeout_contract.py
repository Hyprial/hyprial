"""Org actor wait failures at the daemon IPC response boundary."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace

import pytest

from mobe.core.app.composition.actors import ActorHostRegistry
from mobe.core.domain.cells.kinds.org.cell_actor import registry
from mobe.core.domain.cells.kinds.org.cell_actor.actor import ORG_CELL_ACTOR_GROUP, _RunCommand
from mobe.core.domain.cells.kinds.org.network import ipc
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.edge.api.ipc.router import _IpcDispatchMixin
from mobe.core.edge.api.ipc.server import _IpcServerMixin
from mobe.core.edge.api.request_catalog import METHOD_REGISTRY
from mobe.identity import InviteLink, bootstrap_yaml, default_bootstrap, encode_invite
from mobe.kernel import ActorCell, AdmissionResult


_TIMEOUT_SECONDS = 0.001
_ORG = "group-acme"
_REQUESTS = (
    ("org.create", {"org": _ORG}),
    ("org.repair", {"org": _ORG}),
    ("org.repair", {"apply": True}),
    ("org.invite", {"org": _ORG, "user": "user:bob@example.test"}),
    ("org.execute", {}),
    ("org.join", {}),
    ("org.leave", {"org": _ORG}),
    ("org.remove", {"org": _ORG, "user": "user:bob@example.test"}),
    ("org.delete", {"org": _ORG}),
    ("org.network", {"org": _ORG}),
)


def _join_link() -> str:
    workflow = bootstrap_yaml(default_bootstrap())
    expires = datetime.now(UTC) + timedelta(hours=1)
    inviter = 'bob'
    address = 'tcp://192.0.2.1:7447#psk'
    space_id = f'space-{_ORG}'
    return encode_invite(InviteLink(
        org=_ORG,
        space_id=space_id,
        acl_space_id=f'{space_id}-acl',
        inviter=inviter,
        inviter_device='node-b',
        inviter_address=address,
        token='t' * 32,
        workflow_yaml=workflow,
        workflow_sha256=hashlib.sha256(workflow.encode()).hexdigest(),
        expires_at=expires.isoformat(),
        tailnet={
            'version': 2,
            'tailnetId': space_id,
            'inviteId': 'fixture-invite',
            'owner': 'alice',
            'token': 't' * 43,
            'expiresAtMs': int(expires.timestamp() * 1000),
            'authority': {
                'owner': inviter,
                'deviceId': 'node-b',
                'masterPublic': 'nodekey:' + 'a' * 64,
                'serverPublic': 'nodekey:' + 'b' * 64,
                'address': address,
                'controlPort': 7448,
            },
        },
    ))


class _App(_IpcServerMixin, _IpcDispatchMixin):
    _inbox = _harnesses = _presence = object()
    _ipc_request_owner = None
    _ipc_stats = SimpleNamespace(enabled=False)

    def __init__(self, home, hosts):
        self.mobe_home = home
        self._restore_done = Event()
        self._restore_done.set()
        self._actor_hosts = hosts

    def _log(self, *args, **kwargs):
        pass

    def request(self, method, params):
        return self._response(json.dumps({
            "version": 1, "id": "org-actor", "method": method, "params": params,
        }).encode())


@pytest.fixture
def org_ipc(tmp_path, monkeypatch):
    hosts = ActorHostRegistry()
    app = _App(tmp_path, hosts)

    def settle(*args, **kwargs):
        return {"org": _ORG}

    service = SimpleNamespace(
        _home=tmp_path,
        create=settle,
        repair=settle,
        invite=settle,
        execute=settle,
        join=settle,
        leave=settle,
        remove=settle,
        delete=settle,
        network=settle,
        list=lambda: {"orgs": []},
        repair_candidates=lambda: [{"org": _ORG, "repairable": True}],
    )
    monkeypatch.setattr(ipc, "_request_service", lambda _app: service)
    host = hosts.host_for(ORG_CELL_ACTOR_GROUP)
    try:
        actor = ipc._org_actors(app).for_org(_ORG)
        cell = actor._cell
        tell = ActorCell.tell
        commands = []

        def record_admission(target, command):
            admission = tell(target, command)
            if target is cell and admission is AdmissionResult.ACCEPTED:
                commands.append(command)
            return admission

        monkeypatch.setattr(ActorCell, "tell", record_admission)
        monkeypatch.setattr(actor, "_call_timeout_s", 5.0)
        yield app, actor, commands
    finally:
        try:
            registry.close_org_cell_actors(app)
            assert host.find(ORG_CELL_ACTOR_GROUP, _ORG) is None
        finally:
            assert hosts.shutdown()


@pytest.mark.parametrize("method,params", _REQUESTS)
def test_actor_timeout_survives_ipc_rendering(org_ipc, monkeypatch, method, params):
    app, actor, commands = org_ipc
    monkeypatch.setattr(actor, "_call_timeout_s", _TIMEOUT_SECONDS)
    if method in {"org.execute", "org.join"}:
        params = {"link": _join_link()}

    entered, release = Event(), Event()

    def hold_mailbox():
        entered.set()
        assert release.wait(10)

    host = app._actor_hosts.host_for(ORG_CELL_ACTOR_GROUP)
    mailbox = host.find(ORG_CELL_ACTOR_GROUP, _ORG)
    blocker = _RunCommand(hold_mailbox)
    try:
        assert mailbox.tell(blocker) is AdmissionResult.ACCEPTED
        assert entered.wait(5)
        response = app.request(method, params)

        assert len(commands) == 1
        assert "result" not in response
        assert response["error"]["code"] == "ORG_ACTOR_TIMEOUT"
        assert response["error"]["data"] == {"timeoutSeconds": _TIMEOUT_SECONDS}
        assert "outcome is unknown" in response["error"]["message"]
        assert _ORG not in response["error"]["message"]
        snapshot = mailbox.snapshot()
        assert (snapshot.queued, snapshot.in_flight) == (1, 1)
        assert not commands[0].done.is_set()
    finally:
        release.set()

    assert commands[0].done.wait(5)
    assert blocker.done.is_set() and blocker.error is None
    assert commands[0].error is None
    assert commands[0].outcome == {"org": _ORG}


def test_only_org_methods_that_dispatch_the_actor_declare_its_timeout():
    methods = {
        spec.name for spec in METHOD_REGISTRY.specs
        if any(error.code == "ORG_ACTOR_TIMEOUT" for error in spec.errors)
    }
    assert methods == {method for method, _params in _REQUESTS}


def test_other_actor_errors_still_fail_closed(org_ipc, monkeypatch):
    app, _, commands = org_ipc

    def join(link):
        raise OrgNetworkError("ORG_UNDECLARED_TEST_FAILURE", "private details", {"link": link})

    monkeypatch.setattr(ipc._request_service(app), "join", join)

    response = app.request("org.join", {"link": _join_link()})

    assert len(commands) == 1
    assert response["error"] == {
        "code": "DAEMON_ERROR",
        "message": "org.join handler raised an undeclared error code",
    }
