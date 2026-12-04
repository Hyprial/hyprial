from __future__ import annotations

import builtins
import io
import json
import os
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from mobe.core.app.application.netendpoints.services import _ServiceConnectOpsMixin
from mobe.core.runtime.agent.desired_state import DesiredStateStore, ServiceGrantOrigin
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.edge.api.request_catalog import METHOD_REGISTRY
from mobe.core.edge.services.service_connect import ServiceManager
from mobe.core.edge.services.service_connect.models import CatalogEntry
from mobe.core.domain.cells.service_grants import service as grant_service
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, keys
from mobe.identity import DeviceRecord, write_device_record
from mobe.kernel import create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler
from tests.daemon.service_grants.consumer.support import device_row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade, envelope_shape

ORG = "group-sample"
SECOND_ORG = "group-sample-z"
GRANTOR = "alice"
RECIPIENT = {"owner": "bob", "deviceId": "device-b"}
FIRST = "sg." + "a" * 26
SECOND = "sg." + "c" * 26
NAME = "edge"
ALIAS = "edge-alice"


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

    def members(self, space_id):
        assert space_id in self._spaces
        return (SimpleNamespace(user="user:bob"),)


class _App(_ServiceConnectOpsMixin):
    def __init__(self, home, facade):
        self.mobe_home = home
        self.owner = RECIPIENT["owner"]
        self._orgfs_runtime = SimpleNamespace(facade=facade)
        self._service_manager = None
        self.manager_starts = []

    def _require_orgfs_runtime(self):
        return self._orgfs_runtime

    def _start_service_connect(self, *, force=False):
        self.manager_starts.append(force)
        raise AssertionError("a status request tried to start service-connect")


def _seed_grant(directory, org, grant_id, device_id, port):
    credential = envelope_shape(grant_id)
    credential["header"].update(
        org=org, service={"owner": GRANTOR, "deviceId": device_id, "port": port}, recipient=RECIPIENT,
    )
    directory.put_device(org, device_row(device_id, GRANTOR))
    directory.put_service_grant(org, GRANTOR, grant_id, {
        "schemaVersion": 1, "grantId": grant_id,
        "service": {"deviceId": device_id, "port": port, "name": NAME, "protocol": "tcp", "note": None},
        "recipient": RECIPIENT, "grantedAtMs": 1, "expiresAtMs": None,
        "revokedAtMs": None, "credential": credential,
    })


