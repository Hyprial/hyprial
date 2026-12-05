"""OC2: per-org OrgCellActor lifecycle, owner-writable vs member-readonly roster."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier, Event, RLock
from types import SimpleNamespace
from typing import Any

import pytest

from mobe.core.app.composition.actors import ActorHostRegistry
from mobe.core.app.composition.cells import cell_runtime, close_cell_runtime
from mobe.core.domain.cells.kinds.org.network import ipc
from mobe.core.domain.cells.kinds.org.cell_actor import (
    OrgCellActorRegistry,
    OrgMemberWrite,
    ensure_org_cell_actors,
    org_cell_actors,
    read_org_roster,
)
from mobe.core.domain.cells.kinds.org.cell_actor import registry as actor_registry
from mobe.core.domain.cells.kinds.org.cell_actor.actor import OrgCellActor, _RunCommand
from mobe.core.domain.cells.kinds.org.cell_actor.sync import _normalize_devices
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.kinds.org.network.ipc import (
    ipc_org_create,
    ipc_org_invite,
    ipc_org_join,
    ipc_org_leave,
    ipc_org_list,
    ipc_org_network,
    ipc_org_remove,
    process_leave_requests_for_app,
    publish_self_for_app,
)
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.domain.cells.kinds.org.network.state import read_left_orgs
from mobe.core.domain.cells.kinds.org.network.tailnet import TailnetLifecycle
from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.core.edge.adapters.storage.replicated_spaces import LocalOrgFs
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError
from mobe.core.domain.cells.kinds.user.device import DeviceRecord, address_path, write_device_record
from mobe.kernel import ActorCell, AdmissionResult, DaemonRequestError, atomic_json_write, keyed_cell_id
from tests.daemon.cells.runtime.cell_runtime_support import uid_for
from tests.daemon.org.cell_actor.replica_support import link_replicas
from tests.support.tailnet_membership import (
    FakeMembershipSidecar,
    confirm_ipc_removal,
    key,
)

ALICE_OWNER = "alice@example.com"
BOB_OWNER = "bob@example.com"
ALICE_UID = uid_for(f"user:{ALICE_OWNER}")
BOB_UID = uid_for(f"user:{BOB_OWNER}")
ALICE_DEVICE_UID = "a" * 12 + "4" + "a" * 3 + "8" + "a" * 15
BOB_DEVICE_UID = "b" * 12 + "4" + "b" * 3 + "8" + "b" * 15


class _OrgApp:
    """Isolated daemon-shaped application fixture with ActorHostRegistry and CellRuntime."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        owner: str,
        user_id: str,
        node_id: str,
        device_uid: str,
        runtime: Any = None,
        sidecar: FakeMembershipSidecar | None = None,
    ) -> None:
        self.mobe_home = tmp_path / f"home-{node_id}"
        self.mobe_home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_dir = self.mobe_home / "state"
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.owner = owner
        self.user_id = user_id
        self.user_issuer = "https://login.example.com"
        atomic_json_write(self.mobe_home / "settings.json", {
            "homeAccount": {"owner": owner, "userId": user_id, "issuer": self.user_issuer},
        })
        self.node_id = node_id
        self._runtime = runtime or SimpleNamespace(
            facade=LocalOrgFs(author=f"user:{owner}")
        )
        self._owns_orgfs = runtime is None
        self._forwarding_supervisor = sidecar or FakeMembershipSidecar(
            owner=owner, device_id=node_id, now_ms=None
        )
        self._forwarding_supervisor.endpoints = lambda: None
        self._actor_hosts = ActorHostRegistry()
        self.agents = SimpleNamespace(list=lambda: ())
        self.events: list[tuple[str, str, dict[str, Any]]] = []
        write_device_record(
            self.mobe_home,
            DeviceRecord(
                device_id=node_id,
                owner=owner,
                server_public=key(f"server-{node_id}"),
                client_public=key(f"client-{node_id}"),
                device_uid=device_uid,
                name=f"machine-{node_id}",
            ),
        )
        address_path(self.mobe_home).write_text(
            f"tcp://127.0.0.1:{7447 if node_id == 'node-a' else 7448}#psk-{node_id}",
            encoding="utf-8",
        )

    def _require_orgfs_runtime(self) -> Any:
        return self._runtime

    def _start_forwarding_supervisor(self) -> None:
        pass

    def _await_forwarding_reconcile(self, _reason: str, **_kwargs: Any) -> None:
        pass

    def _request_forwarding_reconcile(self, _reason: str, **_fields: Any) -> bool:
        return True

    def _forwarding_status_json(self) -> dict[str, Any]:
        return {"policy": "auto", "peers": []}

    def _log(self, level: str, domain: str, event: str, **fields: Any) -> None:
        self.events.append((level, f"{domain}.{event}", fields))

    def close(self) -> None:
        close_cell_runtime(self)
        self._actor_hosts.shutdown()


