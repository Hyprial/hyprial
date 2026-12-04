from __future__ import annotations

import errno
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from mobe.core.runtime.agent.desired_state import DesiredState, DesiredStateStore
from mobe.core.edge.services.service_connect import ServiceManager
from mobe.core.edge.services.service_connect.models import CatalogEntry, ProtectedDevice
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, keys, maintenance
from mobe.core.domain.cells.service_grants.consumer.derive import DerivedGrant
from mobe.core.domain.cells.service_grants.consumer.keys import KeyRow, Ledger, entry_id_for_grant
from mobe.core.domain.cells.service_grants.consumer.maintenance import Snapshot, _OrgAnswer
from mobe.identity import SecretResolver
from mobe.kernel import ProcessFileLock, create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler, write_access


@pytest.fixture
def connection_world(tmp_path, monkeypatch):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    host = create_actor_host()
    store = DesiredStateStore(tmp_path / "desired.json")
    consumer = GrantConsumer(
        orgfs=None, home=tmp_path, state_dir=tmp_path, owner="reader", device_id="local",
    )
    monkeypatch.setattr(consumer, "refresh", lambda: None)
    access = tmp_path / "access.json"
    managers = []

    def start(controller, *, discovery=None):
        manager = ServiceManager(
            orgfs=None, state=store, persistence_late_result=lambda event: None,
            controller_factory=lambda: controller, scheduler=ManualScheduler(),
            access_path=access, actor_host=host, derived_source=consumer,
            service_discovery=discovery,
        )
        managers.append(manager)
        return manager

    yield SimpleNamespace(start=start, store=store, consumer=consumer, access=access)
    for manager in managers:
        assert manager.close(2.0)
    assert host.shutdown()


def _grant(grantor, device_id, grant_id):
    return DerivedGrant(
        "sample-org", grant_id, grantor,
        CatalogEntry("api", device_id, 8080, "tcp", None, None, (), "none", "example"),
        SimpleNamespace(grant=SimpleNamespace(credential=None)),
    )


def _offer(world, *grants):
    devices = tuple(ProtectedDevice(grant.device_id, "", "", 1, (8080,), True) for grant in grants)
    world.consumer._snapshot = Snapshot(grants, devices)


@pytest.mark.parametrize("restart", [False, True])
def test_connect_persists_exact_grant_and_requires_explicit_connect_for_a_new_one(connection_world, restart):
    world = connection_world
    first = _grant("first", "first-device", "sg.first")
    second = _grant("second", "second-device", "sg.second")
    _offer(world, first, second)
    controller = FakeController()
    manager = world.start(controller)
    row = manager.handle("service.connect", {"name": "api"})["service"]
    assert row["deviceId"] == first.device_id
    old_port = row["localPort"]
    [saved] = world.store.load().service_connections
    assert saved.to_json() == {
        "name": "api", "localPort": old_port,
        "grantOrigin": {"org": "sample-org", "grantor": "first", "grantId": "sg.first"},
    }
    if restart:
        assert manager.close(2.0)
        controller = FakeController()
        manager = world.start(controller)
        manager.reconcile()
        assert controller.services["api"]["deviceId"] == first.device_id
        assert controller.services["api"]["localPort"] == old_port

    _offer(world, second)
    controller.calls.clear()
    manager.reconcile()

    assert controller.services == {}
    assert controller.calls == [("unmap", "api")]
    assert world.store.load().service_connections == ()
    assert manager.handle("service.guide", {"name": "api"})["entry"]["deviceId"] == second.device_id
    assert manager.handle("service.connect", {"name": "api"})["service"]["deviceId"] == second.device_id


def test_manual_intent_survives_restart_and_unknown_intent_requires_explicit_connect(connection_world):
    world = connection_world
    manual = CatalogEntry("api", "sub2api", 8080, "tcp", 18080, None, (), "none", "example")
    write_access(world.access)
    world.store.save(DesiredState.from_json({
        **DesiredState().to_json(), "serviceConnections": [{"name": "api", "localPort": 17080}],
    }))
    controller = FakeController()
    manager = world.start(controller, discovery=lambda: (manual,))
    manager.reconcile()
    assert controller.services == {}
    assert world.store.load().service_connections == ()
    assert manager.handle("service.connect", {"name": "api"})["service"]["localPort"] == 18080
    assert manager.close(2.0)

    _offer(world, _grant("first", "first-device", "sg.first"))
    manager = world.start(controller, discovery=lambda: (manual,))
    manager.reconcile()
    assert controller.services["api"]["deviceId"] == manual.device_id
    assert controller.services["api"]["localPort"] == 18080


