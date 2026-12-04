from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from mobe.core.domain.cells.kinds.org.network.create.sub_org import effective_tailnet_id
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.kinds.org.network.state import add_left_org, read_left_orgs
from mobe.core.domain.cells.service_grants import ServiceGrantService, is_grant_effective, load_org_service_grants
from mobe.core.domain.cells.service_grants.enforcement.enforcer import (
    DEFAULT_INTERVAL_SECONDS,
    ServiceAdmissionEnforcer,
)
from mobe.identity import ORG_META_DOC, directory_device_path
from tests.daemon.service_grants.enforcement._support import ALICE_NODE, BOB_NODE, CAROL_NODE, ORG, PORT, peer_key
from tests.daemon.service_grants.enforcement.test_derive_admission import NOW_MS, _grant, _roster, _row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade
from tests.daemon.service_grants.test_service_grants_core import _device

CHILD = "group-acme-leaf"


class _Directory(_GrantDocumentFacade):
    def __init__(self):
        super().__init__(owner="user:alice")
        self.members_by_space = {}
        self.grant_reads = []

    def read_text(self, space_id, node):
        path = self.stat(space_id, node).path
        if path.startswith("directory/service-grants/"):
            self.grant_reads.append((self._spaces[space_id].name, path.rsplit("/", 1)[-1].removesuffix(".json")))
        return super().read_text(space_id, node)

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
        for device in (BOB_NODE, CAROL_NODE):
            if path == directory_device_path(device.owner, device.device_id):
                return (f"user:{device.owner}",)
        return super().document_authors(space_id, node)

    def members(self, space_id):
        return tuple(SimpleNamespace(user=f"user:{owner}") for owner in sorted(self.members_by_space[space_id]))


