"""The recipient publishes and resolves one Key name per complete grant origin."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.edge.api.request_catalog import METHOD_REGISTRY
from mobe.core.edge.services.service_connect import ServiceManager
from mobe.core.domain.cells.service_grants import service as grant_service
from mobe.core.domain.cells.service_grants.consumer import LEDGER_RELPATH, GrantConsumer
from mobe.identity import DeviceRecord, read_user_provider_value, write_device_record
from mobe.kernel import create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler
from tests.daemon.service_grants.consumer.support import device_row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade, envelope_shape

FIRST = ("group-alpha", "alice")
OTHER_ORG = ("group-beta", "alice")
OTHER_GRANTOR = ("group-alpha", "carol")
GRANT_ID = "sg." + "a" * 26
RECIPIENT = {"owner": "bob", "deviceId": "device-b"}
MARKERS = {FIRST: "test marker one", OTHER_ORG: "test marker two", OTHER_GRANTOR: "test marker three"}


class _Directory(_GrantDocumentFacade):
    def __init__(self, *, owner):
        super().__init__(owner=owner)
        self.authors = {}

    def write_text(self, space_id, path, content, **kwargs):
        node = super().write_text(space_id, path, content, **kwargs)
        self.authors[(space_id, node.node_id)] = self.owner
        return node

    def document_authors(self, space_id, node):
        return (self.authors[(space_id, self.stat(space_id, node).node_id)],)

    def listdir(self, space_id, node, *, recursive=False):
        if not recursive:
            return super().listdir(space_id, node)
        prefix = self.stat(space_id, node).path + "/"
        return tuple(self._info(space_id, entry) for path, entry in self._nodes[space_id].items() if path.startswith(prefix))

    def members(self, space_id):
        assert space_id in self._spaces
        return (SimpleNamespace(user="user:bob"),)


def _seed(directory, facade, origins):
    for org in sorted({org for org, _grantor in origins}):
        facade.create_space(org, space_id=f"space-{org}")
        directory.ensure_org_directory_roots(org)
        directory.put_org_meta(org, {"state": "active", "displayName": "Shared display label"})
    for org, grantor in origins:
        device_id = f"device-{grantor}"
        facade.owner = f"user:{grantor}"
        directory.put_device(org, device_row(device_id, grantor))
        credential = envelope_shape(GRANT_ID)
        credential["header"].update(
            org=org, service={"owner": grantor, "deviceId": device_id, "port": 8447}, recipient=RECIPIENT,
        )
        directory.put_service_grant(org, grantor, GRANT_ID, {
            "schemaVersion": 1, "grantId": GRANT_ID,
            "service": {"deviceId": device_id, "port": 8447, "name": "edge", "protocol": "tcp", "note": None},
            "recipient": RECIPIENT, "grantedAtMs": 1, "expiresAtMs": None,
            "revokedAtMs": None, "credential": credential,
        })


def _read_rows(home, facade, manager):
    app = SimpleNamespace(
        mobe_home=home, owner=RECIPIENT["owner"], _service_manager=manager,
        _require_orgfs_runtime=lambda: SimpleNamespace(facade=facade),
    )
    response = METHOD_REGISTRY.invoke(app, "service.grants", {}, trusted_message_origin="ipc")
    assert not response["unreadableOrgs"] and not response["limitedGrantors"] and not response["granted"]
    return response["received"]


def _observe(home, origins):
    home.mkdir(mode=0o700)
    write_device_record(home, DeviceRecord(
        device_id=RECIPIENT["deviceId"], owner=RECIPIENT["owner"], server_public="nodekey:server-device-b",
        client_public="nodekey:client-device-b", key_generation=1,
    ))
    facade = _Directory(owner="user:alice")
    directory = OrgFsDirectoryStore(facade)
    _seed(directory, facade, origins)
    events = []
    opens = []

    def opener(stored):
        origin = stored.org, stored.grantor
        opens.append(origin)
        return MARKERS[origin].encode()

    source = GrantConsumer(
        orgfs=facade, home=home, state_dir=home / "state", owner=RECIPIENT["owner"],
        device_id=RECIPIENT["deviceId"], now_ms=lambda: 100, open_credential=opener,
        logger=lambda _level, _component, event, **fields: events.append((event, fields)),
    )
    controller = FakeController()
    host = create_actor_host()
    manager = ServiceManager(
        orgfs=facade, state=DesiredStateStore(home / "state" / "desired.json"), persistence_late_result=None,
        controller_factory=lambda: controller, access_path=home / "access.json", scheduler=ManualScheduler(),
        actor_host=host, derived_source=source,
    )
    try:
        source.refresh()
        catalog = {entry.origin: entry.entry.auth for entry in source.entries()}
        manager.handle("service.guide", {"name": "edge"})
        before = len(opens), len(events)
        rows = _read_rows(home, facade, manager)
        assert (len(opens), len(events)) == before
        source.refresh()
        steady = _read_rows(home, facade, manager)
        rows_observed = []
        for row in rows:
            origin = row["org"], row["grantor"]
            entry_id = row["entryId"]
            value = read_user_provider_value(home, entry_id, "KEY") if entry_id is not None else None
            auth = next((text for key, text in catalog.items() if (key.org, key.grantor) == origin), "")
            rows_observed.append({
                "origin": origin, "grantId": row["grantId"], "keyStored": row["keyStored"],
                "entryId": entry_id, "effective": row["effective"], "serviceName": row["serviceName"],
                "valueMatchesOrigin": value == MARKERS[origin],
                "owned": entry_id is not None and source.owns_entry(entry_id),
                "guideNamesEntry": entry_id is not None and f"--entry-id {entry_id} --field-name KEY" in auth,
            })
        ledger = json.loads((home / LEDGER_RELPATH).read_text())
        return {
            "rows": rows_observed, "stableRows": rows == steady, "opens": opens,
            "events": [(name, {key: fields[key] for key in ("org", "grantId", "grantor", "entryId", "reason") if key in fields}) for name, fields in events],
            "ledger": [(row["org"], row["grantor"], row["grantId"], row["entryId"]) for row in ledger["entries"]],
            "providerNames": sorted(path.stem for path in (home / "secrets/providers").glob("*.json")),
            "controllerCalls": controller.calls,
        }
    finally:
        try:
            assert manager.close(2.0)
        finally:
            assert host.shutdown()


def _assert_origins(observed, origins):
    rows = observed["rows"]
    assert [row["origin"] for row in rows] == list(origins)
    names = [row["entryId"] for row in rows]
    assert None not in names and len(names) == len(set(names))
    assert all(row["grantId"] == GRANT_ID and row["effective"] and row["keyStored"] for row in rows)
    assert all(row["valueMatchesOrigin"] and row["owned"] and row["guideNamesEntry"] for row in rows)
    assert [row["serviceName"] for row in rows] == ["edge", "edge-alice" if origins[-1] == OTHER_ORG else "edge-carol"][:len(origins)]
    assert all(name.startswith("grant.") for name in names)
    assert observed["stableRows"] and not observed["controllerCalls"]
    assert sorted(observed["opens"]) == list(origins)
    assert observed["providerNames"] == sorted(names)
    assert sorted(observed["ledger"]) == sorted((*origin, GRANT_ID, name) for origin, name in zip(origins, names, strict=True))
    assert {(name, data["org"], data["grantor"], data["grantId"], data["entryId"]) for name, data in observed["events"]} == {
        ("service.grant.received", *origin, GRANT_ID, name) for origin, name in zip(origins, names, strict=True)
    }
    assert len(observed["events"]) == len(origins)


@pytest.fixture(autouse=True)
def _offline_runtime(monkeypatch):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    monkeypatch.setattr(grant_service, "_now_ms", lambda: 100)


@pytest.mark.parametrize("other", [OTHER_ORG, OTHER_GRANTOR], ids=["different-org", "different-grantor"])
def test_same_grant_id_keeps_distinct_key_entries(tmp_path, record_property, other):
    origins = (FIRST, other)
    observed = _observe(tmp_path / "pair", origins)
    record_property("origin_key_observation", json.dumps(observed, sort_keys=True))
    _assert_origins(observed, origins)


def test_same_origin_repeats_the_published_key_name(tmp_path, record_property):
    first = _observe(tmp_path / "first", (FIRST,))
    again = _observe(tmp_path / "again", (FIRST,))
    record_property("origin_key_observation", json.dumps({"first": first, "again": again}, sort_keys=True))
    _assert_origins(first, (FIRST,))
    _assert_origins(again, (FIRST,))
    assert first["rows"][0]["entryId"] == again["rows"][0]["entryId"]
