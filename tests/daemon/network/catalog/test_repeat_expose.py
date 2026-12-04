from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from mobe.core.edge.services.forwarding import ExposureStore, ForwardingSidecarError
from mobe.core.edge.services.forwarding.supervisor import ForwardingSidecarSupervisor
from mobe.core.edge.api.ipc.router import _IpcDispatchMixin
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.service_grants import ipc as grant_ipc
from mobe.core.domain.cells.service_grants import service as grant_service
from mobe.core.domain.cells.service_grants.enforcement.enforcer import (
    DEFAULT_INTERVAL_SECONDS,
    ServiceAdmissionEnforcer,
)
from mobe.core.domain.cells.service_grants.enforcement.wiring import mark_stale
from mobe.identity import directory_device_path
from mobe.kernel import AdmissionResult, DaemonRequestError
from tests.daemon.service_connect.support import ManualScheduler
from tests.daemon.service_grants.enforcement._support import ALICE_NODE, BOB_NODE, ORG, PORT, peer_key
from tests.daemon.service_grants.enforcement.test_derive_admission import NOW_MS, _roster, _row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade
from tests.daemon.service_grants.test_service_grants_core import _device

EXPOSURE = {"port": PORT, "target": "tcp:127.0.0.1:9443", "proxyProtocol": "none"}
GRANT_ID = "sg." + "a" * 26
RECIPIENT_KEY = peer_key(BOB_NODE, ALICE_NODE)


class _Directory(_GrantDocumentFacade):
    def listdir(self, space_id, node, *, recursive=False):
        if not recursive:
            return super().listdir(space_id, node)
        prefix = self.stat(space_id, node).path + "/"
        return tuple(
            self._info(space_id, entry)
            for path, entry in self._nodes[space_id].items()
            if path.startswith(prefix)
        )

    def document_authors(self, space_id, node):
        path = self.stat(space_id, node).path
        if path == directory_device_path(BOB_NODE.owner, BOB_NODE.device_id):
            return (f"user:{BOB_NODE.owner}",)
        return super().document_authors(space_id, node)

    def members(self, space_id):
        return tuple(SimpleNamespace(user=f"user:{device.owner}") for device in (ALICE_NODE, BOB_NODE))


class _Controller:
    server_public = ALICE_NODE.server_public

    def __init__(self):
        self.calls = []
        self.live = {}
        self.reject_next = False

    def expose(self, exposure, *, admission, keys=()):
        assert exposure == EXPOSURE
        labels = ["A" if key == RECIPIENT_KEY else "unexpected" for key in keys]
        state = {"admission": admission, "keys": labels}
        self.calls.append({"method": "expose", "exposure": dict(exposure), **state})
        if self.reject_next:
            self.reject_next = False
            raise ForwardingSidecarError("synthetic replay rejection")
        self.live[exposure["port"]] = state
        return dict(exposure)

    def unexpose(self, port):
        self.calls.append({"method": "unexpose", "port": port})
        self.live.pop(port, None)

    def close(self):
        self.calls.append({"method": "close"})
        self.live.clear()


class _Host(_IpcDispatchMixin):
    def __init__(self, home, controller):
        self.mobe_home = home
        self.owner = f"user:{ALICE_NODE.owner}"
        self._restore_done = threading.Event()
        self._restore_done.set()
        self._inbox = self._harnesses = self._presence = object()
        self._exposure_store = ExposureStore(home / "exposures.json")
        self.events = []
        self._forwarding_supervisor = ForwardingSidecarSupervisor(
            {}, event_log=self._log, controller_factory=lambda _env, _exit: controller,
            scheduler=ManualScheduler(), desired_exposures=self._exposure_store.list, slots=lambda: (),
        )
        self.notifications = []
        self._service_admission_cadence = SimpleNamespace(submit=lambda _now: AdmissionResult.ACCEPTED)

    def _start_forwarding_supervisor(self):
        self._forwarding_supervisor.ensure_started()

    def _require_orgfs_runtime(self):
        return self._orgfs_runtime

    def _service_admission_changed(self, method):
        self.notifications.append(method)
        assert mark_stale(self) is None

    def _log(self, *args, **fields):
        self.events.append((args, fields))


@pytest.fixture
def forwarding(tmp_path):
    controller = _Controller()
    host = _Host(tmp_path, controller)
    try:
        yield host, controller
    finally:
        host._forwarding_supervisor.close()