def test_owner_org_cell_actor_writes_and_updates_org_cell_roster(tmp_path: Path) -> None:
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

        registry = org_cell_actors(app)
        assert isinstance(registry, OrgCellActorRegistry)
        actor = registry.for_org("group-acme")
        snapshot = actor.snapshot()
        assert snapshot.org == "group-acme"
        assert snapshot.role == "owner"
        assert snapshot.writable is True
        assert snapshot.retired is False

        engine_host = app._actor_hosts.host_for("org-cell")
        assert engine_host.find("org-cell", "group-acme") is not None

        runtime = cell_runtime(app)
        assert runtime is not None
        cell_id = keyed_cell_id("org", runtime.identity.authority, space_id)
        cell = runtime.lookup(cell_id)
        assert cell is not None
        assert cell.kind == "org"
        assert cell.scope.org == "group-acme"
        assert cell.param("org.members")[f"u.{ALICE_UID}"]["username"] == ALICE_OWNER

        updated = actor.upsert_member(
            OrgMemberWrite(
                uid_ref=f"u.{BOB_UID}",
                username=BOB_OWNER,
                role="member",
                invited_by=f"u.{ALICE_UID}",
                joined_at_ms=2_000,
                devices=(
                    {
                        "deviceUid": f"d.{BOB_DEVICE_UID}",
                        "keyId": None,
                        "publicKey": None,
                        "verifiedAtMs": 2_000,
                    },
                ),
            )
        )
        assert updated.has_member(f"u.{BOB_UID}")
        roster = actor.roster()
        assert roster.writable is True
        assert roster.source == "org-cell"
        assert {member.username for member in roster.members} == {ALICE_OWNER}

        ipc_org_invite(app, {"org": "group-acme", "user": f"user:{BOB_OWNER}"})
        assert {member.username for member in actor.roster().members} == {ALICE_OWNER, BOB_OWNER}
        removed = confirm_ipc_removal(
            ipc_org_remove,
            app,
            {"org": "group-acme", "user": f"user:{BOB_OWNER}"},
        )
        assert removed["phase"] == "complete"
        after_remove = runtime.lookup(cell_id)
        assert after_remove is not None
        assert not after_remove.has_member(f"u.{BOB_UID}")
    finally:
        app.close()


def test_owner_roster_keys_survive_reopen_and_n1_seed(tmp_path: Path) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        created = ipc_org_create(app, {"org": "group-acme"})
        master = key("master-bob")
        server = key("server-bob")
        org_cell_actors(app).for_org("group-acme").upsert_member(
            OrgMemberWrite(
                uid_ref=f"u.{BOB_UID}",
                username=BOB_OWNER,
                devices=({
                    "deviceUid": f"d.{BOB_DEVICE_UID}",
                    "keyId": None,
                    "publicKey": None,
                    "masterPublic": master,
                    "serverPublic": server,
                    "verifiedAtMs": 1,
                },),
            )
        )
        runtime = cell_runtime(app)
        cell = runtime.lookup(keyed_cell_id("org", runtime.identity.authority, created["spaceId"]))
        entry = cell.param("org.members")[f"u.{BOB_UID}"]["devices"][0]
        assert entry["masterPublic"] == master
        assert entry["serverPublic"] == server
        seeded = TailnetLifecycle._seed_members(
            {f"u.{BOB_UID}": {"username": BOB_OWNER, "devices": [entry]}},
            SimpleNamespace(owner=ALICE_OWNER, device_id="node-a", client_public=key("client-a"), server_public=key("server-a")),
            "tcp://127.0.0.1:7447",
        )
        assert seeded[0]["masterPublic"] == master
        assert seeded[0]["serverPublic"] == server
    finally:
        app.close()


