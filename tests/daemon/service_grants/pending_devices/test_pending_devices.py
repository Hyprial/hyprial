from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore, ServiceGrantOrigin
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError
from mobe.core.edge.services.service_connect import ServiceManager
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, keys
from mobe.identity import directory_device_path
from mobe.kernel import ORGFS_CONTENT_PENDING, create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler
from tests.daemon.service_grants.consumer.support import device_row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade, envelope_shape

ORG = "group-sample"
GRANTOR = "alice"
RECIPIENT = {"owner": "bob", "deviceId": "device-b"}
FIRST = "sg." + "a" * 26
SECOND = "sg." + "c" * 26
FIRST_PATH = directory_device_path(GRANTOR, "device-a")
EXPIRES = 300
WITHDRAWN = "service.grant.withdrawn"
REJECTED = "service.grant.rejected"


def _grant(grant_id, device_id, name, port, expires=None, note=None):
    credential = envelope_shape(grant_id)
    credential["header"].update(
        org=ORG,
        service={"owner": GRANTOR, "deviceId": device_id, "port": port},
        recipient=RECIPIENT,
    )
    return {
        "schemaVersion": 1, "grantId": grant_id,
        "service": {"deviceId": device_id, "port": port, "name": name, "protocol": "tcp", "note": note},
        "recipient": RECIPIENT, "grantedAtMs": 1, "expiresAtMs": expires,
        "revokedAtMs": None, "credential": credential,
    }


class _Directory(_GrantDocumentFacade):
    def __init__(self):
        super().__init__(owner=f"user:{GRANTOR}")
        self.pending = set()
        self.reads = []

    def listdir(self, space_id, node, *, recursive=False):
        if not recursive:
            return super().listdir(space_id, node)
        prefix = self.stat(space_id, node).path + "/"
        return tuple(
            self._info(space_id, entry)
            for path, entry in self._nodes[space_id].items()
            if path.startswith(prefix)
        )

    def _info(self, space_id, entry):
        info = super()._info(space_id, entry)
        if entry.kind == "doc":
            return replace(info, content_state="pending" if entry.path in self.pending else "arrived")
        return info

    def members(self, space_id):
        assert space_id in self._spaces
        return (SimpleNamespace(user="user:bob"),)

    def read_text(self, space_id, node):
        path = self.stat(space_id, node).path
        self.reads.append(path)
        if path in self.pending:
            raise OrgFsError(ORGFS_CONTENT_PENDING, {"path": path})
        return super().read_text(space_id, node)

    def forget(self, space_id, path):
        entry = self._nodes[space_id].pop(path)
        self._content.pop((space_id, entry.node_id))
        self.pending.discard(path)


def _labels(records):
    return sorted("first" if origin.grant_id == FIRST else "second" for origin in records)


