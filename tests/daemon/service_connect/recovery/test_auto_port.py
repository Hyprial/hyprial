from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore, ServiceGrantOrigin
from mobe.core.edge.services.service_connect import ServiceConnectError, ServiceManager
from mobe.core.edge.services.service_connect.derived import DerivedEntry
from mobe.core.edge.services.service_connect.models import CatalogEntry, ProtectedDevice
from mobe.kernel import create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler

NAME = "edge"
FIRST = ServiceGrantOrigin("group-sample", "sample-grantor", "sg.first")
SECOND = ServiceGrantOrigin("group-sample", "sample-grantor", "sg.second")
PORT = 18081


def _intent(origin, port):
    return {"name": NAME, "grantOrigin": origin.to_json(), "localPort": port}


def _binding(origin, port, device="device-a"):
    return {"grantOrigin": origin.to_json(), "localPort": port, "deviceId": device, "generation": 7}


class _Source:
    origin: ServiceGrantOrigin | None = FIRST

    def refresh(self):
        pass

    def catalog_entries(self):
        if self.origin is None:
            return (), frozenset(), frozenset(), frozenset()
        device = "device-a" if self.origin == FIRST else "device-b"
        entry = CatalogEntry(NAME, device, 8447, "tcp", None, None, (), "none", "sample")
        return (DerivedEntry(NAME, "edge-alias", entry, self.origin),), frozenset(), frozenset(), frozenset()

    def devices(self):
        return tuple(ProtectedDevice(device, "", "", 7, (8447,), True) for device in ("device-a", "device-b"))

    def contested(self, devices):
        assert not devices

    def unresolved(self, origins):
        assert not origins


class _Recovery:
    def __init__(self, home, host, record_property):
        home.mkdir(mode=0o700)
        self.state = DesiredStateStore(home / "desired.json")
        self.source = _Source()
        self.controller = FakeController(assigned_port=PORT)
        self.record_property = record_property
        self.manager = ServiceManager(
            orgfs=None, state=self.state, persistence_late_result=None,
            controller_factory=lambda: self.controller, access_path=home / "access.json",
            scheduler=ManualScheduler(), actor_host=host, derived_source=self.source,
        )

    def observe(self, phase):
        with self.state.state_db.read() as db:
            records = db.execute(
                "SELECT c.name, c.local_port, o.grant_origin_json FROM service_connections c "
                "LEFT JOIN service_connection_origins o ON c.name = o.name ORDER BY c.name"
            ).fetchall()
        sqlite = [{"name": name, "localPort": port, "grantOrigin": json.loads(origin)} for name, port, origin in records]
        desired = [intent.to_json() for intent in self.manager._desired.values()]
        bound = self.manager._bindings.get(NAME)
        binding = None if bound is None else {
            "grantOrigin": bound.grant_origin.to_json(), "localPort": bound.local_port,
            "deviceId": bound.device_id, "generation": bound.record_generation,
        }
        actual = self.controller.services.get(NAME)
        row = self.manager._rows.get(NAME)
        calls = [[kind, value[0], value[1], value[-1]] if kind == "map" else [kind, value]
                 for kind, value in self.controller.calls]
        result = {
            "phase": phase, "sqlite": sqlite, "desired": desired, "binding": binding,
            "controllerPort": None if actual is None else actual["localPort"],
            "row": None if row is None else [row["state"], row["localPort"], row["errorCode"]],
            "calls": calls,
        }
        self.record_property("auto_port_observation", json.dumps(result, sort_keys=True))
        self.controller.calls.clear()
        return result

    def fail_first_map(self):
        self.controller.fail_map = RuntimeError("synthetic temporary map failure")
        with pytest.raises(ServiceConnectError) as raised:
            self.manager.handle("service.connect", {"name": NAME})
        assert raised.value.code == "SERVICE_UNAVAILABLE"
        self.controller.fail_map = None
        seen = self.observe("initial connect map fails")
        assert seen["sqlite"] == seen["desired"] == [_intent(FIRST, 0)]
        assert seen["binding"] is seen["controllerPort"] is None
        assert seen["calls"] == [["map", NAME, "device-a", 0]]


@pytest.fixture
def recovery(tmp_path, record_property, monkeypatch):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    host = create_actor_host()
    world = _Recovery(tmp_path / "home", host, record_property)
    try:
        yield world
    finally:
        assert world.manager.close(2.0)
        assert host.shutdown()


