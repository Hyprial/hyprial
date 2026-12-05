"""An invite link is issued per person: another identity holding it is refused.

Two real OrgFS runtimes on one in-memory mesh; the joiner runs the full
``OrgNetworkService.execute`` workflow. An explicit membership authority double
binds v2 redemption to the device owner before OrgFS can join. The in-memory
mesh models the already-admitted private path; this is not transport identity
or cryptographic authentication acceptance.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import pytest

from mobe.core.app.application import DaemonApplication
from mobe.core.app.application.messaging.orgfs_bridge import TailnetDeviceOwners
from mobe.core.edge.services.forwarding import slots
from mobe.core.domain.cells.kinds.org.cell_actor import ensure_org_cell_actors
from mobe.core.domain.cells.kinds.org.network import ipc
from mobe.core.domain.cells.kinds.org.network.directory import (
    InvalidDeviceQuarantine,
    OrgFsDirectoryStore,
)
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError, OrgNetworkService
from mobe.core.edge.adapters.storage.replicated_spaces.runtime import OrgFsRuntime
from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.identity import DeviceRecord, read_device_record, write_device_record
from mobe.kernel import ActorCell, ActorState, AdmissionResult, DaemonRequestError, secure_private_directory
from mobe.core.app.daemon_wiring import daemon_dependencies
from tests.support.tailnet_membership import FakeMembershipSidecar, key
from tests.support.tailnet_daemon import bind_runtime

from ..orgfs.presence.test_orgfs_rebuild_catchup import _Bus
from ..orgfs.runtime_state.support import eventually

OWNER = "owner@example"
INVITEE = "x@example"
OTHER = "y@example"
ORG = "group-acme"
# Dynamic clock: a hardcoded past NOW made the invite's +24h expiry land
# inside the test run once wall-clock passed it (intg red 2026-10-09T12:00Z).
NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MOBE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MOBE_PEER_DISCOVERY", "0")


def _home(root: Path, owner: str, device_id: str) -> Path:
    secure_private_directory(root / "state", create=True)
    write_device_record(
        root,
        DeviceRecord(
            device_id=device_id,
            owner=owner,
            server_public=key("server-" + device_id),
            client_public=key("client-" + device_id),
        ),
    )
    return root


def _service(runtime: OrgFsRuntime, home: Path, owner: str, node_id: str,
             membership: FakeMembershipSidecar) -> OrgNetworkService:
    return OrgNetworkService(
        fs=runtime.facade,
        home=home,
        node_id=node_id,
        owner=owner,
        invalid_devices=InvalidDeviceQuarantine(),
        map_peer=lambda _peer, _address: 41000,
        read_own_address=lambda: membership.local["address"],
        membership_request=membership.membership_request,
        join_timeout_seconds=0.0,
        sleep=lambda _seconds: None,
        now=lambda: NOW,
    )


class _Org:
    """An owner node that created ``ORG`` and invited ``INVITEE``."""

    def __init__(self, tmp_path: Path) -> None:
        self.bus = _Bus()
        self.runtime = OrgFsRuntime(
            tmp_path / "owner-state", node_id="node-owner", author=f"user:{OWNER}"
        )
        bind_runtime(
            self.runtime, self.bus.session("node-owner"), supplier_online=lambda _peer: True,
        )
        self.membership = FakeMembershipSidecar(owner=OWNER, device_id="node-owner", now_ms=None)
        self.runtime.bind_device_owner_hint(TailnetDeviceOwners(
            lambda: self.membership.membership_request("membership-status", {}), ttl=0,
        ))
        self.service = _service(
            self.runtime, _home(tmp_path / "owner-home", OWNER, "node-owner"),
            OWNER, "node-owner", self.membership,
        )
        created = self.service.create(ORG)
        self.space_id = created["spaceId"]
        self.acl_space_id = created["aclSpaceId"]
        self.link = self.service.invite(ORG, INVITEE)["link"]
        for mesh in self.runtime._meshes.values():
            mesh.announce()

    def member_users(self) -> dict[str, set[str]]:
        return {
            space_id: {member.user for member in self.runtime.facade.members(space_id)}
            for space_id in (self.space_id, self.acl_space_id)
        }

    def device_owners(self) -> set[str]:
        store = OrgFsDirectoryStore(self.runtime.facade)
        return {device.owner for device in store.list_devices(ORG)}


def _joiner(tmp_path: Path, org: _Org, author: str, node_id: str) -> tuple[Any, list[str]]:
    """A second node whose daemon identity is ``author``; returns its puts."""

    runtime = OrgFsRuntime(tmp_path / f"{node_id}-state", node_id=node_id, author=f"user:{author}")
    session = org.bus.session(node_id)
    puts: list[str] = []
    original_put = session.put

    def recording_put(key: str, payload: bytes) -> None:
        puts.append(key)
        original_put(key, payload)

    session.put = recording_put  # type: ignore[method-assign]
    bind_runtime(
        runtime, session,
        supplier_online=lambda _peer: True,
        holder_candidates=lambda: ("node-owner",),
    )
    membership = org.membership.for_device(author, node_id)
    runtime.bind_device_owner_hint(TailnetDeviceOwners(
        lambda: membership.membership_request("membership-status", {}), ttl=0,
    ))
    service = _service(runtime, _home(tmp_path / f"{node_id}-home", author, node_id),
                       author, node_id, membership)
    return (runtime, service), puts


def test_another_identity_holding_the_invitees_link_is_refused(tmp_path: Path) -> None:
    org = _Org(tmp_path)
    (runtime, service), puts = _joiner(tmp_path, org, OTHER, "node-y")
    try:
        before = org.member_users()

        with pytest.raises(OrgNetworkError) as refused:
            service.execute(org.link)

        assert refused.value.code == "INVITE_INVALID"
        held = {space.space_id for space in runtime.facade.spaces()}
        assert held.isdisjoint({org.space_id, org.acl_space_id})
        assert org.member_users() == before
        assert all(f"user:{OTHER}" not in users for users in before.values())
        assert OTHER not in org.device_owners()
        assert [key for key in puts if "/log/" in key] == []
    finally:
        runtime.close()
        org.runtime.close()


def test_the_invitee_with_the_same_link_joins(tmp_path: Path) -> None:
    """Control: the refusal above is about identity, not a broken join."""

    org = _Org(tmp_path)
    (runtime, service), _puts = _joiner(tmp_path, org, INVITEE, "node-x")
    try:
        result = service.execute(org.link)

        assert [step["kind"] for step in result["steps"]][:2] == ["connect-inviter", "join-org"]
        assert {space.space_id for space in runtime.facade.spaces()} >= {
            org.space_id,
            org.acl_space_id,
        }
    finally:
        runtime.close()
        org.runtime.close()


def test_first_join_through_two_daemon_applications(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, own_daemon_application,
) -> None:
    _assert_first_join(tmp_path, monkeypatch, own_daemon_application)


def test_join_replay_survives_reconciliation_during_actor_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, own_daemon_application,
) -> None:
    monkeypatch.setattr(DaemonApplication, "_request_forwarding_reconcile", lambda *_args, **_kwargs: True)
    _assert_first_join(tmp_path, monkeypatch, own_daemon_application, reconcile_during_replay=True)


def _assert_first_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, own_daemon_application,
    *, reconcile_during_replay: bool = False,
) -> None:
    bus = _Bus()
    authority = FakeMembershipSidecar(owner=OWNER, device_id="node-owner", now_ms=None)
    member = authority.for_device(INVITEE, "node-x")
    monkeypatch.setattr(slots, "bind_peer_slot", lambda *_args, **_kwargs: 41000)

    def assemble(sidecar: FakeMembershipSidecar) -> DaemonApplication:
        node_id, owner = sidecar.local["deviceId"], sidecar.local["owner"]
        home = _home(tmp_path / node_id, owner, node_id)
        ipc.address_path(home).write_text(sidecar.local["address"], encoding="utf-8")
        app = own_daemon_application(DaemonApplication(
            state_dir=home / "state", socket_path=home / "daemon.sock",
            mobe_home=home, node_id=node_id, owner=owner, **daemon_dependencies(),
        ))
        monkeypatch.setattr(app, "_forwarding_supervisor", SimpleNamespace(
            membership_request=sidecar.membership_request, endpoints=lambda: None,
            close=lambda: None,
        ))
        monkeypatch.setattr(app, "_start_forwarding_supervisor", lambda: None)
        monkeypatch.setattr(app, "_await_forwarding_reconcile", lambda *_args, **_kwargs: None)
        bind_runtime(
            app._require_orgfs_runtime(), bus.session(node_id),
            supplier_online=lambda _peer: True, holder_candidates=lambda: ("node-owner",),
        )
        return app

    inviter, invitee = assemble(authority), assemble(member)
    inviter_runtime = inviter._require_orgfs_runtime()
    invitee_fs = invitee._require_orgfs_runtime().facade
    assert not invitee_fs.spaces()
    created = METHOD_REGISTRY.invoke(inviter, "org.create", {"org": ORG})
    link = METHOD_REGISTRY.invoke(inviter, "org.invite", {"org": ORG, "user": INVITEE})["link"]
    for mesh in inviter_runtime._meshes.values():
        mesh.announce()

    params = {"link": link}
    with pytest.raises(DaemonRequestError) as wrong_recipient:
        METHOD_REGISTRY.invoke(inviter, "org.join", params)
    assert (wrong_recipient.value.code, wrong_recipient.value.data) == ("INVITE_INVALID", None)

    device = read_device_record(invitee.mobe_home)
    assert device is not None
    marker = "synthetic-device-identity-marker"
    for mismatch in (replace(device, owner=marker), replace(device, device_id=marker)):
        write_device_record(invitee.mobe_home, mismatch)
        with pytest.raises(DaemonRequestError) as conflict:
            METHOD_REGISTRY.invoke(invitee, "org.join", params)
        assert (conflict.value.code, conflict.value.data) == ("IDENTITY_CONFLICT", None)
        assert str(conflict.value) == "local device does not match the signed-in identity"
    write_device_record(invitee.mobe_home, device)
    assert [op for op, _params in member.calls if op == "invite-redeem"] == []
    assert not invitee_fs.spaces()

    joined = METHOD_REGISTRY.invoke(invitee, "org.join", params)
    assert joined["spaceId"] == created["spaceId"]
    assert [(step["kind"], step["ok"]) for step in joined["steps"]] == [
        ("connect-inviter", True), ("join-org", True),
        ("register-device", True), ("connect-members", True),
    ]
    assert joined["steps"][2]["detail"] == "registered this device in the org directory"
    for space, mode in (("spaceId", "rw"), ("aclSpaceId", "ro")):
        assert any(
            entry.user == f"user:{INVITEE}" and entry.mode == mode
            for entry in invitee_fs.members(created[space])
        )
    device_doc = f"directory/devices/{INVITEE}/{invitee.node_id}.json"
    eventually(lambda: inviter_runtime.facade.stat(created["spaceId"], device_doc))
    inviter_runtime.await_text(created["spaceId"], device_doc, timeout=5)
    rows = OrgFsDirectoryStore(inviter_runtime.facade).list_devices(ORG)
    (row,) = [entry for entry in rows if entry.owner == INVITEE and entry.device_id == invitee.node_id]
    assert (row.client_public, row.server_public) == (device.client_public, device.server_public)

    if reconcile_during_replay:
        _assert_replay_during_reconcile(invitee, params, monkeypatch)
    with pytest.raises(DaemonRequestError) as replayed:
        METHOD_REGISTRY.invoke(invitee, "org.join", params)
    assert (replayed.value.code, replayed.value.data) == ("INVITE_CONSUMED", None)
    assert [op for op, _params in member.calls].count("invite-redeem") == 1


def _assert_replay_during_reconcile(invitee, params, monkeypatch: pytest.MonkeyPatch) -> None:
    actors = ensure_org_cell_actors(invitee)
    actor = actors.for_org(ORG)
    cell = actor._cell
    assert cell is not None
    publish_entered = Event()
    release_publish = Event()
    join_admitted = Event()
    stop_entered = Event()
    real_publish = OrgNetworkService._publish_into
    real_tell = ActorCell.tell
    real_close = type(actor).close

    def delayed_publish(service, org):
        publish_entered.set()
        assert release_publish.wait(8)
        return real_publish(service, org)

    def observed_tell(target, command):
        outcome = real_tell(target, command)
        if target is cell and publish_entered.is_set():
            assert outcome is AdmissionResult.ACCEPTED
            join_admitted.set()
        return outcome

    def observed_close(target):
        if target is actor:
            stop_entered.set()
        return real_close(target)

    monkeypatch.setattr(actor, "_call_timeout_s", 4.0)
    with monkeypatch.context() as hooks:
        hooks.setattr(OrgNetworkService, "_publish_into", delayed_publish)
        hooks.setattr(ActorCell, "tell", observed_tell)
        hooks.setattr(type(actor), "close", observed_close)
        with ThreadPoolExecutor(max_workers=3) as executor:
            publishing = executor.submit(ipc.publish_self_for_app, invitee)
            try:
                assert publish_entered.wait(3)
                replay = executor.submit(METHOD_REGISTRY.invoke, invitee, "org.join", params)
                assert join_admitted.wait(3)
                assert cell.snapshot().queued == 1
                maintenance = executor.submit(actors.reconcile)

                def assert_reconciliation_reached_actor():
                    if stop_entered.is_set():
                        assert cell.snapshot().state is ActorState.STOPPING
                    else:
                        assert maintenance.done()

                eventually(assert_reconciliation_reached_actor, timeout=3)
            finally:
                release_publish.set()
            assert not publishing.result(timeout=4)["errors"]
            maintenance.result(timeout=4)
            with pytest.raises(DaemonRequestError) as replayed:
                replay.result(timeout=5)
            assert (replayed.value.code, replayed.value.data) == ("INVITE_CONSUMED", None)

    def assert_reclaimed():
        actors.reconcile()
        assert ORG not in actors.snapshots()
        assert actors._actor_host.find("org-cell", ORG) is None

    eventually(assert_reclaimed, timeout=3)
    replacement = actors.for_org(ORG)
    assert replacement._cell is not None and replacement._cell.handle != cell.handle
    assert replacement.snapshot().role is None
    assert not replacement.snapshot().writable


@pytest.mark.xfail(
    reason=(
        "known gap: the supplier trusts the self-declared requester.author "
        "(OrgFS minimal design §3.1: node names and authors are self-asserted; "
        "the node gate protects against honest nodes, not forgers).  Passes "
        "once identity is bound to the peer's authenticated device key "
        "(node-authentication card 21aafdb0)."
    ),
    raises=AssertionError,
    strict=False,
)
def test_another_identity_declaring_itself_the_invitee_is_refused(tmp_path: Path) -> None:
    """y's machine (device record y) runs its daemon as x and uses x's link."""

    org = _Org(tmp_path)
    runtime = OrgFsRuntime(
        tmp_path / "node-y-state", node_id="node-y", author=f"user:{INVITEE}"
    )
    bind_runtime(
        runtime, org.bus.session("node-y"),
        supplier_online=lambda _peer: True,
        holder_candidates=lambda: ("node-owner",),
    )
    service = _service(
        runtime, _home(tmp_path / "node-y-home", OTHER, "node-y"), INVITEE, "node-y",
        # Match real up.owner: device-record owner, not claimed daemon author.
        org.membership.for_device(OTHER, "node-y"),
    )
    try:
        # The unchanged xfail marker concerns unsigned OrgFS authors. This
        # earlier fixture denial does not prove that deeper gap is fixed.
        with pytest.raises(OrgNetworkError) as refused:
            service.execute(org.link)
        assert refused.value.code == "INVITE_INVALID"
        held = {space.space_id for space in runtime.facade.spaces()}
        assert held.isdisjoint({org.space_id, org.acl_space_id})
    finally:
        runtime.close()
        org.runtime.close()