@pytest.mark.parametrize("cause", ["deleted", "left", "membership-revoked"])
def test_ineligible_source_stops_contributing_to_inherited_tailnet_admission(tmp_path, record_property, cause):
    fs = _Directory()
    parent = fs.create_space(ORG, space_id="space-group-acme")
    store = OrgFsDirectoryStore(fs)
    store.ensure_org_directory_roots(ORG)
    store.put_org_meta(ORG, {"state": "active"})
    fs.owner = "user:child-owner"
    child = fs.create_space(CHILD)
    store.ensure_org_directory_roots(CHILD)
    child_binding = {"parent": ORG, "parentSpaceId": parent.space_id, "tailnetId": parent.space_id}
    store.put_org_meta(CHILD, {**child_binding, "state": "active"})
    fs.owner = "user:alice"
    recipients = {BOB_NODE.owner, CAROL_NODE.owner}
    fs.members_by_space[parent.space_id] = recipients.copy()
    fs.members_by_space[child.space_id] = recipients | {ALICE_NODE.owner}
    assert store.is_member(CHILD, ALICE_NODE.owner) and store.is_member(ORG, ALICE_NODE.owner)
    assert effective_tailnet_id(fs, tmp_path, CHILD, space_id=child.space_id) == parent.space_id
    for device in (BOB_NODE, CAROL_NODE):
        store.put_device(CHILD, _device(device.device_id, device.owner))
    a_child = _grant("a", BOB_NODE, org=CHILD)
    b_child = _grant("b", CAROL_NODE, org=CHILD)
    b_parent = _grant("c", CAROL_NODE)
    for stored in (a_child, b_child, b_parent):
        store.put_service_grant(stored.org, stored.grantor, stored.grant.grant_id, stored.grant.as_record())
    child_devices = store.list_devices(CHILD)
    child_grants = load_org_service_grants(store, CHILD)
    assert {row.device_id for row in child_devices} == {BOB_NODE.device_id, CAROL_NODE.device_id}
    assert set(item.grant.grant_id for item in child_grants) == {a_child.grant.grant_id, b_child.grant.grant_id}
    assert all(store.is_member(CHILD, device.owner) for device in (BOB_NODE, CAROL_NODE))
    assert load_org_service_grants(store, ORG) == (b_parent,)

    roster = _roster(_row(BOB_NODE), _row(CAROL_NODE))
    original_roster = json.dumps(roster, sort_keys=True)
    client_labels = {peer_key(BOB_NODE, ALICE_NODE): "A", peer_key(CAROL_NODE, ALICE_NODE): "B"}
    backend = SimpleNamespace(controller=SimpleNamespace(server_public=ALICE_NODE.server_public))
    exposure = {"port": PORT, "target": "synthetic-target", "proxyProtocol": "none"}
    pushes = []
    observations = []

    def expose(record, *, admission, keys):
        assert record == exposure
        assert admission == "keys"
        pushes.append(sorted(client_labels[key] for key in keys))

    def grants_service():
        return ServiceGrantService(
            store=store,
            home=tmp_path,
            owner=ALICE_NODE.owner,
            local_device_id=ALICE_NODE.device_id,
            exposed_ports=lambda: frozenset({PORT}),
            now_ms=lambda: NOW_MS,
        )

    clock = [0.0]
    enforcer = ServiceAdmissionEnforcer(
        supervisor=SimpleNamespace(endpoints=lambda: backend, expose=expose),
        exposure_store=SimpleNamespace(list=lambda: [exposure]),
        grants_service=grants_service,
        store=store,
        fs=fs,
        home=tmp_path,
        owner=ALICE_NODE.owner,
        device_id=ALICE_NODE.device_id,
        roster_reader=lambda: roster,
        now_ms=lambda: NOW_MS,
        clock=lambda: clock[0],
    )

    grant_labels = {
        a_child.grant.grant_id: "A", b_child.grant.grant_id: "B", b_parent.grant.grant_id: "B",
    }

    def observe(phase):
        fs.grant_reads.clear()
        before = len(pushes)
        enforcer.tick()
        observation = {
            "phase": phase, "port": PORT, "pushes": pushes[before:], "retained": pushes[-1],
            "sourceReads": {
                label: sorted(grant_labels[grant_id] for source, grant_id in fs.grant_reads if source == org)
                for label, org in (("parent", ORG), ("child", CHILD))
            },
            "childMember": store.is_member(CHILD, ALICE_NODE.owner),
            "childLeft": CHILD in read_left_orgs(tmp_path),
        }
        observations.append(observation)
        record_property("admission_observation", json.dumps(observation, sort_keys=True))
        clock[0] += DEFAULT_INTERVAL_SECONDS

    observe("active")
    assert observations[-1]["pushes"] == [["A", "B"]]
    if cause == "deleted":
        store.put_org_meta(CHILD, {"state": "deleted"})
    elif cause == "left":
        assert add_left_org(tmp_path, CHILD) == [CHILD]
    else:
        fs.members_by_space[child.space_id].remove(ALICE_NODE.owner)
    child_state = "deleted" if cause == "deleted" else "active"
    metadata, _version = fs.read_text(child.space_id, ORG_META_DOC)
    assert json.loads(metadata) == {**child_binding, "state": child_state}
    assert store.org_state(CHILD) == child_state and store.org_state(ORG) == "active"
    assert effective_tailnet_id(fs, tmp_path, CHILD, space_id=child.space_id) == parent.space_id
    assert store.is_member(CHILD, ALICE_NODE.owner) is (cause != "membership-revoked")
    assert store.is_member(ORG, ALICE_NODE.owner)
    assert (CHILD in read_left_orgs(tmp_path)) is (cause == "left")
    assert all(store.is_member(CHILD, owner) for owner in recipients)
    assert store.list_devices(CHILD) == child_devices
    assert load_org_service_grants(store, CHILD) == child_grants
    assert load_org_service_grants(store, ORG) == (b_parent,)
    observe(f"child-{cause}")
    observe("reread")

    assert grants_service().revoke(org=ORG, grant_id=b_parent.grant.grant_id)["revoked"] is True
    assert all(not is_grant_effective(item.grant, now_ms=NOW_MS) for item in load_org_service_grants(store, ORG))
    assert load_org_service_grants(store, CHILD) == child_grants
    observe("parent-grant-revoked")

    assert json.dumps(roster, sort_keys=True) == original_roster
    assert [entry["pushes"] for entry in observations] == [[["A", "B"]], [["B"]], [], [[]]]
    assert [entry["retained"] for entry in observations] == [["A", "B"], ["B"], ["B"], []]
    assert [entry["sourceReads"] for entry in observations] == [
        {"parent": ["B"], "child": ["A", "B"]},
        *[{"parent": ["B"], "child": []}] * 3,
    ]