class _World:
    def __init__(self, tmp_path, actor_host):
        self.home = tmp_path / "home"
        self.home.mkdir(mode=0o700)
        self.fs = _Directory()
        self.space = self.fs.create_space(ORG, space_id="sample-space").space_id
        self.directory = OrgFsDirectoryStore(self.fs)
        self.directory.ensure_org_directory_roots(ORG)
        self.directory.put_org_meta(ORG, {"state": "active"})
        self.actor_host = actor_host
        self.clock = 100
        self.phase = "initial"
        self.opened = []
        self.events = []
        self.start()

    def start(self):
        self.state = DesiredStateStore(self.home / "state" / "desired.json")
        self.controller = FakeController()
        self.scheduler = ManualScheduler()
        self.source = GrantConsumer(
            orgfs=self.fs, home=self.home, state_dir=self.home / "state",
            owner=RECIPIENT["owner"], device_id=RECIPIENT["deviceId"],
            now_ms=lambda: self.clock, logger=self._log, open_credential=self._open_marker,
        )
        self.manager = ServiceManager(
            orgfs=self.fs, state=self.state, persistence_late_result=None,
            controller_factory=lambda: self.controller, access_path=self.home / "access.json",
            scheduler=self.scheduler, actor_host=self.actor_host, derived_source=self.source,
        )

    def restart(self):
        assert self.manager.close(2.0)
        self.start()

    def _open_marker(self, stored):
        self.opened.append(stored.grant.grant_id)
        return b"plain test marker"

    def key_path(self, grant_id):
        return keys.entry_path(self.home, keys.entry_id_for_grant(ORG, GRANTOR, grant_id))

    def _disk(self):
        ledger = keys.Ledger(self.home / keys.LEDGER_RELPATH)
        return {
            "keys": [label for grant_id, label in ((FIRST, "first"), (SECOND, "second"))
                     if self.key_path(grant_id).is_file()],
            "owned": _labels(ledger.rows),
            "intents": [intent.to_json() for intent in self.state.load().service_connections],
        }

    def _log(self, _level, _component, event, **fields):
        grant_id = fields.get("grantId")
        if grant_id in (FIRST, SECOND):
            self.events.append({
                "event": event, "phase": self.phase, "nowMs": self.clock,
                "grant": "first" if grant_id == FIRST else "second", "reason": fields.get("reason"),
                "disk": self._disk() if event == WITHDRAWN else None,
            })

    def seed(self, *, expires=None):
        self.first_grant = _grant(FIRST, "device-a", "alpha", 8447, expires)
        self.put_grant(self.first_grant)
        self.put_grant(_grant(SECOND, "device-c", "beta", 8448, note="initial"))
        self.put_device("device-a", 1)
        self.put_device("device-c", 1)
        self.tick("initial")
        for name, port in (("alpha", 18080), ("beta", 18081)):
            self.controller.assigned_port = port
            connected = self.manager.handle("service.connect", {"name": name})["service"]
            assert connected["localPort"] == port
        assert self._disk()["keys"] == self._disk()["owned"] == ["first", "second"]
        self.controller.calls.clear()
        self.fs.reads.clear()
        self.opened.clear()
        self.events.clear()

    def put_grant(self, grant):
        self.directory.put_service_grant(ORG, GRANTOR, grant["grantId"], grant)

    def put_device(self, device_id, generation):
        self.directory.put_device(ORG, device_row(device_id, GRANTOR, generation=generation))

    def tick(self, phase):
        self.phase = phase
        callback = self.scheduler.callback
        assert callback is not None
        callback()

    def observe(self, record_property):
        observation = {
            "phase": self.phase, "nowMs": self.clock, **self._disk(),
            "entries": {entry.name: entry.entry.usage for entry in self.source.entries()},
            "maps": {name: [value["localPort"], value["recordGeneration"]]
                     for name, value in self.controller.services.items()},
            "calls": [[op, value[0] if op == "map" else value] for op, value in self.controller.calls],
            "events": list(self.events),
            "grantReads": ["first" if FIRST in path else "second" for path in self.fs.reads
                           if "/service-grants/" in path],
            "opened": ["first" if grant_id == FIRST else "second" for grant_id in self.opened],
        }
        record_property("maintenance_observation", json.dumps(observation, sort_keys=True))
        self.controller.calls.clear()
        self.events.clear()
        self.fs.reads.clear()
        self.opened.clear()
        return observation


@pytest.fixture
def pending_world(tmp_path, monkeypatch):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    actor_host = create_actor_host()
    world = _World(tmp_path, actor_host)
    try:
        yield world
    finally:
        assert world.manager.close(2.0)
        assert actor_host.shutdown()