def test_repeat_expose_preserves_admission_through_recalculation_and_revoke(
    forwarding, monkeypatch, record_property,
):
    host, controller = forwarding
    fs = _Directory(owner=host.owner)
    fs.create_space(ORG, space_id="space-group-acme")
    host._orgfs_runtime = SimpleNamespace(facade=fs)
    store = OrgFsDirectoryStore(fs)
    store.ensure_org_directory_roots(ORG)
    store.put_org_meta(ORG, {"state": "active"})
    for device in (ALICE_NODE, BOB_NODE):
        store.put_device(ORG, _device(device.device_id, device.owner))
    monkeypatch.setattr(grant_ipc, "read_device_record", lambda _home: SimpleNamespace(device_id=ALICE_NODE.device_id))
    monkeypatch.setattr(grant_service, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(grant_service, "generate_grant_id", lambda: GRANT_ID)
    clock = [0.0]
    reads = []

    def read_roster():
        reads.append(clock[0])
        return _roster(_row(BOB_NODE))

    enforcer = ServiceAdmissionEnforcer(
        supervisor=host._forwarding_supervisor, exposure_store=host._exposure_store,
        grants_service=lambda: grant_ipc.build_service(host), store=store, fs=fs,
        home=host.mobe_home, owner=ALICE_NODE.owner, device_id=ALICE_NODE.device_id,
        roster_reader=read_roster, now_ms=lambda: NOW_MS, clock=lambda: clock[0],
    )
    host._service_admission_enforcer = enforcer
    observations = []
    position = 0

    def observe(phase):
        nonlocal position
        observation = {
            "phase": phase,
            "calls": controller.calls[position:],
            "live": controller.live.get(PORT),
            "rosterReads": len(reads),
        }
        position = len(controller.calls)
        observations.append(observation)
        record_property("admission_observation", json.dumps(observation, sort_keys=True))

    assert host.handle("network.expose", EXPOSURE) == {"exposure": EXPOSURE}
    observe("new-exposure")
    target = f"{BOB_NODE.owner}/{BOB_NODE.device_id}"
    created = host.handle("service.grant", {"org": ORG, "port": PORT, "device": target})
    assert created["grant"]["grantId"] == GRANT_ID
    assert store.read_service_grant(ORG, ALICE_NODE.owner, GRANT_ID)["revokedAtMs"] is None
    enforcer.tick()
    observe("granted")
    assert controller.live[PORT] == {"admission": "keys", "keys": ["A"]}

    assert host.handle("network.expose", EXPOSURE) == {"exposure": EXPOSURE}
    assert host.handle("network.exposures", {})["exposures"] == [EXPOSURE]
    observe("repeat-returned")
    clock[0] += DEFAULT_INTERVAL_SECONDS
    enforcer.tick()
    observe("next-cadence")

    revocation = host.handle("service.revoke", {"org": ORG, "grantId": GRANT_ID})
    assert revocation == {"grantId": GRANT_ID, "revoked": True}
    assert store.read_service_grant(ORG, ALICE_NODE.owner, GRANT_ID)["revokedAtMs"] == NOW_MS
    assert host.notifications[-1] == "service.revoke"
    enforcer.tick()
    observe("revoked")

    assert [entry["rosterReads"] for entry in observations] == [0, 1, 1, 2, 3]
    empty_push = {"method": "expose", "exposure": EXPOSURE, "admission": "keys", "keys": []}
    assert [entry["calls"] for entry in observations] == [
        [empty_push], [{**empty_push, "keys": ["A"]}], [], [], [empty_push],
    ]
    assert [entry["live"] for entry in observations] == [
        {"admission": "keys", "keys": keys} for keys in ([], ["A"], ["A"], ["A"], [])
    ]


def test_repeat_expose_retries_rejected_replay_and_reports_conflict_and_unavailability(forwarding):
    host, controller = forwarding
    host._exposure_store.set(EXPOSURE)
    controller.reject_next = True
    host._start_forwarding_supervisor()
    assert len(controller.calls) == 1 and controller.live == {}
    assert any(args[1] == "network.exposure.rejected" for args, _fields in host.events)

    with pytest.raises(DaemonRequestError, match="unexpose it before changing the target") as conflict:
        host.handle("network.expose", {**EXPOSURE, "target": "tcp:127.0.0.1:9444"})
    assert conflict.value.code == "FORWARDING_UNAVAILABLE"
    assert len(controller.calls) == 1

    assert host.handle("network.expose", EXPOSURE) == {"exposure": EXPOSURE}
    assert len(controller.calls) == 2
    assert controller.live[PORT] == {"admission": "keys", "keys": []}

    host._forwarding_supervisor.close()
    with pytest.raises(DaemonRequestError, match="forwarding sidecar is not running") as unavailable:
        host.handle("network.expose", EXPOSURE)
    assert unavailable.value.code == "FORWARDING_UNAVAILABLE"
    assert controller.calls[-1] == {"method": "close"}
    assert host.handle("network.exposures", {})["exposures"] == [EXPOSURE]