def test_member_machine_org_cell_actor_is_readonly_and_does_not_hold_cells_for_others(
    tmp_path: Path,
) -> None:
    alice_app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    bob_runtime = SimpleNamespace(facade=LocalOrgFs(author=f"user:{BOB_OWNER}"))
    bob_app = _OrgApp(
        tmp_path,
        owner=BOB_OWNER,
        user_id=BOB_UID,
        node_id="node-b",
        device_uid=BOB_DEVICE_UID,
        runtime=bob_runtime,
        sidecar=alice_app._forwarding_supervisor.for_device(BOB_OWNER, "node-b"),
    )
    try:
        space_id = ipc_org_create(alice_app, {"org": "group-acme"})["spaceId"]
        invited = ipc_org_invite(alice_app, {"org": "group-acme", "user": f"user:{BOB_OWNER}"})

        link_replicas(alice_app, bob_app)

        joined = ipc_org_join(bob_app, {"link": invited["link"]})
        assert joined["org"] == "group-acme"
        bob_device = f"directory/devices/{BOB_OWNER}/node-b.json"
        assert alice_app._runtime.facade.document_authors(space_id, bob_device) == (
            f"user:{BOB_OWNER}",
        )

        bob_actors = org_cell_actors(bob_app)
        assert bob_actors is not None
        bob_actor = bob_actors.for_org("group-acme")
        snapshot = bob_actor.snapshot()
        assert snapshot.role == "member"
        assert snapshot.writable is False

        roster = bob_actor.roster()
        assert roster.writable is False
        assert roster.role == "member"
        assert any(member.username == ALICE_OWNER for member in roster.members)

        with pytest.raises(OrgNetworkError) as write_refused:
            bob_actor.upsert_member(
                OrgMemberWrite(
                    uid_ref=f"u.{BOB_UID}",
                    username=BOB_OWNER,
                    role="member",
                    invited_by=f"u.{ALICE_UID}",
                    joined_at_ms=2_000,
                    devices=(
                        {
                            "deviceUid": f"d.{BOB_DEVICE_UID}",
                            "keyId": None,
                            "publicKey": None,
                            "verifiedAtMs": 2_000,
                        },
                    ),
                )
            )
        assert write_refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"

        with pytest.raises(OrgNetworkError) as delete_refused:
            bob_actor.remove_member(f"u.{ALICE_UID}")
        assert delete_refused.value.code == "ORG_ACTION_NOT_AUTHORIZED"

        assert getattr(bob_app, "_cell_runtime", None) is None
        bob_cell_runtime = cell_runtime(bob_app)
        assert bob_cell_runtime is not None
        assert bob_cell_runtime.index().of_kind("org") == ()

        publish_outcome = publish_self_for_app(bob_app)
        assert publish_outcome["errors"] == []
        leave_outcome = process_leave_requests_for_app(bob_app)
        assert leave_outcome == {"processed": [], "skipped": []}

        left = confirm_ipc_removal(ipc_org_leave, bob_app, {"org": "group-acme"})
        assert left["phase"] == "complete"
        assert "group-acme" not in bob_actors.snapshots()
        assert bob_app._actor_hosts.host_for("org-cell").find("org-cell", "group-acme") is None
        assert [row["org"] for row in ipc_org_list(bob_app, {})["orgs"]] == []
    finally:
        bob_app.close()
        alice_app.close()


@pytest.fixture
def joined_org(tmp_path: Path):
    alice_app = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID, node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    bob_app = _OrgApp(
        tmp_path, owner=BOB_OWNER, user_id=BOB_UID, node_id="node-b",
        device_uid=BOB_DEVICE_UID,
        sidecar=alice_app._forwarding_supervisor.for_device(BOB_OWNER, "node-b"),
    )
    try:
        org = "group-acme"
        space_id = ipc_org_create(alice_app, {"org": org})["spaceId"]
        link = ipc_org_invite(alice_app, {"org": org, "user": f"user:{BOB_OWNER}"})["link"]
        link_replicas(alice_app, bob_app)
        ipc_org_join(bob_app, {"link": link})
        yield alice_app, bob_app, org, space_id
    finally:
        bob_app.close()
        alice_app.close()