def test_pending_device_keeps_its_service_and_recovers_when_same_version_arrives(pending_world, record_property):
    world = pending_world
    world.seed()
    initial = world.observe(record_property)
    first_entry = world.source.entries()[0]
    first_file = world.key_path(FIRST).stat()
    first_row = keys.Ledger(world.home / keys.LEDGER_RELPATH).rows[ServiceGrantOrigin(ORG, GRANTOR, FIRST)]
    world.put_device("device-a", 2)
    world.fs.pending.add(FIRST_PATH)
    pending_node = world.fs.stat(world.space, FIRST_PATH)
    world.put_device("device-c", 2)
    world.put_grant(_grant(SECOND, "device-c", "beta", 8448, note="updated"))
    assert world.directory.read_service_grant(ORG, GRANTOR, FIRST) == world.first_grant
    rows, status = world.directory.scan_devices(ORG)
    assert [row.device_id for row in rows] == ["device-c"]
    assert status["contentPending"] == [{"owner": "user:alice", "deviceId": "device-a", "reason": ORGFS_CONTENT_PENDING}]
    world.fs.reads.clear()

    world.tick("pending")
    observed_pending = world.observe(record_property)
    pending_first = next((entry for entry in world.source.entries() if entry.name == "alpha"), None)
    world.tick("unchanged-pending")
    stable_pending = world.observe(record_property)

    world.fs.pending.clear()
    arrived_node = world.fs.stat(world.space, FIRST_PATH)
    assert (arrived_node.node_id, arrived_node.version) == (pending_node.node_id, pending_node.version)
    assert (pending_node.content_state, arrived_node.content_state) == ("pending", "arrived")
    world.tick("arrived")
    arrived = world.observe(record_property)

    assert observed_pending["grantReads"] == ["first", "second"]
    assert observed_pending["entries"]["beta"] == "updated"
    assert observed_pending["maps"]["beta"] == [18081, 2]
    assert observed_pending["calls"] == [["unmap", "beta"], ["map", "beta"]]
    assert pending_first == first_entry
    assert observed_pending["maps"]["alpha"] == [18080, 1]
    for snapshot in (observed_pending, stable_pending, arrived):
        assert snapshot["intents"] == initial["intents"]
        assert snapshot["keys"] == snapshot["owned"] == ["first", "second"]
        assert snapshot["events"] == snapshot["opened"] == []
    assert stable_pending["calls"] == stable_pending["grantReads"] == []
    assert arrived["calls"] == [["unmap", "alpha"], ["map", "alpha"]]
    assert arrived["maps"] == {"alpha": [18080, 2], "beta": [18081, 2]}
    assert world.key_path(FIRST).stat() == first_file
    assert keys.Ledger(world.home / keys.LEDGER_RELPATH).rows[ServiceGrantOrigin(ORG, GRANTOR, FIRST)] == first_row


@pytest.mark.parametrize("cause", ["deleted", "expired"])
def test_certain_device_deletion_or_known_expiry_settles_once(pending_world, record_property, cause):
    world = pending_world
    world.seed(expires=EXPIRES if cause == "expired" else None)
    initial = world.observe(record_property)
    if cause == "expired":
        world.put_device("device-a", 2)
        world.fs.pending.add(FIRST_PATH)
        world.clock = EXPIRES - 1
    else:
        world.clock = 200
    world.tick("before-terminal")
    before = world.observe(record_property)

    if cause == "deleted":
        world.fs.forget(world.space, FIRST_PATH)
        world.clock += 1
    else:
        world.clock = EXPIRES
    assert world.directory.read_service_grant(ORG, GRANTOR, FIRST) == world.first_grant
    world.fs.reads.clear()
    world.tick(cause)
    terminal = world.observe(record_property)
    world.tick("after-terminal")
    after = world.observe(record_property)

    assert before["keys"] == before["owned"] == ["first", "second"]
    assert before["intents"] == initial["intents"]
    assert before["events"] == before["calls"] == []
    assert terminal["grantReads"] == ["first", "second"]
    assert terminal["entries"] == {"beta": "initial"}
    assert terminal["keys"] == terminal["owned"] == ["second"]
    assert [row["name"] for row in terminal["intents"]] == ["beta"]
    assert terminal["maps"] == {"beta": [18081, 1]}
    assert terminal["calls"] == [["unmap", "alpha"]]
    events = [event for event in terminal["events"] if event["event"] == WITHDRAWN]
    assert len(events) == 1
    [event] = events
    assert (event["grant"], event["reason"], event["phase"], event["nowMs"]) == (
        "first", "grantor-device-gone" if cause == "deleted" else "expired", cause, world.clock,
    )
    assert event["disk"]["keys"] == event["disk"]["owned"] == ["second"]
    assert event["disk"]["intents"] == initial["intents"]
    assert after["events"] == after["calls"] == []