def test_same_grant_keeps_its_port_when_its_catalog_alias_changes(connection_world):
    world = connection_world
    first = _grant("first", "first-device", "sg.first")
    second = _grant("second", "second-device", "sg.second")
    _offer(world, first, second)
    controller = FakeController()
    manager = world.start(controller)
    row = manager.handle("service.connect", {"name": "api-second"})["service"]
    original_port = row["localPort"]

    _offer(world, second)
    controller.calls.clear()
    manager.reconcile()

    assert controller.calls == []
    assert controller.services["api-second"]["deviceId"] == second.device_id
    assert controller.services["api-second"]["localPort"] == original_port


def test_manual_intent_never_reconciles_against_a_derived_entry(connection_world):
    world = connection_world
    manual = CatalogEntry("api", "sub2api", 8080, "tcp", 18080, None, (), "none", "example")
    write_access(world.access)
    entries = [manual]
    controller = FakeController()
    manager = world.start(controller, discovery=lambda: tuple(entries))
    assert manager.handle("service.connect", {"name": "api"})["service"]["deviceId"] == manual.device_id
    entries.clear()
    _offer(world, _grant("first", "first-device", "sg.first"))
    controller.calls.clear()
    manager.reconcile()
    assert controller.calls == [("unmap", "api")]
    assert controller.services == {}
    [saved] = world.store.load().service_connections
    assert saved.to_json() == {"name": "api", "localPort": 18080, "grantOrigin": None}

    entries.append(replace(manual, usage="updated"))
    manager.reconcile()
    assert controller.services["api"]["deviceId"] == manual.device_id


def test_stale_reconcile_preserves_new_explicit_intent(connection_world, monkeypatch):
    world = connection_world
    first = _grant("first", "first-device", "sg.first")
    second = _grant("second", "second-device", "sg.second")
    retired = _grant("old", "old-device", "sg.old")
    retired = replace(retired, entry=replace(retired.entry, name="retired"))
    _offer(world, first, retired)
    controller = FakeController()
    manager = world.start(controller)
    assert manager.handle("service.connect", {"name": "api"})["service"]["deviceId"] == first.device_id
    manager.handle("service.connect", {"name": "retired"})
    _offer(world, first)
    read_catalog = manager._read_catalog
    captured, resume = Event(), Event()

    def pause_first_catalog(access):
        snapshot = read_catalog(access)
        if not captured.is_set():
            assert set(snapshot.grant_origins) == {"api"}
            assert snapshot.grant_origins["api"].grant_id == first.grant_id
            captured.set()
            assert resume.wait(5.0)
        return snapshot

    monkeypatch.setattr(manager, "_read_catalog", pause_first_catalog)
    with ThreadPoolExecutor(max_workers=1) as pool:
        older = pool.submit(manager.reconcile)
        try:
            assert captured.wait(5.0)
            _offer(world, second)
            controller.assigned_port = 18081
            current = manager.handle("service.connect", {"name": "api"})["service"]
            assert (current["deviceId"], current["localPort"]) == (second.device_id, 18081)
            controller.calls.clear()
        finally:
            resume.set()
        older.result(timeout=5.0)

    [saved] = world.store.load().service_connections
    assert saved.to_json() == {
        "name": "api", "localPort": 18081,
        "grantOrigin": {"org": "sample-org", "grantor": "second", "grantId": "sg.second"},
    }
    assert controller.calls == [("unmap", "retired")]
    assert set(controller.services) == {"api"}
    assert controller.services["api"]["deviceId"] == second.device_id
    assert controller.services["api"]["localPort"] == 18081
    _offer(world)
    manager.reconcile()
    assert world.store.load().service_connections == ()
    assert controller.services == {}