@pytest.mark.parametrize("outcome", ["native-tail", "accepted-command", "budget-exhausted"])
def test_confirmed_leave_waits_for_native_retirement(joined_org, monkeypatch, outcome):
    inviter, app, org, _ = joined_org
    queued = outcome != "native-tail"
    deferred = outcome == "budget-exhausted"
    registry = org_cell_actors(app)
    actor = registry.for_org(org)
    cell = actor._cell
    host = app._actor_hosts.host_for("org-cell")
    preview = ipc_org_leave(app, {"org": org, "confirmed": False})
    params = {"org": org, "confirmed": True, "operationId": preview["operationId"],
              "deviceIds": list(preview["deviceIds"])}
    leaving, settle, release_tail, advancing, draining = (Event() for _ in range(5))
    admitted, executing, release_command = (Event() for _ in range(3))
    tell = ActorCell.tell
    drain = ActorCell.drain
    commits = []
    notifications = []
    monkeypatch.setattr(app, "_request_forwarding_reconcile", lambda reason, **fields: notifications.append(reason))
    if deferred:
        monkeypatch.setattr(actor, "_stop_timeout_s", 0.15)
        monkeypatch.setattr(actor_registry, "DEFAULT_STOP_TIMEOUT_S", 0.2)
        retry_link = ipc_org_invite(inviter, {"org": org, "user": BOB_OWNER})["link"]

    class PausedCompletion(Event):
        def set(self):
            commits.append(org)
            leaving.set()
            assert settle.wait(4)
            super().set()
            assert release_tail.wait(4)

    def later_command():
        executing.set()
        assert release_command.wait(4)
        return "done"

    def observe_tell(target, message):
        if target is cell and message.fn.__qualname__ == "OrgCellActor.org_leave.<locals>._op":
            message.done = PausedCompletion()
        result = tell(target, message)
        if target is cell and message.fn is later_command:
            assert result is AdmissionResult.ACCEPTED
            admitted.set()
        return result

    def observe_drain(target, timeout):
        if target is cell:
            draining.set()
            advancing.set()
        return drain(target, timeout)

    monkeypatch.setattr(ActorCell, "tell", observe_tell)
    monkeypatch.setattr(ActorCell, "drain", observe_drain)
    with ThreadPoolExecutor(max_workers=3) as pool:
        leave = pool.submit(ipc_org_leave, app, params)
        leave.add_done_callback(lambda _future: advancing.set())
        try:
            assert leaving.wait(3)
            assert cell.snapshot().in_flight == 1
            if queued:
                command = pool.submit(actor._dispatch, later_command)
                assert admitted.wait(3)
                assert cell.snapshot().queued == 1
            settle.set()
            assert advancing.wait(3)
            assert draining.is_set()
            assert notifications == ["org-leave"]
            assert host.find("org-cell", org).handle == cell.handle
            other = pool.submit(registry.for_org, "group-other")
            assert other.result(timeout=2).org == "group-other"
            if deferred:
                assert leave.result(timeout=2)["phase"] == "complete"
                assert org in read_left_orgs(app.mobe_home)
                assert registry._retirement_worker is not None
                assert host.find("org-cell", org).handle == cell.handle
                with pytest.raises(DaemonRequestError) as unavailable:
                    METHOD_REGISTRY.invoke(app, "org.join", {"link": retry_link})
                assert (unavailable.value.code, unavailable.value.data) == ("unavailable", None)
            else:
                assert not leave.done()
            release_tail.set()
            if queued:
                assert executing.wait(3)
                assert leave.done() is deferred
                assert host.find("org-cell", org).handle == cell.handle
        finally:
            settle.set()
            release_tail.set()
            release_command.set()
        if queued:
            assert command.result(timeout=3) == "done"
        assert leave.result(timeout=3)["phase"] == "complete"
    assert commits == [org]
    assert notifications == ["org-leave"]
    if deferred:
        with registry._changed:
            assert registry._changed.wait_for(
                lambda: registry._retirement_worker is None,
                timeout=3,
            )
    assert org not in registry.snapshots()
    assert host.find("org-cell", org) is None
    assert [row["org"] for row in ipc_org_list(app, {})["orgs"]] == []
    if deferred:
        replacement = registry.for_org(org)
        assert replacement._cell.handle != cell.handle
        with registry.retire_after_leave(actor):
            pass
        assert registry.for_org(org) is replacement
        assert host.find("org-cell", org).handle == replacement._cell.handle


