"""Org actor wait failures at the daemon IPC response boundary."""

import json
from functools import partial
from threading import Event
from types import SimpleNamespace

import pytest

from mobe.core.domain.cells.kinds.org.cell_actor import OrgCellActor, registry
from mobe.core.domain.cells.kinds.org.network import ipc
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.edge.api.ipc.router import _IpcDispatchMixin
from mobe.core.edge.api.ipc.server import _IpcServerMixin
from mobe.core.edge.api.request_catalog import METHOD_REGISTRY
from mobe.kernel import AdmissionResult
from tests.daemon.org_membership.invites.test_selection import _invite


_TIMEOUT_SECONDS = 0.001
_ORG = "group-acme"
_REQUESTS = (
    ("org.create", {"org": _ORG}),
    ("org.repair", {"org": _ORG}),
    ("org.repair", {"apply": True}),
    ("org.invite", {"org": _ORG, "user": "user:bob@example.test"}),
    ("org.execute", {}),
    ("org.join", {}),
    ("org.invites.accept", {}),
    ("org.leave", {"org": _ORG}),
    ("org.remove", {"org": _ORG, "user": "user:bob@example.test"}),
    ("org.delete", {"org": _ORG}),
    ("org.network", {"org": _ORG}),
)


class _App(_IpcServerMixin, _IpcDispatchMixin):
    _inbox = _harnesses = _presence = object()
    _ipc_request_owner = None
    _ipc_stats = SimpleNamespace(enabled=False)

    def __init__(self, home, host):
        self.mobe_home = home
        self._restore_done = Event()
        self._restore_done.set()
        self._actor_hosts = SimpleNamespace(host_for=lambda group: host)

    def _log(self, *args, **kwargs):
        pass

    def request(self, method, params):
        return self._response(json.dumps({
            "version": 1, "id": "org-actor", "method": method, "params": params,
        }).encode())


class _Mailbox:
    def __init__(self):
        self.commands = []
        self.reply = False

    def spawn(self, spec):
        self.receive = spec.handler_factory()
        return self

    def tell(self, command):
        self.commands.append(command)
        if self.reply:
            self.receive(command)
        return AdmissionResult.ACCEPTED

    def stop(self, *, timeout):
        return True


@pytest.fixture
def org_ipc(tmp_path, monkeypatch):
    mailbox = _Mailbox()
    app = _App(tmp_path, mailbox)

    def join(link):
        raise OrgNetworkError("ORG_UNDECLARED_TEST_FAILURE", "private details", {"link": link})

    service = SimpleNamespace(
        _home=tmp_path,
        join=join,
        list=lambda: {"orgs": []},
        repair_candidates=lambda: [{"org": _ORG, "repairable": True}],
    )
    monkeypatch.setattr(ipc, "_request_service", lambda _app: service)
    monkeypatch.setattr(registry, "OrgCellActor", partial(OrgCellActor, call_timeout_s=_TIMEOUT_SECONDS))
    yield app, mailbox
    registry.close_org_cell_actors(app)


@pytest.mark.parametrize("method,params", _REQUESTS)
def test_actor_timeout_survives_ipc_rendering(org_ipc, method, params):
    app, mailbox = org_ipc
    if method in {"org.execute", "org.join", "org.invites.accept"}:
        _, invite = _invite(_ORG)
        params = {"link": invite["link"]}
        if method == "org.invites.accept":
            params["inviteId"] = invite["id"]

    response = app.request(method, params)

    assert len(mailbox.commands) == 1
    assert "result" not in response
    assert response["error"]["code"] == "ORG_ACTOR_TIMEOUT"
    assert response["error"]["data"] == {"timeoutSeconds": _TIMEOUT_SECONDS}
    assert "outcome is unknown" in response["error"]["message"]
    assert _ORG not in response["error"]["message"]


def test_only_org_methods_that_dispatch_the_actor_declare_its_timeout():
    methods = {
        spec.name for spec in METHOD_REGISTRY.specs
        if any(error.code == "ORG_ACTOR_TIMEOUT" for error in spec.errors)
    }
    assert methods == {method for method, _params in _REQUESTS}


def test_other_actor_errors_still_fail_closed(org_ipc):
    app, mailbox = org_ipc
    mailbox.reply = True
    _, invite = _invite(_ORG)

    response = app.request("org.join", {"link": invite["link"]})

    assert len(mailbox.commands) == 1
    assert response["error"] == {
        "code": "DAEMON_ERROR",
        "message": "org.join handler raised an undeclared error code",
    }