@pytest.fixture
def owned_record(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    events = []
    consumer = GrantConsumer(
        orgfs=object(), home=home, state_dir=home, owner="reader", device_id="local",
        logger=lambda level, component, event, **fields: events.append(event),
    )
    monkeypatch.setattr(consumer, "_store", SimpleNamespace(orgs=lambda: ()))
    entry = entry_id_for_grant("sample-org", "writer", "sg.sample")
    resolver = SecretResolver(home, None)
    path = resolver.write_user_provider(entry, {"KEY": "before"})
    info = path.stat()
    row = KeyRow(
        "sample-org", "sg.sample", "writer", entry, hashlib.sha256(b"before").hexdigest(),
        "unused", info.st_size, info.st_mtime_ns,
    )
    consumer._ledger.claim(row)
    assert consumer._ledger.save()
    consumer._offered.add(row.key)
    return SimpleNamespace(consumer=consumer, events=events, path=path, resolver=resolver, row=row)


def test_withdrawal_retries_after_real_write_lock_contention(owned_record):
    world = owned_record
    with ProcessFileLock(world.path.parent / ".write.lock") as lock:
        lock.acquire(timeout=1.0)
        world.consumer.refresh()
        assert world.path.exists()
        assert Ledger(world.consumer._ledger.path).rows == {world.row.key: world.row}
        assert world.events == []

    world.consumer.refresh()
    world.consumer.refresh()
    assert not world.path.exists()
    assert Ledger(world.consumer._ledger.path).rows == {}
    assert world.events == ["service.grant.withdrawn"]


def test_withdrawal_preserves_user_write_committed_before_it_takes_the_lock(owned_record, monkeypatch):
    world = owned_record
    acquire = ProcessFileLock.acquire
    wrote = False

    def interleave(lock, *args, **kwargs):
        nonlocal wrote
        if not wrote:
            wrote = True
            world.resolver.write_user_provider(world.row.entry_id, {"KEY": "after"})
        return acquire(lock, *args, **kwargs)

    monkeypatch.setattr(ProcessFileLock, "acquire", interleave)
    world.consumer.refresh()
    assert wrote
    assert world.path.read_text().strip() == '{"KEY": "after"}'
    assert Ledger(world.consumer._ledger.path).rows == {}
    assert world.events == ["service.grant.withdrawn"]


def test_withdrawal_settles_an_already_missing_record(owned_record):
    world = owned_record
    world.path.unlink()
    world.consumer.refresh()
    assert Ledger(world.consumer._ledger.path).rows == {}
    assert world.events == ["service.grant.withdrawn"]


@pytest.mark.parametrize("failed_read", ["stat", "digest"])
@pytest.mark.parametrize("user_replaced", [False, True])
def test_active_key_read_failure_preserves_ownership_until_withdrawal(
    owned_record, monkeypatch, failed_read, user_replaced,
):
    world = owned_record
    consumer = world.consumer
    row = world.row
    grant = replace(
        _grant(row.grantor, "sample-device", row.grant_id),
        stored=SimpleNamespace(grant=SimpleNamespace(credential="opaque test input")),
    )
    device = ProtectedDevice(grant.device_id, "", "", 1, (8080,), True)
    answer = _OrgAnswer(fingerprint="sample", wanted=((grant, device),))
    offered = [row.org]
    monkeypatch.setattr(consumer, "_store", SimpleNamespace(orgs=lambda: offered, is_member=lambda *_: True))
    monkeypatch.setattr(consumer, "_answer_for", lambda _org: answer)
    monkeypatch.setattr(maintenance, "can_open_grant_credential", lambda *_args, **_kwargs: True)
    opens = []

    def open_marker(stored):
        opens.append(stored)
        return b"before"

    monkeypatch.setattr(consumer, "_opener", lambda: open_marker)
    if failed_read == "digest":
        os.utime(world.path, ns=(row.mtime_ns, row.mtime_ns - 10_000_000_000))
        assert world.path.stat().st_mtime_ns != row.mtime_ns
    probes = []
    lstat = Path.lstat

    def unavailable():
        probes.append(failed_read)
        raise OSError(errno.EIO, "injected provider read failure")

    def fail_entry_stat(path):
        if path == world.path:
            unavailable()
        return lstat(path)

    with monkeypatch.context() as failure:
        if failed_read == "stat":
            failure.setattr(Path, "lstat", fail_entry_stat)
        else:
            failure.setattr(keys, "read_user_provider_value", lambda *_args: unavailable())
        consumer.refresh()

    ledger = consumer._ledger
    assert probes == [failed_read]
    assert ledger.rows == Ledger(ledger.path).rows == {row.key: row}
    assert world.path.read_text().strip() == '{"KEY": "before"}'
    assert opens == []
    assert "service.grant.withdrawn" not in world.events
    if user_replaced:
        world.resolver.write_user_provider(row.entry_id, {"KEY": "after"})
    offered.clear()
    with ProcessFileLock(world.path.parent / ".write.lock") as lock:
        lock.acquire(timeout=1.0)
        consumer.refresh()
        assert ledger.rows == Ledger(ledger.path).rows == {row.key: row}
        assert world.path.exists()
        assert "service.grant.withdrawn" not in world.events
    consumer.refresh()
    consumer.refresh()
    assert ledger.rows == Ledger(ledger.path).rows == {}
    assert world.events.count("service.grant.withdrawn") == 1
    if user_replaced:
        assert world.path.read_text().strip() == '{"KEY": "after"}'
    else:
        assert not world.path.exists()
    assert opens == []