@pytest.mark.parametrize("side", ["owner", "replica"])
def test_roster_uses_active_directory_members(joined_org, monkeypatch: pytest.MonkeyPatch, side: str) -> None:
    alice_app, bob_app, org, space_id = joined_org
    fs = alice_app._runtime.facade
    carol_ref = f"u.{uid_for('user:carol@example.com')}"
    fs.invite(space_id, f"user:{carol_ref}", "ro")
    bob_ref = f"u.{BOB_UID}"
    alice_actor = org_cell_actors(alice_app).for_org(org)
    alice_actor.upsert_member(OrgMemberWrite(
        uid_ref=bob_ref, username=BOB_OWNER,
        devices=({"deviceUid": f"d.{BOB_DEVICE_UID}", "verifiedAtMs": 1},),
    ))
    app = alice_app if side == "owner" else bob_app
    actor = org_cell_actors(app).for_org(org)
    roster = actor.roster()
    carol = next(member for member in roster.members if member.uid_ref == carol_ref)
    bob = next(member for member in roster.members if member.username == BOB_OWNER)
    assert carol.role == "member"
    assert carol.devices == ()
    assert bob.uid_ref == (None if side == "owner" else bob_ref)
    assert bob.devices[0]["deviceUid"] == f"d.{BOB_DEVICE_UID}"

    stale_devices = OrgFsDirectoryStore(fs).list_devices(org)
    assert any(dev.device_uid == BOB_DEVICE_UID for dev in stale_devices)
    bob_sidecar_row = alice_app._forwarding_supervisor.tailnets[space_id]["members"]["node-b"]
    monkeypatch.setitem(bob_sidecar_row, "state", "tombstone")
    roster = actor.roster()
    assert roster.source == ("org-cell" if side == "owner" else "orgfs-readonly")
    bob = next(member for member in roster.members if member.username == BOB_OWNER)
    assert bob.devices == ()
    assert any(dev.device_uid == BOB_DEVICE_UID for dev in OrgFsDirectoryStore(fs).list_devices(org))

    fs.remove_member(space_id, f"user:{BOB_OWNER}")
    monkeypatch.setattr(OrgFsDirectoryStore, "list_devices", lambda _store, _org: stale_devices)
    roster = actor.roster()
    assert roster.source == ("org-cell" if side == "owner" else "orgfs-readonly")
    assert all(member.username != BOB_OWNER and member.uid_ref != bob_ref for member in roster.members)
    assert roster.role == ("owner" if side == "owner" else None)
    listing = ipc_org_list(app, {})
    row = next(row for row in listing["orgs"] if row["spaceId"] == space_id)
    assert (row["role"], row["state"], listing["leftOrgs"]) == (roster.role, "active", [])


def test_roster_reads_bound_space_when_another_space_has_the_same_name() -> None:
    fs = LocalOrgFs(author=f"user:{ALICE_OWNER}")
    org = "group-acme"
    other = fs.create_space(org)
    fs.invite(other.space_id, f"user:{BOB_OWNER}")
    bound = fs.create_space(org)
    carol_ref = f"u.{uid_for('user:carol@example.com')}"
    fs.invite(bound.space_id, f"user:{carol_ref}")
    app = SimpleNamespace(_require_orgfs_runtime=lambda: SimpleNamespace(facade=fs))

    roster = read_org_roster(
        app, org=org, space_id=bound.space_id, role=None, writable=False, store=None,
    )
    assert {(member.uid_ref, member.username) for member in roster.members} == {
        (None, ALICE_OWNER), (carol_ref, carol_ref),
    }