def test_first_seen_pending_device_has_no_previously_verified_service(pending_world, record_property):
    world = pending_world
    world.put_device("device-a", 1)
    world.fs.pending.add(FIRST_PATH)
    world.put_grant(_grant(FIRST, "device-a", "alpha", 8447))
    world.tick("first-seen-pending")
    observed = world.observe(record_property)
    assert observed["entries"] == observed["maps"] == {}
    assert observed["keys"] == observed["owned"] == observed["intents"] == observed["opened"] == []
    assert observed["grantReads"] == ["first"]
    assert [(event["event"], event["reason"]) for event in observed["events"]] == [(REJECTED, "service-device-unknown")]


@pytest.mark.parametrize("ended", ["revoked", "expired"])
def test_cold_pending_keeps_owned_key_and_intent_while_other_origin_ends(pending_world, record_property, ended):
    world = pending_world
    world.seed()
    initial = world.observe(record_property)
    first_file = world.key_path(FIRST).stat()
    origin = ServiceGrantOrigin(ORG, GRANTOR, FIRST)
    ledger_path = world.home / keys.LEDGER_RELPATH
    first_row = keys.Ledger(ledger_path).rows[origin]
    world.clock = EXPIRES
    final_second = _grant(SECOND, "device-c", "beta", 8448, expires=EXPIRES if ended == "expired" else None)
    if ended == "revoked":
        final_second.update(revokedAtMs=EXPIRES, credential=None)
    world.put_grant(final_second)
    world.put_device("device-a", 2)
    world.fs.pending.update((FIRST_PATH, directory_device_path(GRANTOR, "device-c")))
    pending_node = world.fs.stat(world.space, FIRST_PATH)
    world.restart()
    assert world.source.has_key_ownership
    assert world.source.entries() == world.source.devices() == ()
    cold = world.observe(record_property)
    assert cold["intents"] == initial["intents"]
    assert cold["maps"] == {}

    world.tick("cold-pending")
    pending = world.observe(record_property)
    world.tick("unchanged-cold-pending")
    stable = world.observe(record_property)

    world.fs.pending.remove(FIRST_PATH)
    arrived_node = world.fs.stat(world.space, FIRST_PATH)
    assert (pending_node.node_id, pending_node.version) == (arrived_node.node_id, arrived_node.version)
    assert (pending_node.content_state, arrived_node.content_state) == ("pending", "arrived")
    world.tick("arrived")
    arrived = world.observe(record_property)

    assert pending["grantReads"] == ["first", "second"]
    assert pending["entries"] == pending["maps"] == stable["entries"] == stable["maps"] == {}
    assert pending["calls"] == [["unmap", "beta"]]
    assert stable["calls"] == stable["events"] == stable["grantReads"] == []
    for snapshot in (pending, stable, arrived):
        assert snapshot["intents"] == [initial["intents"][0]]
        assert snapshot["keys"] == snapshot["owned"] == ["first"]
        assert snapshot["opened"] == []
    assert [(event["grant"], event["reason"]) for event in pending["events"] if event["event"] == WITHDRAWN] == [
        ("second", ended),
    ]
    assert arrived["events"] == []
    assert arrived["entries"] == {"alpha": None}
    assert arrived["calls"] == [["map", "alpha"]]
    assert arrived["maps"] == {"alpha": [18080, 2]}
    assert world.key_path(FIRST).stat() == first_file
    assert keys.Ledger(ledger_path).rows == {origin: first_row}