class _World:
    def __init__(self, home, host, *, second_org):
        self.home = home
        self.host = host
        self.second_org = second_org
        home.mkdir(mode=0o700)
        write_device_record(home, DeviceRecord(
            device_id=RECIPIENT["deviceId"], owner=RECIPIENT["owner"],
            server_public="nodekey:server-device-b", client_public="nodekey:client-device-b", key_generation=1,
        ))
        self.fs = _Directory(owner=f"user:{GRANTOR}")
        directory = OrgFsDirectoryStore(self.fs)
        for org in dict.fromkeys((ORG, second_org)):
            self.fs.create_space(org, space_id=f"{org}-space")
            directory.ensure_org_directory_roots(org)
            directory.put_org_meta(org, {"state": "active"})
        _seed_grant(directory, ORG, FIRST, "device-a", 8447)
        _seed_grant(directory, second_org, SECOND, "device-c", 8448)
        self.app = _App(home, self.fs)
        self.controller = FakeController()
        self.state = DesiredStateStore(home / "state" / "desired.json")
        self.scheduler = ManualScheduler()
        self.discovered = []
        self.opened = []
        self.name_conflicts = []
        self.source = GrantConsumer(
            orgfs=self.fs, home=home, state_dir=home / "state", owner=self.app.owner,
            device_id=RECIPIENT["deviceId"], now_ms=lambda: 100, open_credential=self._open_marker,
            logger=self._log,
        )
        self.source.refresh()
        assert set(self.opened) == {FIRST, SECOND}
        assert all(path.is_file() for path in self.key_paths)

    def _open_marker(self, stored):
        self.opened.append(stored.grant.grant_id)
        return b"plain test marker"

    def _log(self, _level, _component, event, **fields):
        if event == "service.grant.rejected" and fields["reason"] == "name-conflict":
            self.name_conflicts.append(fields)

    @property
    def key_paths(self):
        return tuple(
            keys.entry_path(self.home, keys.entry_id_for_grant(org, GRANTOR, grant_id))
            for org, grant_id in ((ORG, FIRST), (self.second_org, SECOND))
        )

    def start(self):
        self.app._service_manager = ServiceManager(
            orgfs=self.fs, state=self.state, persistence_late_result=None,
            controller_factory=lambda: self.controller, access_path=self.home / "access.json",
            scheduler=self.scheduler, actor_host=self.host, derived_source=self.source,
            service_discovery=lambda: tuple(self.discovered),
        )

    def request(self, method, **params):
        return METHOD_REGISTRY.invoke(self.app, method, params, trusted_message_origin="ipc")

    def guide(self, name, device):
        entry = self.request("service.guide", name=name)["entry"]
        assert (entry["name"], entry["deviceId"]) == (name, device)

    def connect_first(self):
        row = self.request("service.connect", name=NAME)["service"]
        assert (row["name"], row["deviceId"], row["remotePort"], row["localPort"]) == (NAME, "device-a", 8447, 18080)
        assert tuple(self.controller.services) == (NAME,)
        assert [op for op, _ in self.controller.calls] == ["map"]
        (intent,) = self.state.load().service_connections
        assert intent.grant_origin == ServiceGrantOrigin(ORG, GRANTOR, FIRST)

    def occupy(self, name):
        self.discovered.append(CatalogEntry(name, "manual-device", 8080, "tcp", None, None, (), "none", "manual"))

    def received(self, monkeypatch, record_property):
        manager = self.app._service_manager
        before_maps = deepcopy(self.controller.services)
        before_intents = self.state.load().service_connections
        key_files = self.key_paths
        before_keys = [path.stat() for path in key_files]
        old_opens, old_calls = len(self.opened), len(self.controller.calls)
        old_callback = self.scheduler.callback
        file_opens = []
        constructions = []

        def guard(opener):
            def guarded(file, *args, **kwargs):
                if not isinstance(file, int) and Path(os.fsdecode(file)) in key_files:
                    file_opens.append(Path(os.fsdecode(file)).name)
                    raise AssertionError("a status request tried to open a Key file")
                return opener(file, *args, **kwargs)

            return guarded

        def refuse_construction(*args, **kwargs):
            constructions.append(True)
            raise AssertionError("a status request tried to construct a manager")

        registered = METHOD_REGISTRY.get("service.grants")
        assert registered is not None and not registered.spec.mutates
        with monkeypatch.context() as patch:
            for module in (builtins, io, os):
                patch.setattr(module, "open", guard(module.open))
            patch.setattr(ServiceManager, "__init__", refuse_construction)
            probe = key_files[0].stat()
            assert probe.st_size > 0
            with pytest.raises(AssertionError, match="open a Key file"):
                key_files[0].read_bytes()
            assert file_opens == [key_files[0].name]
            file_opens.clear()
            payload = self.request("service.grants", org=ORG)

        assert payload["granted"] == []
        assert len(payload["received"]) == 2
        rows = {row["grantId"]: row for row in payload["received"]}
        assert set(rows) == {FIRST, SECOND}
        for grant_id, row in rows.items():
            assert (row["org"], row["grantor"], row["service"]["name"]) == (ORG, GRANTOR, NAME)
            assert row["effective"] and row["keyStored"] and row["entryId"] == keys.entry_id_for_grant(ORG, GRANTOR, grant_id)
        statuses = {grant_id: (row["serviceName"], row["connected"]) for grant_id, row in rows.items()}
        controller_ops = [op for op, _ in self.controller.calls[old_calls:]]
        mapping_unchanged = before_maps == self.controller.services
        intent_unchanged = before_intents == self.state.load().service_connections
        keys_unchanged = before_keys == [path.stat() for path in key_files]
        manager_unchanged = self.app._service_manager is manager
        schedule_unchanged = self.scheduler.callback is old_callback
        extra_opens = len(self.opened) - old_opens
        record_property("status_observation", json.dumps({
            "statuses": statuses, "keyStored": {grant_id: row["keyStored"] for grant_id, row in rows.items()},
            "maps": before_maps, "intents": [intent.to_json() for intent in before_intents],
            "mappingUnchanged": mapping_unchanged, "intentUnchanged": intent_unchanged,
            "keyFilesUnchanged": keys_unchanged, "scheduleUnchanged": schedule_unchanged,
            "managerPresent": manager is not None, "managerUnchanged": manager_unchanged,
            "managerStarts": len(self.app.manager_starts), "managerConstructions": len(constructions),
            "controllerOperations": controller_ops, "keyFileOpenAttempts": len(file_opens),
            "credentialOpenCalls": extra_opens,
        }, sort_keys=True))
        assert mapping_unchanged and intent_unchanged and keys_unchanged and schedule_unchanged and manager_unchanged
        assert controller_ops == file_opens == self.app.manager_starts == constructions == []
        assert extra_opens == 0
        return statuses