def test_roster_maps_only_the_committed_legacy_local_owner(tmp_path: Path) -> None:
    app = _OrgApp(
        tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID, node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        atomic_json_write(app.mobe_home / "settings.json", {
            "homeAccount": {"owner": ALICE_OWNER, "userId": ALICE_UID, "issuer": app.user_issuer},
            "username": BOB_OWNER,
        })
        org = "group-acme"
        space_id = ipc_org_create(app, {"org": org})["spaceId"]
        fs = app._runtime.facade
        fs.invite(space_id, f"user:u.{ALICE_UID}", "ro")
        fs.invite(space_id, f"user:{BOB_OWNER}", "ro")
        roster = org_cell_actors(app).for_org(org).roster()
        assert {(member.uid_ref, member.role) for member in roster.members} == {
            (f"u.{ALICE_UID}", "owner"), (None, "member"),
        }
    finally:
        app.close()


@pytest.mark.parametrize("mismatch", ["issuer", "subject"])
@pytest.mark.parametrize("side", ["owner", "replica"])
def test_roster_rejects_unbound_local_legacy_name(joined_org, mismatch: str, side: str) -> None:
    alice_app, bob_app, org, _space_id = joined_org
    app = alice_app if side == "owner" else bob_app
    actor = org_cell_actors(app).for_org(org)
    assert actor.roster().role == ("owner" if side == "owner" else "member")
    atomic_json_write(app.mobe_home / "settings.json", {
        "homeAccount": {
            "owner": app.owner,
            "userId": app.user_id if mismatch == "issuer" else uid_for("user:other"),
            "issuer": "https://other.example.com" if mismatch == "issuer" else app.user_issuer,
        },
    })
    roster = actor.roster()
    assert roster.role is None
    assert roster.writable is False
    snapshot = actor.snapshot()
    assert snapshot.role is None
    assert snapshot.writable is False
    assert next(member for member in roster.members if member.username == app.owner).uid_ref is None


@pytest.mark.parametrize("side", ["owner", "replica"])
def test_roster_surfaces_member_table_read_failure(
    joined_org, monkeypatch: pytest.MonkeyPatch, side: str,
) -> None:
    alice_app, bob_app, org, space_id = joined_org
    app = alice_app if side == "owner" else bob_app
    actor = org_cell_actors(app).for_org(org)
    fs = app._runtime.facade
    assert OrgFsDirectoryStore(bob_app._runtime.facade).remove_device(org, "node-b", owner=BOB_OWNER)
    before = actor.roster()
    assert before.source == ("org-cell" if side == "owner" else "orgfs-readonly")
    assert next(member for member in before.members if member.username == BOB_OWNER).devices == ()
    listing = ipc_org_list(app, {})
    row = next(row for row in listing["orgs"] if row["spaceId"] == space_id)
    expected_role = "owner" if side == "owner" else "member"
    assert (row["role"], row["state"], listing["leftOrgs"]) == (expected_role, "active", [])
    original = fs.members

    def unavailable(requested: str):
        if requested == space_id:
            raise OrgFsError("unavailable", {"spaceId": space_id})
        return original(requested)

    monkeypatch.setattr(fs, "members", unavailable)
    with pytest.raises(OrgNetworkError) as raised:
        actor.roster()
    assert raised.value.code == "ORG_CELL_UNAVAILABLE"
    assert isinstance(raised.value.__cause__, OrgFsError)
    assert raised.value.__cause__.code == "unavailable"

    with pytest.raises(DaemonRequestError) as listing_error:
        ipc_org_list(app, {})
    assert listing_error.value.code == "unavailable"
    assert listing_error.value.data == {"spaceId": space_id}


def test_roster_device_normalization_preserves_empty_list() -> None:
    assert _normalize_devices((), now_ms=1) == []


def test_actor_registry_never_retains_unknown_or_foreign_orgs(tmp_path: Path) -> None:
    app = _OrgApp(
        tmp_path,
        owner=ALICE_OWNER,
        user_id=ALICE_UID,
        node_id="node-a",
        device_uid=ALICE_DEVICE_UID,
    )
    try:
        with pytest.raises(DaemonRequestError) as raised:
            ipc_org_network(app, {"org": "group-missing"})
        assert raised.value.code == "unknown-space"
        actors = ensure_org_cell_actors(app)
        assert actors.snapshots() == {}
        assert app._actor_hosts.host_for("org-cell").find("org-cell", "group-missing") is None
    finally:
        app.close()


@pytest.mark.parametrize("concurrency", ["solo", "borrowed", "queued", "accepted-after-timeout", "budget-exhausted"])
def test_unknown_network_retires_only_its_own_native_tail(tmp_path, monkeypatch, concurrency):
    org = "group-missing"
    app = _OrgApp(tmp_path, owner=ALICE_OWNER, user_id=ALICE_UID, node_id="node-a", device_uid=ALICE_DEVICE_UID)
    registry = ensure_org_cell_actors(app)
    host = app._actor_hosts.host_for("org-cell")
    started, caller_waiting, run_network, settling, settle = (Event() for _ in range(5))
    release_tail, advancing, draining, extra_ran = (Event() for _ in range(4))
    accepted = []
    receive, tell, drain = OrgCellActor._receive, ActorCell.tell, ActorCell.drain

    class PausedCompletion(Event):
        def wait(self, timeout=None):
            caller_waiting.set()
            return super().wait(timeout)

        def set(self):
            settling.set()
            assert settle.wait(4)
            super().set()
            assert release_tail.wait(4)

    def is_network(message):
        return message.fn.__qualname__ == "OrgCellActor.org_network.<locals>._op"

    def hold_body(target, message):
        if target is actor and is_network(message):
            started.set()
            assert run_network.wait(4)
        return receive(target, message)

    def hold_completion(target, message):
        if target is cell and is_network(message):
            message.done = PausedCompletion()
        outcome = tell(target, message)
        if target is cell and not is_network(message) and outcome is AdmissionResult.ACCEPTED:
            accepted.append(message)
        return outcome

    def observe_drain(target, timeout):
        if target is cell:
            assert timeout == actor._stop_timeout_s
            draining.set()
            advancing.set()
        return drain(target, timeout)

    monkeypatch.setattr(OrgCellActor, "_receive", hold_body)
    actor = registry.for_org(org)
    cell = actor._cell
    if concurrency == "budget-exhausted":
        monkeypatch.setattr(actor, "_stop_timeout_s", 0.15)
        monkeypatch.setattr(actor_registry, "DEFAULT_STOP_TIMEOUT_S", 0.25)
    monkeypatch.setattr(ActorCell, "tell", hold_completion)
    monkeypatch.setattr(ActorCell, "drain", observe_drain)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            request = pool.submit(ipc_org_network, app, {"org": org})
            request.add_done_callback(lambda _request: advancing.set())
            try:
                assert started.wait(3) and caller_waiting.wait(3)
                with (registry.use_org(org) if concurrency == "borrowed" else nullcontext(actor)) as held:
                    assert held is actor
                    if concurrency == "queued":
                        queued = _RunCommand(fn=extra_ran.set)
                        assert cell.tell(queued) is AdmissionResult.ACCEPTED
                        assert cell.snapshot().queued == 1
                    if concurrency == "accepted-after-timeout":
                        with monkeypatch.context() as patch:
                            patch.setattr(actor, "_call_timeout_s", 0.1)
                            extra = pool.submit(actor._dispatch, extra_ran.set)
                            with pytest.raises(OrgNetworkError) as expired:
                                extra.result(timeout=2)
                            assert expired.value.code == "ORG_ACTOR_TIMEOUT"
                        assert cell.snapshot().queued == 1 and not extra_ran.is_set()
                    assert org in registry.reconcile()
                    assert host.find("org-cell", org).handle == cell.handle
                    run_network.set()
                    assert settling.wait(3)
                    assert cell.snapshot().in_flight == 1
                    settle.set()
                    assert advancing.wait(3)
                    if concurrency == "solo" and draining.is_set():
                        assert not request.done()
                        assert host.find("org-cell", org).handle == cell.handle
                        assert pool.submit(registry.for_org, "group-other").result(timeout=2).org == "group-other"
                        release_tail.set()
                    if concurrency == "budget-exhausted":
                        with pytest.raises(DaemonRequestError) as original:
                            request.result(timeout=2)
                        assert original.value.code == "unknown-space"
                        assert str(original.value) == "unknown-space"
                        assert original.value.data == {"org": org, "space": org}
                        assert draining.is_set() and cell.snapshot().in_flight == 1
                        assert registry._retirement_worker is not None
                        assert host.find("org-cell", org).handle == cell.handle
                        with pytest.raises(OrgNetworkError) as unavailable:
                            registry.for_org(org)
                        assert unavailable.value.code == "unavailable"
                        release_tail.set()
                        with registry._changed:
                            assert registry._changed.wait_for(lambda: org not in registry._actors, timeout=3)
                        assert host.find("org-cell", org) is None
                        replacement = registry.for_org(org)
                        assert replacement._cell.handle != cell.handle
                        with registry._changed:
                            assert registry._changed.wait_for(lambda: registry._retirement_worker is None, timeout=3)
                        assert registry.for_org(org) is replacement
                        return
                    with pytest.raises(DaemonRequestError) as failed:
                        request.result(timeout=3)
                    assert failed.value.code == "unknown-space"
                    if concurrency == "solo":
                        assert org not in registry.snapshots()
                        assert host.find("org-cell", org) is None
                        replacement = registry.for_org(org)
                        assert replacement is not actor
                        assert replacement._cell.handle != cell.handle
                    else:
                        assert not draining.is_set()
                        assert registry.for_org(org) is actor
                        assert host.find("org-cell", org).handle == cell.handle
                        release_tail.set()
                        if concurrency in {"queued", "accepted-after-timeout"}:
                            assert len(accepted) == 1 and accepted[0].done.wait(3)
                            assert extra_ran.is_set() and accepted[0].error is None
            finally:
                run_network.set()
                settle.set()
                release_tail.set()
    finally:
        app.close()


class _Service:
    def __init__(self, *, mode: str) -> None:
        self.mode = mode
        self.revision = 0
        self.calls: list[tuple[str, int]] = []

    def leave_request_orgs(self) -> tuple[str, ...]:
        return ("group-acme",)

    def process_leave_requests(self, org: str | None = None) -> dict[str, list[Any]]:
        if org is None:
            raise AssertionError("maintenance bypassed the org actor")
        self.revision += 1
        self.calls.append((f"leave:{org}", self.revision))
        return {"processed": [], "skipped": []}

    def repair_candidates(self) -> list[dict[str, Any]]:
        return [{"org": "group-acme", "repairable": True}]

    def repair(self, org: str | None = None, *, apply: bool = False) -> dict[str, Any]:
        if org is None:
            raise AssertionError("bulk repair bypassed the org actor")
        self.revision += 1
        self.calls.append((f"repair:{org}", self.revision))
        return {"apply": apply, "candidates": [], "repaired": [{"org": org}]}


class _Actor:
    def __init__(self, service: _Service) -> None:
        self.service = service
        self.lock = RLock()
        self.entered = Event()
        self.release = Event()
        self.barrier: Barrier | None = None

    def org_process_leave_requests(self) -> dict[str, list[Any]]:
        with self.lock:
            self.entered.set()
            if self.barrier is not None:
                self.barrier.wait()
            self.release.wait(2)
            return self.service.process_leave_requests("group-acme")

    def org_repair(self, *, apply: bool = False) -> dict[str, Any]:
        with self.lock:
            self.entered.set()
            if self.barrier is not None:
                self.barrier.wait()
            self.release.wait(2)
            return self.service.repair("group-acme", apply=apply)

    def org_invite(self, _user: str) -> dict[str, Any]:
        with self.lock:
            self.service.revision += 1
            self.service.calls.append(("invite:group-acme", self.service.revision))
            return {"org": "group-acme"}

    def org_remove(self, _user: str) -> dict[str, Any]:
        with self.lock:
            self.service.revision += 1
            self.service.calls.append(("remove:group-acme", self.service.revision))
            return {"org": "group-acme"}


class _Registry:
    def __init__(self, actor: _Actor) -> None:
        self.actor = actor

    def reconcile(self) -> dict[str, Any]:
        return {}

    def use_org(self, _org: str):
        return nullcontext(self.actor)

    def prune_if_unowned(self, _org: str) -> bool:
        return False


@pytest.fixture
def app() -> Any:
    return SimpleNamespace(_log=lambda *_args, **_kwargs: None)


def test_leave_maintenance_and_org_mutation_share_actor_barrier(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _Service(mode="leave")
    actor = _Actor(service)
    registry = _Registry(actor)
    monkeypatch.setattr(ipc, "_build_service", lambda _app: service)
    monkeypatch.setattr(ipc, "ensure_org_cell_actors", lambda _app, **_kwargs: registry)
    start = Barrier(2)
    actor.barrier = start

    def maintenance() -> dict[str, Any]:
        return ipc.process_leave_requests_for_app(app)

    def mutation() -> dict[str, Any]:
        start.wait()
        actor.org_invite("user:bob@example")
        return {"ok": True}

    with ThreadPoolExecutor(max_workers=2) as pool:
        maintenance_future = pool.submit(maintenance)
        assert actor.entered.wait(2)
        mutation_future = pool.submit(mutation)
        actor.release.set()
        assert maintenance_future.result() == {"processed": [], "skipped": []}
        assert mutation_future.result() == {"ok": True}

    assert service.calls == [("leave:group-acme", 1), ("invite:group-acme", 2)]


@pytest.mark.parametrize("mutation", ["org_invite", "org_remove"])
def test_bulk_repair_and_org_mutation_share_actor_barrier(
    app: Any, mutation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _Service(mode="repair")
    actor = _Actor(service)
    registry = _Registry(actor)
    monkeypatch.setattr(ipc, "_request_service", lambda _app: service)
    monkeypatch.setattr(ipc, "_org_actors", lambda _app: registry)
    start = Barrier(2)
    actor.barrier = start

    def repair() -> dict[str, Any]:
        return ipc.ipc_org_repair(app, {"apply": True})

    def org_mutation() -> None:
        start.wait()
        getattr(actor, mutation)("user:bob@example")

    with ThreadPoolExecutor(max_workers=2) as pool:
        repair_future = pool.submit(repair)
        assert actor.entered.wait(2)
        mutation_future = pool.submit(org_mutation)
        actor.release.set()
        result = repair_future.result()
        mutation_future.result()

    assert result == {
        "apply": True,
        "candidates": [{"org": "group-acme", "repairable": True}],
        "repaired": [{"org": "group-acme"}],
    }
    assert service.calls[0] == ("repair:group-acme", 1)
    assert service.calls[1][0] == f"{mutation.removeprefix('org_')}:group-acme"
    assert service.calls[1][1] == 2