def test_reconcile_persists_assigned_port_and_stabilizes(recovery):
    recovery.fail_first_map()
    recovery.manager.reconcile()
    restored = recovery.observe("first successful recovery")
    recovery.controller.assigned_port = PORT + 1
    recovery.manager.reconcile()
    stable = recovery.observe("second recovery cycle")

    assert restored["calls"] == [["map", NAME, "device-a", 0]]
    assert stable["calls"] == []
    for observed in (restored, stable):
        assert observed["sqlite"] == observed["desired"] == [_intent(FIRST, PORT)]
        assert observed["binding"] == _binding(FIRST, PORT)
        assert observed["controllerPort"] == PORT and observed["row"] == ["listening", PORT, None]


def test_withdrawal_unmaps_once_and_never_recreates_old_listener(recovery):
    recovery.fail_first_map()
    recovery.manager.reconcile()
    restored = recovery.observe("binding before withdrawal")
    recovery.source.origin = None
    recovery.manager.reconcile()
    withdrawn = recovery.observe("grant withdrawn")
    recovery.source.origin = FIRST
    recovery.manager.reconcile()
    stable = recovery.observe("same grant offered again without intent")

    assert restored["binding"] == _binding(FIRST, PORT)
    assert withdrawn["calls"] == [["unmap", NAME]] and stable["calls"] == []
    for observed in (withdrawn, stable):
        assert observed["sqlite"] == observed["desired"] == []
        assert observed["binding"] is observed["controllerPort"] is None


def test_replaced_intent_cannot_resurrect_old_origin(recovery, monkeypatch):
    recovery.fail_first_map()
    read_catalog = recovery.manager._read_catalog
    captured, resume = Event(), Event()

    def pause_first_catalog(access):
        snapshot = read_catalog(access)
        if not captured.is_set():
            assert snapshot.grant_origins[NAME] == FIRST
            captured.set()
            assert resume.wait(5.0)
        return snapshot

    monkeypatch.setattr(recovery.manager, "_read_catalog", pause_first_catalog)
    with ThreadPoolExecutor(max_workers=1) as pool:
        stale = pool.submit(recovery.manager.reconcile)
        try:
            assert captured.wait(5.0)
            recovery.source.origin = SECOND
            recovery.controller.assigned_port = PORT + 1
            recovery.manager.handle("service.connect", {"name": NAME})
            replacement = recovery.observe("explicit replacement while old catalog is held")
        finally:
            resume.set()
        stale.result(timeout=5.0)
    resumed = recovery.observe("old reconcile resumes")
    recovery.manager.reconcile()
    stable = recovery.observe("replacement remains current")

    assert replacement["calls"] == [["map", NAME, "device-b", 0]]
    assert resumed["calls"] == stable["calls"] == []
    for observed in (replacement, resumed, stable):
        assert observed["sqlite"] == observed["desired"] == [_intent(SECOND, PORT + 1)]
        assert observed["binding"] == _binding(SECOND, PORT + 1, "device-b")
        assert observed["controllerPort"] == PORT + 1


def test_reconcile_compensates_a_failed_sqlite_port_commit(recovery):
    recovery.fail_first_map()
    with recovery.state.state_db.transaction() as db:
        db.execute(
            "CREATE TRIGGER reject_assigned_port BEFORE INSERT ON service_connections "
            "WHEN NEW.local_port > 0 BEGIN SELECT RAISE(ABORT, 'synthetic port commit failure'); END"
        )
    recovery.manager.reconcile()
    failed = recovery.observe("sqlite rejects assigned port")
    with recovery.state.state_db.transaction() as db:
        db.execute("DROP TRIGGER reject_assigned_port")
    recovery.manager.reconcile()
    retried = recovery.observe("sqlite writable again")
    recovery.manager.reconcile()
    stable = recovery.observe("unchanged after retry")

    assert failed["calls"] == [["map", NAME, "device-a", 0], ["unmap", NAME]]
    assert failed["sqlite"] == failed["desired"] == [_intent(FIRST, 0)]
    assert failed["binding"] is failed["controllerPort"] is None
    assert failed["row"] == ["failed", None, "SERVICE_UNAVAILABLE"]
    assert retried["calls"] == [["map", NAME, "device-a", 0]] and stable["calls"] == []
    for observed in (retried, stable):
        assert observed["sqlite"] == observed["desired"] == [_intent(FIRST, PORT)]
        assert observed["binding"] == _binding(FIRST, PORT)
        assert observed["controllerPort"] == PORT