@pytest.fixture
def world(tmp_path, monkeypatch, request):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    monkeypatch.setattr(grant_service, "_now_ms", lambda: 100)
    host = create_actor_host()
    try:
        sample = _World(tmp_path / "home", host, second_org=getattr(request, "param", ORG))
        try:
            yield sample
        finally:
            manager = sample.app._service_manager
            if manager is not None:
                assert manager.close(2.0)
    finally:
        assert host.shutdown()


def test_same_name_grants_report_their_own_names_and_connection(world, monkeypatch, record_property):
    world.start()
    world.guide(NAME, "device-a")
    world.guide(ALIAS, "device-c")
    world.connect_first()

    assert world.received(monkeypatch, record_property) == {FIRST: (NAME, True), SECOND: (ALIAS, False)}


def test_grant_blocked_by_both_names_has_no_status(world, monkeypatch, record_property):
    world.occupy(ALIAS)
    world.start()
    world.guide(NAME, "device-a")
    world.guide(ALIAS, "manual-device")
    world.connect_first()

    assert world.received(monkeypatch, record_property) == {FIRST: (NAME, True), SECOND: (None, False)}


def test_listing_with_stored_keys_does_not_start_manager(world, monkeypatch, record_property):
    assert world.app._service_manager is None
    assert world.scheduler.callback is None
    assert world.controller.services == {}
    assert world.state.load().service_connections == ()

    assert world.received(monkeypatch, record_property) == {FIRST: (None, False), SECOND: (None, False)}


def test_grant_stays_connected_when_its_catalog_name_moves(world, monkeypatch, record_property):
    world.start()
    world.connect_first()
    world.occupy(NAME)
    world.guide(NAME, "manual-device")
    world.guide(ALIAS, "device-a")
    world.app._service_manager.reconcile()
    assert [op for op, _ in world.controller.calls] == ["map"]
    assert tuple(world.controller.services) == (NAME,)

    assert world.received(monkeypatch, record_property) == {FIRST: (ALIAS, True), SECOND: (None, False)}


@pytest.mark.parametrize("world", [SECOND_ORG], indirect=True)
def test_name_conflict_rejection_matches_unassigned_grant_origin(world, record_property):
    def query():
        fields = ("org", "grantor", "grantId", "serviceName", "connected")
        return [{field: row[field] for field in fields} for row in world.request("service.grants")["received"]]

    world.occupy(NAME)
    world.start()
    manager = world.app._service_manager
    assert manager is not None
    assert world.name_conflicts == []
    manager.reconcile()
    first_rows = query()
    first_events = world.name_conflicts.copy()

    world.source.refresh()
    manager.reconcile()
    stable_rows = query()
    stable_events = world.name_conflicts[len(first_events):]
    record_property("name_conflict_observation", json.dumps({
        "allocation": {"rows": first_rows, "newEvents": first_events},
        "stableReread": {"rows": stable_rows, "newEvents": stable_events, "newEventCount": len(stable_events)},
    }, sort_keys=True))

    winner = {"org": ORG, "grantor": GRANTOR, "grantId": FIRST}
    loser = {"org": SECOND_ORG, "grantor": GRANTOR, "grantId": SECOND}
    assert first_rows == [
        {**winner, "serviceName": ALIAS, "connected": False},
        {**loser, "serviceName": None, "connected": False},
    ]
    assert first_events == [{**loser, "reason": "name-conflict"}]
    assert stable_rows == first_rows
    assert stable_events == []

    world.discovered.clear()
    manager.reconcile()
    assert query() == [
        {**winner, "serviceName": NAME, "connected": False},
        {**loser, "serviceName": ALIAS, "connected": False},
    ]
    assert world.name_conflicts == first_events

    world.occupy(NAME)
    manager.reconcile()
    assert query() == first_rows
    assert world.name_conflicts[len(first_events):] == first_events
