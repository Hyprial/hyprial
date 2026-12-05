"""OC7 M2: org-cell roster writes follow the tailnet authority device.

The tailnet authority is pinned in settings and moved atomically by the
fenced offline ``authority-repin``; roster writes on any other device fail
with ``ORG_ACTION_NOT_AUTHORIZED`` so the new authority takes over and the
old one is revoked (contract OC0 §3.1–§3.3 M2). Also covers the ipc-level
D5 path: an org whose cell is gone is reported unbound, refuses member
operations, and is still safely deletable.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mobe.core.app.composition.cells import cell_runtime
from mobe.core.domain.cells.kinds.org.cell_actor import (
    OrgMemberWrite,
    ensure_org_cell_actors,
    lookup_owner_org_cell,
    org_cell_actors,
)
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.kinds.org.network.ipc import (
    _build_service,
    ipc_org_create,
    ipc_org_delete,
    ipc_org_invite,
    ipc_org_join,
    ipc_org_leave,
    ipc_org_list,
    ipc_org_network,
    ipc_org_remove,
    process_leave_requests_for_app,
)
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError
from mobe.core.edge.adapters.storage.replicated_spaces.runtime import OrgFsRuntime
from mobe.kernel import DaemonRequestError, keyed_cell_id

from tests.daemon.org.cell_actor.replica_support import link_replicas
from tests.daemon.org.cell_actor.test_org_cell_actor import (
    ALICE_DEVICE_UID,
    ALICE_OWNER,
    ALICE_UID,
    BOB_DEVICE_UID,
    BOB_OWNER,
    BOB_UID,
    _OrgApp,
)
from tests.support.tailnet_membership import confirm_ipc_removal, key, member


def _bob_write() -> OrgMemberWrite:
    return OrgMemberWrite(
        uid_ref=f"u.{BOB_UID}",
        username=BOB_OWNER,
        devices=(
            {
                "deviceUid": f"d.{BOB_DEVICE_UID}",
                "keyId": None,
                "publicKey": None,
                "verifiedAtMs": 1,
            },
        ),
    )


def _repin(app: _OrgApp, space_id: str, device_id: str) -> None:
    app._forwarding_supervisor.tailnets[space_id]["authority"]["deviceId"] = device_id


def test_roster_writes_follow_the_tailnet_authority(tmp_path: Path) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        created = ipc_org_create(app, {"org": "group-acme"})
        space_id = created["spaceId"]
        actor = org_cell_actors(app).for_org("group-acme")

        assert actor.upsert_member(_bob_write()).has_member(f"u.{BOB_UID}")

        _repin(app, space_id, "node-b")
        with pytest.raises(OrgNetworkError) as refused:
            actor.upsert_member(_bob_write())
        assert refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"
        assert "'node-b'" in str(refused.value)
        assert "'group-acme'" in str(refused.value)
        assert refused.value.details == {}

        _repin(app, space_id, "node-a")
        assert actor.upsert_member(_bob_write()).has_member(f"u.{BOB_UID}")
    finally:
        app.close()


@pytest.mark.parametrize("remove_last", [False, True])
def test_ipc_device_removal_preserves_the_member_until_explicit_removal(
    tmp_path: Path, remove_last: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    org = "group-acme"
    user = f"user:{BOB_OWNER}"
    uid_ref = f"u.{BOB_UID}"
    sidecar = app._forwarding_supervisor
    bob = _OrgApp(
        tmp_path, owner=BOB_OWNER, user_id=BOB_UID, node_id="node-b",
        device_uid=BOB_DEVICE_UID, sidecar=sidecar.for_device(BOB_OWNER, "node-b"),
    )
    try:
        created = ipc_org_create(app, {"org": org})
        invite = ipc_org_invite(app, {"org": org, "user": user})
        link_replicas(app, bob)
        ipc_org_join(bob, {"link": invite["link"]})
        fs = app._require_orgfs_runtime().facade
        tailnet = sidecar.tailnets[created["spaceId"]]
        removed = tailnet["members"]["node-b"]
        retained = member(BOB_OWNER, "node-c")
        tailnet["members"]["node-c"] = retained
        retained_uid = "c" * 12 + "4" + "c" * 3 + "8" + "c" * 15
        bob_store = OrgFsDirectoryStore(bob._require_orgfs_runtime().facade)
        bob_device, = (device for device in bob_store.list_devices(org) if device.owner == BOB_OWNER)
        bob_store.put_device(org, replace(
            bob_device, device_id="node-c", device_uid=retained_uid,
            client_public=retained["masterPublic"], server_public=retained["serverPublic"],
        ))
        devices = tuple(
            {"deviceUid": f"d.{device_uid}", "masterPublic": row["masterPublic"],
             "serverPublic": row["serverPublic"]}
            for device_uid, row in ((BOB_DEVICE_UID, removed), (retained_uid, retained))
        )
        actor = org_cell_actors(app).for_org(org)
        actor.upsert_member(
            OrgMemberWrite(
                uid_ref=uid_ref,
                username=BOB_OWNER,
                role="admin",
                invited_by=f"u.{ALICE_UID}",
                joined_at_ms=42,
                devices=devices,
            )
        )
        cell = lookup_owner_org_cell(app, org=org, space_id=created["spaceId"])
        assert cell is not None
        runtime = cell_runtime(app)
        assert runtime is not None
        initial = cell.param("org.members")[uid_ref]
        assert initial["username"] == BOB_OWNER
        assert initial["invitedBy"] == f"u.{ALICE_UID}"
        assert initial["joinedAtMs"] == 42
        assert next(member.role for member in cell.members if member.ref == uid_ref) == "admin"
        roster_before = {entry.username: entry for entry in actor.roster().members}
        public_member = roster_before[BOB_OWNER]
        assert (public_member.uid_ref, public_member.role) == (None, "member")
        assert {device["deviceUid"] for device in public_member.devices} == {
            f"d.{BOB_DEVICE_UID}", f"d.{retained_uid}",
        }
        retained_public_device, = (
            device for device in public_member.devices if device["deviceUid"] == f"d.{retained_uid}"
        )
        with monkeypatch.context() as mismatched:
            mismatched.setitem(retained, "masterPublic", key("different-node-c-master"))
            projected = next(entry for entry in actor.roster().members if entry.username == BOB_OWNER)
            assert [device["deviceUid"] for device in projected.devices] == [f"d.{BOB_DEVICE_UID}"]
            assert runtime.lookup(cell.cell_id) == cell
        params = {"org": org, "user": user, "deviceIds": ["node-b"]}
        preview = ipc_org_remove(app, params)
        assert preview["phase"] == "pending-confirmation"
        confirmation = {**params, "confirmed": True, "operationId": preview["operationId"]}

        sidecar.failures["member-revoke"] = "AUTHORITY_UNREACHABLE"
        with pytest.raises(DaemonRequestError) as unavailable:
            ipc_org_remove(app, confirmation)
        assert unavailable.value.code == "AUTHORITY_UNREACHABLE"
        assert {entry.username: entry for entry in actor.roster().members} == roster_before
        assert runtime.lookup(cell.cell_id) == cell
        del sidecar.failures["member-revoke"]

        result = ipc_org_remove(app, confirmation)
        assert result["phase"] == "complete"
        assert result["membershipAction"] == "preserved"
        assert result["remainingDeviceIds"] == ["node-c"]
        assert tailnet["members"]["node-b"]["state"] == "tombstone"
        assert tailnet["members"]["node-c"]["state"] == "active"
        for space_id in (created["spaceId"], created["aclSpaceId"]):
            assert user in {entry.user for entry in fs.members(space_id)}
        current_cell = runtime.lookup(cell.cell_id)
        assert current_cell.members == cell.members
        assert current_cell.param("org.members")[uid_ref] == {
            **initial, "devices": initial["devices"][1:],
        }
        roster_after = {entry.username: entry for entry in actor.roster().members}
        assert roster_after[BOB_OWNER] == replace(public_member, devices=(retained_public_device,))

        if remove_last:
            last = confirm_ipc_removal(
                ipc_org_remove, app, {"org": org, "user": user, "deviceIds": ["node-c"]}
            )
            assert last["phase"] == "complete"
            assert last["membershipAction"] == "preserved"
            assert last["remainingDeviceIds"] == []
            assert tailnet["members"]["node-c"]["state"] == "tombstone"
            current_cell = runtime.lookup(cell.cell_id)
            assert current_cell.members == cell.members
            assert current_cell.param("org.members")[uid_ref] == {**initial, "devices": []}
            current = {entry.username: entry for entry in actor.roster().members}
            assert current[BOB_OWNER] == replace(public_member, devices=())
            assert {device.device_id for device in bob_store.list_devices(org)
                    if device.owner == BOB_OWNER} == {"node-b", "node-c"}
            for space_id in (created["spaceId"], created["aclSpaceId"]):
                assert user in {entry.user for entry in fs.members(space_id)}

        withdrawn = confirm_ipc_removal(ipc_org_remove, app, {"org": org, "user": user})
        assert withdrawn["phase"] == "complete"
        assert withdrawn["deviceIds"] == ([] if remove_last else ["node-c"])
        assert uid_ref not in runtime.lookup(cell.cell_id).param("org.members")
        assert BOB_OWNER not in {entry.username for entry in actor.roster().members}
        for space_id in (created["spaceId"], created["aclSpaceId"]):
            assert user not in {entry.user for entry in fs.members(space_id)}
    finally:
        bob.close()
        app.close()


@pytest.mark.parametrize(
    "retry", ["confirm", "preview", "write-committed", "repin", "replacement", "reused-keys", "new-seat"],
)
def test_ipc_device_removal_recovers_the_cell_write_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retry: str,
) -> None:
    org = "group-acme"
    user = f"user:{BOB_OWNER}"
    uid_ref = f"u.{BOB_UID}"
    owner = dict(owner=ALICE_OWNER, user_id=ALICE_UID, node_id="node-a", device_uid=ALICE_DEVICE_UID)
    state = tmp_path / "home-node-a" / "state"
    fs_runtime = OrgFsRuntime(state, node_id="node-a", author=f"user:{ALICE_OWNER}")
    app = _OrgApp(tmp_path, runtime=fs_runtime, **owner)
    sidecar = app._forwarding_supervisor
    bob = _OrgApp(
        tmp_path, owner=BOB_OWNER, user_id=BOB_UID, node_id="node-b",
        device_uid=BOB_DEVICE_UID, sidecar=sidecar.for_device(BOB_OWNER, "node-b"),
    )
    params = {"org": org, "user": user, "deviceIds": ["node-b"]}
    try:
        created = ipc_org_create(app, {"org": org})
        spaces = (created["spaceId"], created["aclSpaceId"])
        invite = ipc_org_invite(app, {"org": org, "user": user})
        link_replicas(app, bob)
        ipc_org_join(bob, {"link": invite["link"]})
        tailnet = sidecar.tailnets[spaces[0]]
        removed = tailnet["members"]["node-b"]
        actor = org_cell_actors(app).for_org(org)
        write = replace(_bob_write(), devices=({
            "deviceUid": f"d.{BOB_DEVICE_UID}",
            "masterPublic": removed["masterPublic"], "serverPublic": removed["serverPublic"],
        },))
        cell = actor.upsert_member(write)
        initial_member = cell.param("org.members")[uid_ref]
        preview = ipc_org_remove(app, params)
        assert not {"_memberSeat", "_cellProjection"} & preview.keys()
        confirmation = {**params, "confirmed": True, "operationId": preview["operationId"]}
        runtime = cell_runtime(app)
        assert runtime is not None

        update = type(runtime).update

        def fail_write(*args, **kwargs):
            assert removed["state"] == "tombstone"
            if retry == "write-committed":
                update(*args, **kwargs)
            raise OSError("injected Cell write failure after Tailnet commit")

        with monkeypatch.context() as outage:
            outage.setattr(type(runtime), "update", fail_write)
            with pytest.raises(OSError, match="injected Cell write failure"):
                ipc_org_remove(app, confirmation)
        before_retry = runtime.lookup(cell.cell_id)
        expected_devices = [] if retry == "write-committed" else initial_member["devices"]
        assert before_retry.param("org.members")[uid_ref] == {**initial_member, "devices": expected_devices}
        assert not next(item for item in actor.roster().members if item.username == BOB_OWNER).devices
    finally:
        bob.close()
        app.close()
        fs_runtime.close()

    reopened_fs = OrgFsRuntime(state, node_id="node-a", author=f"user:{ALICE_OWNER}")
    reopened = _OrgApp(tmp_path, runtime=reopened_fs, sidecar=sidecar, **owner)
    try:
        runtime = cell_runtime(reopened)
        assert runtime is not None
        assert runtime.lookup(cell.cell_id) == before_retry
        with pytest.raises(DaemonRequestError) as wrong_operation:
            ipc_org_remove(reopened, {**confirmation, "operationId": "wrong-operation"})
        assert wrong_operation.value.code == "REMOVAL_CONFIRMATION_STALE"
        assert runtime.lookup(cell.cell_id) == before_retry
        fs = reopened_fs.facade
        if retry == "replacement":
            tailnet["members"]["node-b"] = member(BOB_OWNER, "replacement") | {"deviceId": "node-b"}
        if retry == "reused-keys":
            tailnet["members"]["node-c"] = {**removed, "deviceId": "node-c", "state": "active"}
        if retry == "new-seat":
            for space_id in spaces:
                fs.remove_member(space_id, user)
            ipc_org_invite(reopened, {"org": org, "user": user})
        if retry == "repin":
            _repin(reopened, spaces[0], "new-authority")
        if retry in {"replacement", "reused-keys", "new-seat", "repin"}:
            with pytest.raises(DaemonRequestError) as stale:
                ipc_org_remove(reopened, confirmation)
            assert stale.value.code == "REMOVAL_CONFIRMATION_STALE"
            assert runtime.lookup(cell.cell_id).param("org.members")[uid_ref] == initial_member
            if retry == "reused-keys":
                assert tailnet["members"]["node-c"]["state"] == "active"
            if retry == "replacement":
                assert tailnet["members"]["node-b"]["state"] == "active"
                fresh = ipc_org_remove(reopened, params)
                assert fresh["phase"] == "pending-confirmation"
                assert fresh["operationId"] != preview["operationId"]
        else:
            retained_devices = []
            if retry == "confirm":
                enrolled = member(BOB_OWNER, "node-c")
                tailnet["members"]["node-c"] = enrolled
                new_proof = {
                    "deviceUid": "d." + "c" * 12 + "4" + "c" * 3 + "8" + "c" * 15,
                    "masterPublic": enrolled["masterPublic"], "serverPublic": enrolled["serverPublic"],
                }
                actor = ensure_org_cell_actors(reopened).for_org(org)
                updated = actor.upsert_member(replace(
                    write, joined_at_ms=initial_member["joinedAtMs"], devices=(*write.devices, new_proof),
                ))
                retained_devices = updated.param("org.members")[uid_ref]["devices"][1:]
            result = ipc_org_remove(reopened, params if retry == "preview" else confirmation)
            assert result["phase"] == "complete"
            assert result["operationId"] == preview["operationId"]
            assert result["deviceIds"] == ["node-b"]
            assert not {"_memberSeat", "_cellProjection"} & result.keys()
            repaired = runtime.lookup(cell.cell_id)
            assert repaired.members == cell.members
            assert repaired.param("org.members")[uid_ref] == {**initial_member, "devices": retained_devices}
            assert ipc_org_remove(reopened, confirmation) == result
            assert runtime.lookup(cell.cell_id) == repaired
            if retry == "write-committed":
                assert repaired == before_retry
            if retry == "confirm":
                assert tailnet["members"]["node-c"]["state"] == "active"
        assert all(user in {row.user for row in fs.members(space_id)} for space_id in spaces)
        assert sum(op == "member-revoke" for op, _ in sidecar.calls) == 1
        assert len(sidecar.backups) == 1
    finally:
        reopened.close()
        reopened_fs.close()


def test_ipc_device_removal_preserves_a_cell_device_without_matching_key_evidence(
    tmp_path: Path,
) -> None:
    app = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID,
        node_id="node-a", device_uid=ALICE_DEVICE_UID,
    )
    try:
        org = "group-acme"
        user = f"user:{BOB_OWNER}"
        created = ipc_org_create(app, {"org": org})
        ipc_org_invite(app, {"org": org, "user": user})
        actor = org_cell_actors(app).for_org(org)
        unverified = _bob_write()
        actor.upsert_member(unverified)
        device_id = f"d.{BOB_DEVICE_UID}"
        tailnet = app._forwarding_supervisor.tailnets[created["spaceId"]]
        tailnet["members"][device_id] = member(BOB_OWNER, device_id)
        before = actor.roster()
        public_member = next(entry for entry in before.members if entry.username == BOB_OWNER)
        assert public_member.uid_ref is None
        assert public_member.devices == ()
        cell = lookup_owner_org_cell(app, org=org, space_id=created["spaceId"])
        assert cell is not None
        stored_device, = cell.param("org.members")[unverified.uid_ref]["devices"]
        assert stored_device["deviceUid"] == device_id
        assert "masterPublic" not in stored_device and "serverPublic" not in stored_device

        receipt = confirm_ipc_removal(
            ipc_org_remove, app, {"org": org, "user": user, "deviceIds": [device_id]}
        )

        assert receipt["phase"] == "complete"
        assert receipt["membershipAction"] == "preserved"
        assert receipt["targetIdentityDigests"][device_id]
        assert tailnet["members"][device_id]["state"] == "tombstone"
        assert lookup_owner_org_cell(app, org=org, space_id=created["spaceId"]) == cell
        assert actor.roster() == before
    finally:
        app.close()


def test_ipc_zero_device_self_leave_submits_for_authority_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID,
        node_id="node-a", device_uid=ALICE_DEVICE_UID,
    )
    bob = _OrgApp(
        tmp_path, owner=BOB_OWNER, user_id=BOB_UID,
        node_id="node-b", device_uid=BOB_DEVICE_UID,
        sidecar=owner._forwarding_supervisor.for_device(BOB_OWNER, "node-b"),
    )
    try:
        org = "group-acme"
        user = f"user:{BOB_OWNER}"
        created = ipc_org_create(owner, {"org": org})
        invite = ipc_org_invite(owner, {"org": org, "user": user})
        link_replicas(owner, bob)
        ipc_org_join(bob, {"link": invite["link"]})
        revoked = confirm_ipc_removal(
            ipc_org_remove, owner, {"org": org, "user": user, "deviceIds": ["node-b"]}
        )
        assert revoked["phase"] == "complete"
        assert revoked["remainingDeviceIds"] == []
        fs = owner._require_orgfs_runtime().facade
        space_id = created["spaceId"]
        acl_id = created["aclSpaceId"]
        added_at = next(row.added_at for row in fs.members(space_id) if row.user == user)
        leave_path = f"directory/leaves/{BOB_OWNER}.json"
        authority = owner._forwarding_supervisor.tailnets[space_id]["authority"]
        with monkeypatch.context() as pinned:
            pinned.setitem(authority, "deviceId", "node-b")
            with pytest.raises(DaemonRequestError) as refused:
                ipc_org_leave(bob, {"org": org})
            assert refused.value.code == "LAST_AUTHORITY_REFUSED"
        preview = ipc_org_leave(bob, {"org": org})
        assert preview["phase"] == "pending-confirmation"
        assert preview["deviceIds"] == []
        with pytest.raises(OrgFsError) as missing:
            fs.read_text(space_id, leave_path)
        assert missing.value.code == "unknown-doc"
        assert ipc_org_list(bob, {})["leftOrgs"] == []

        submitted = ipc_org_leave(bob, {
            "org": org, "confirmed": True, "operationId": preview["operationId"],
            "deviceIds": [],
        })
        assert submitted["phase"] == "complete"
        assert submitted["tailnetUnchanged"] is True
        assert "result" not in submitted
        request, _version = fs.read_text(space_id, leave_path)
        assert json.loads(request)["memberAddedAt"] == added_at
        assert fs.document_authors(space_id, leave_path) == (user,)
        assert org in ipc_org_list(bob, {})["leftOrgs"]
        assert all(user in {row.user for row in fs.members(sid)} for sid in (space_id, acl_id))

        assert process_leave_requests_for_app(owner) == {"processed": [], "skipped": [org]}
        params = {"org": org, "user": user}
        pending = ipc_org_remove(owner, params)
        assert pending["phase"] == "pending-confirmation"
        assert pending["deviceIds"] == []
        assert all(user in {row.user for row in fs.members(sid)} for sid in (space_id, acl_id))
        applied = ipc_org_remove(owner, {
            **params, "confirmed": True, "operationId": pending["operationId"], "deviceIds": [],
        })
        assert applied["phase"] == "complete"
        assert applied["tailnetUnchanged"] is True
        assert all(user not in {row.user for row in fs.members(sid)} for sid in (space_id, acl_id))
        assert sum(op == "member-revoke" for op, _ in owner._forwarding_supervisor.calls) == 1
        assert all(op != "member-revoke" for op, _ in bob._forwarding_supervisor.calls)
    finally:
        bob.close()
        owner.close()


@pytest.mark.parametrize("replace_seat", ["absent", "directory", "acl"])
def test_ipc_zero_target_confirmation_cannot_remove_a_new_seat(
    tmp_path: Path, replace_seat: str,
) -> None:
    app = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID,
        node_id="node-a", device_uid=ALICE_DEVICE_UID,
    )
    try:
        org = "group-acme"
        user = f"user:{BOB_OWNER}"
        params = {"org": org, "user": user}
        created = ipc_org_create(app, {"org": org})
        fs = app._require_orgfs_runtime().facade
        spaces = {"directory": created["spaceId"], "acl": created["aclSpaceId"]}
        if replace_seat != "absent":
            ipc_org_invite(app, params)
        preview = ipc_org_remove(app, params)
        assert preview["phase"] == "pending-confirmation"
        assert preview["deviceIds"] == []
        assert ipc_org_remove(app, params)["operationId"] == preview["operationId"]
        if replace_seat != "absent":
            fs.remove_member(spaces[replace_seat], user)
        ipc_org_invite(app, params)
        confirmation = {"confirmed": True, "deviceIds": [], **params}
        with pytest.raises(DaemonRequestError) as stale:
            ipc_org_remove(app, {**confirmation, "operationId": preview["operationId"]})
        assert stale.value.code == "REMOVAL_CONFIRMATION_STALE"
        assert all(user in {row.user for row in fs.members(space_id)} for space_id in spaces.values())
        fresh = ipc_org_remove(app, params)
        assert fresh["operationId"] != preview["operationId"]
        assert fresh["phase"] == "pending-confirmation"
        result = ipc_org_remove(app, {**confirmation, "operationId": fresh["operationId"]})
        assert result["phase"] == "complete"
        assert result["tailnetUnchanged"] is True
        assert all(user not in {row.user for row in fs.members(space_id)} for space_id in spaces.values())
        assert all(op != "member-revoke" for op, _ in app._forwarding_supervisor.calls)
    finally:
        app.close()


def test_ipc_whole_member_removal_does_not_reuse_receipt_for_a_new_zero_device_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID,
        node_id="node-a", device_uid=ALICE_DEVICE_UID,
    )
    try:
        org = "group-acme"
        user = f"user:{BOB_OWNER}"
        params = {"org": org, "user": user}
        created = ipc_org_create(app, {"org": org})
        fs = app._require_orgfs_runtime().facade
        spaces = (created["spaceId"], created["aclSpaceId"])
        ipc_org_invite(app, params)
        _repin(app, created["spaceId"], "other-authority")
        pending = confirm_ipc_removal(ipc_org_remove, app, params)
        assert pending["phase"] == "pending-authority"
        assert pending["deviceIds"] == []
        assert all(user in {row.user for row in fs.members(sid)} for sid in spaces)
        _repin(app, created["spaceId"], "node-a")
        first = confirm_ipc_removal(ipc_org_remove, app, params)
        assert first["phase"] == "complete"
        assert first["deviceIds"] == []
        read_members = fs.members

        def members_with_unavailable_acl(space_id):
            if space_id == created["aclSpaceId"]:
                raise OrgFsError("unavailable")
            return read_members(space_id)

        with monkeypatch.context() as outage:
            outage.setattr(fs, "members", members_with_unavailable_acl)
            with pytest.raises(DaemonRequestError) as unavailable:
                ipc_org_remove(app, params)
            assert unavailable.value.code == "unavailable"
        assert ipc_org_remove(app, params)["operationId"] == first["operationId"]

        ipc_org_invite(app, params)
        assert all(user in {row.user for row in fs.members(sid)} for sid in spaces)
        fresh = ipc_org_remove(app, params)
        assert fresh["phase"] == "pending-confirmation"
        assert fresh["operationId"] != first["operationId"]
        assert fresh["deviceIds"] == []
        with pytest.raises(DaemonRequestError) as stale:
            ipc_org_remove(app, {
                **params, "confirmed": True, "operationId": first["operationId"], "deviceIds": [],
            })
        assert stale.value.code == "REMOVAL_CONFIRMATION_STALE"
        assert all(user in {row.user for row in fs.members(sid)} for sid in spaces)
        fresh_done = ipc_org_remove(app, {
            **params, "confirmed": True, "operationId": fresh["operationId"], "deviceIds": [],
        })
        assert fresh_done["phase"] == "complete"
        assert all(user not in {row.user for row in fs.members(sid)} for sid in spaces)
    finally:
        app.close()


def test_roster_write_gate_tolerates_orgs_without_a_tailnet(tmp_path: Path) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        created = ipc_org_create(app, {"org": "group-acme"})
        app._forwarding_supervisor.tailnets.clear()

        _build_service(app).require_roster_write_authority(
            "group-acme", created["spaceId"]
        )
    finally:
        app.close()


def test_ipc_unbound_org_is_reported_refused_and_safely_deletable(
    tmp_path: Path,
) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        created = ipc_org_create(app, {"org": "group-acme"})
        space_id = created["spaceId"]
        runtime = cell_runtime(app)
        assert runtime is not None
        cell_id = keyed_cell_id("org", runtime.identity.authority, space_id)
        cell = runtime.lookup(cell_id)
        assert cell is not None
        runtime.retire(cell_id, expect_revision=cell.revision)

        view = ipc_org_network(app, {})
        assert {
            "org": "group-acme",
            "path": "cells/org",
            "reason": "org-cell-unbound",
            "value": "docs/guides/migration-oc7-org-lifecycle.md",
        } in view["dataProblems"]

        with pytest.raises(DaemonRequestError) as refused:
            ipc_org_invite(app, {"org": "group-acme", "user": f"user:{BOB_OWNER}"})
        assert refused.value.code == "ORG_CELL_UNBOUND"
        assert "migration-oc7-org-lifecycle.md" in str(refused.value)
        assert refused.value.data is None

        preview = ipc_org_delete(app, {"org": "group-acme"})
        assert preview["phase"] == "pending-confirmation"
        deleted = ipc_org_delete(
            app,
            {
                "org": "group-acme",
                "confirmed": True,
                "operationId": preview["operationId"],
            },
        )
        assert deleted["phase"] == "complete"
    finally:
        app.close()


def _sub_org_app(tmp_path: Path) -> tuple[_OrgApp, dict]:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    root = ipc_org_create(app, {"org": "group-acme"})
    app._require_orgfs_runtime().facade.invite(
        root["spaceId"], f"user:{BOB_OWNER}", mode="rw"
    )
    org_cell_actors(app).for_org("group-acme").upsert_member(_bob_write())
    return app, ipc_org_create(app, {"org": "group-dept", "parent": "group-acme"})


def test_sub_org_roster_writes_follow_the_inherited_tailnet_authority(
    tmp_path: Path,
) -> None:
    app, created = _sub_org_app(tmp_path)
    try:
        tailnet_id = created["tailnetId"]
        actor = org_cell_actors(app).for_org("group-dept")
        assert actor.upsert_member(_bob_write()).has_member(f"u.{BOB_UID}")

        _repin(app, tailnet_id, "node-b")
        with pytest.raises(OrgNetworkError) as refused:
            actor.upsert_member(_bob_write())
        assert refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"
        assert "'node-b'" in str(refused.value)
        assert "'group-dept'" in str(refused.value)

        _repin(app, tailnet_id, "node-a")
        assert actor.upsert_member(_bob_write()).has_member(f"u.{BOB_UID}")
    finally:
        app.close()


def test_sub_org_member_removal_is_refused_off_the_inherited_authority(
    tmp_path: Path,
) -> None:
    app, created = _sub_org_app(tmp_path)
    try:
        _repin(app, created["tailnetId"], "node-b")
        params = {"org": "group-dept", "user": f"user:{BOB_OWNER}"}

        with pytest.raises(DaemonRequestError) as refused:
            ipc_org_remove(app, params)
        assert refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"

        _repin(app, created["tailnetId"], "node-a")
        preview = ipc_org_remove(app, params)
        assert preview["phase"] == "pending-confirmation"
        _repin(app, created["tailnetId"], "node-b")
        with pytest.raises(DaemonRequestError) as refused_confirm:
            ipc_org_remove(
                app,
                {**params, "confirmed": True, "operationId": preview["operationId"]},
            )
        assert refused_confirm.value.code == "ORG_ACTION_NOT_AUTHORIZED"
    finally:
        app.close()


def test_sub_org_zero_target_confirmation_cannot_remove_a_new_seat(tmp_path: Path) -> None:
    app, created = _sub_org_app(tmp_path)
    try:
        user = f"user:{BOB_OWNER}"
        params = {"org": "group-dept", "user": user}
        preview = ipc_org_remove(app, params)
        assert preview["deviceIds"] == []
        ipc_org_invite(app, params)
        fs = app._require_orgfs_runtime().facade
        spaces = (created["spaceId"], created["aclSpaceId"])
        with pytest.raises(DaemonRequestError) as stale:
            ipc_org_remove(app, {
                **params, "confirmed": True, "operationId": preview["operationId"], "deviceIds": [],
            })
        assert stale.value.code == "REMOVAL_CONFIRMATION_STALE"
        assert all(user in {row.user for row in fs.members(space_id)} for space_id in spaces)
        fresh = confirm_ipc_removal(ipc_org_remove, app, params)
        assert fresh["phase"] == "complete"
        assert fresh["operationId"] != preview["operationId"]
        assert fresh["tailnetUnchanged"] is True
        assert all(user not in {row.user for row in fs.members(space_id)} for space_id in spaces)
        assert all(op != "member-revoke" for op, _ in app._forwarding_supervisor.calls)
    finally:
        app.close()


def test_sub_org_roster_write_gate_fails_closed_without_the_inherited_row(
    tmp_path: Path,
) -> None:
    app, created = _sub_org_app(tmp_path)
    try:
        app._forwarding_supervisor.tailnets.pop(created["tailnetId"])

        with pytest.raises(OrgNetworkError) as refused:
            _build_service(app).require_roster_write_authority(
                "group-dept", created["spaceId"]
            )
        assert refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"
    finally:
        app.close()
