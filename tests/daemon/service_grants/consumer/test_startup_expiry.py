from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest

from mobe.core.app.application.netendpoints import services
from mobe.core.runtime.agent.desired_state import DesiredStateStore
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError
from mobe.core.domain.cells.service_grants.consumer import keys, maintenance, startup
from mobe.core.domain.cells.service_grants.models import ServiceGrant
from mobe.core.domain.cells.service_grants.queries import is_grant_effective
from mobe.identity import SecretResolver, protected_directory_doc_id
from mobe.kernel import ProcessFileLock, create_actor_host
from tests.daemon.service_connect.support import FakeController, ManualScheduler, write_access
from tests.daemon.service_grants.fixes.test_reader_hardening import envelope_shape


ORG = "group-sample"
GRANT_ID = "sg." + "a" * 26
GRANTS = "directory/service-grants"
GRANT_PATH = f"{GRANTS}/alice/{GRANT_ID}.json"
ENTRY_ID = keys.entry_id_for_grant(ORG, "alice", GRANT_ID)
EXPIRES = 200
MARKER = "plain test marker"
WITHDRAWN = "service.grant.withdrawn"


def _expiring_record():
    credential = envelope_shape(GRANT_ID)
    recipient = {"owner": "bob", "deviceId": "device-b"}
    credential["header"].update(
        org=ORG, service={"owner": "alice", "deviceId": "device-a", "port": 8447},
        recipient=recipient,
    )
    return {
        "schemaVersion": 1,
        "grantId": GRANT_ID,
        "service": {"deviceId": "device-a", "port": 8447, "name": "sample", "protocol": "tcp", "note": None},
        "recipient": recipient,
        "grantedAtMs": 1,
        "expiresAtMs": EXPIRES,
        "revokedAtMs": None,
        "credential": credential,
    }


class _Directory:
    space = SimpleNamespace(name=ORG, space_id="sample-space", owner="user:alice")

    def __init__(self):
        self.record = None
        self.reads = []

    def spaces(self):
        return (self.space,)

    def members(self, space_id):
        assert space_id == self.space.space_id
        return (SimpleNamespace(user="user:bob"),)

    def space_meta(self, space_id):
        assert space_id == self.space.space_id
        return {}

    def listdir(self, space_id, path, *, recursive=False):
        assert space_id == self.space.space_id
        if path == GRANTS and recursive and self.record is not None:
            return (self.stat(space_id, GRANT_PATH),)
        return ()

    def stat(self, space_id, path):
        assert space_id == self.space.space_id
        if path != GRANT_PATH or self.record is None:
            raise OrgFsError("unknown-doc", {})
        return SimpleNamespace(
            node_id="grant-node", path=path, kind="doc", version="sample-version",
            size=len(json.dumps(self.record).encode()), deleted=False, content_state="available",
            doc_id=protected_directory_doc_id(space_id, path, space_owner=self.space.owner),
        )

    def read_text(self, space_id, node):
        assert space_id == self.space.space_id
        if node != "id:grant-node" or self.record is None:
            raise OrgFsError("unknown-doc", {})
        self.reads.append(node)
        return json.dumps(self.record), "sample-version"

    def document_authors(self, space_id, node):
        assert (space_id, node) == (self.space.space_id, "id:grant-node")
        return ("user:alice",)


class _Application(services._ServiceConnectOpsMixin):
    def __init__(self, home, directory, host):
        self.mobe_home = home
        self.state_dir = home / "state"
        self.owner = "bob"
        self._orgfs_runtime = SimpleNamespace(facade=directory) if directory is not None else None
        self._forwarding_supervisor = None
        self._service_manager = None
        self._service_manager_lock = Lock()
        self._grant_recheck_lock = Lock()
        self._grant_recheck_stopped = False
        self._grant_recheck_due = 0.0
        self._grant_recheck_thread = None
        self._state_persistence = SimpleNamespace(result=lambda _token: None)
        self.desired_state = DesiredStateStore(self.state_dir / "desired.json")
        self._service_discovery = lambda: ()
        self._agent_session_domains = SimpleNamespace(actor_hosts=SimpleNamespace(host_for=lambda _role: host))
        self.controller = FakeController()
        self.events = []

    def _require_orgfs_runtime(self):
        assert self._orgfs_runtime is not None
        return self._orgfs_runtime

    def _forwarding_backend(self):
        return SimpleNamespace(controller=self.controller)

    def _log(self, _level, _component, event, **fields):
        self.events.append((event, fields))


@pytest.fixture
def startup_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MOBE_ACTOR_BACKEND", "reference-abi")
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    directory = _Directory()
    now = [100]
    clock = SimpleNamespace(monotonic=time.monotonic, time_ns=lambda: now[0] * 1_000_000)
    monkeypatch.setattr(startup, "time", clock)
    monkeypatch.setattr(maintenance, "time", clock)
    monkeypatch.setattr(services, "device_id_of", lambda _home: "device-b")
    schedulers = []
    apps = []

    def scheduler():
        created = ManualScheduler()
        schedulers.append(created)
        return created

    monkeypatch.setattr(services, "_ServiceScheduler", scheduler)
    host = create_actor_host()

    def new_app(*, runtime=True):
        made = _Application(home, directory if runtime else None, host)
        apps.append(made)
        return made

    ledger = home / keys.LEDGER_RELPATH
    yield SimpleNamespace(home=home, directory=directory, now=now, schedulers=schedulers, new_app=new_app, ledger=ledger)
    try:
        for app in reversed(apps):
            assert app._stop_grant_recheck()
            assert app._close_service_connect(2.0)
    finally:
        assert host.shutdown()


def _withdrawals(app):
    return [fields for event, fields in app.events if event == WITHDRAWN]


@pytest.mark.parametrize(
    "lock_contention, delayed_runtime",
    [pytest.param(False, False, id="settles"), pytest.param(True, False, id="retries"),
     pytest.param(False, True, id="maintenance-recheck")],
)
def test_startup_reclaims_last_grant_expired_during_downtime(
    startup_world, monkeypatch, lock_contention, delayed_runtime,
):
    world = startup_world
    world.directory.record = _expiring_record()
    parsed = ServiceGrant.from_record(world.directory.record)
    assert is_grant_effective(parsed, now_ms=world.now[0])
    before = world.new_app()
    before._start_service_connect()
    assert before._service_manager is not None
    assert world.directory.reads == ["id:grant-node"]
    path = SecretResolver(world.home, None).write_user_provider(ENTRY_ID, {"KEY": MARKER})
    info = path.stat()
    row = keys.KeyRow(
        ORG, GRANT_ID, "alice", ENTRY_ID, hashlib.sha256(MARKER.encode()).hexdigest(),
        "sample-envelope-digest", info.st_size, info.st_mtime_ns,
    )
    ledger = keys.Ledger(world.ledger)
    ledger.claim(row)
    assert ledger.save()
    assert before._close_service_connect(2.0)
    assert world.schedulers[0].closed

    world.now[0] = EXPIRES
    assert not is_grant_effective(parsed, now_ms=world.now[0])
    rebuilt = world.new_app(runtime=not delayed_runtime)
    assert not rebuilt._service_access_path().exists()
    assert rebuilt.desired_state.load().service_connections == ()
    assert keys.Ledger(world.ledger).rows == {row.key: row}
    world.directory.reads.clear()

    def refuse_provider_read(*_args, **_kwargs):
        pytest.fail("startup must use only ledger metadata")

    real_open = Path.open

    def forbid_entry_open(candidate, *args, **kwargs):
        if candidate == path:
            refuse_provider_read()
        return real_open(candidate, *args, **kwargs)

    with monkeypatch.context() as startup_guard:
        startup_guard.setattr(Path, "open", forbid_entry_open)
        startup_guard.setattr(keys, "read_user_provider_value", refuse_provider_read)
        startup_guard.setattr(keys, "update_user_provider_field_if_digest", refuse_provider_read)
        startup_guard.setattr(maintenance, "default_opener", refuse_provider_read)
        rebuilt._start_service_connect()
        if delayed_runtime:
            assert rebuilt._service_manager is None
            assert len(world.schedulers) == 1
            rebuilt._orgfs_runtime = SimpleNamespace(facade=world.directory)
            rebuilt._recheck_grant_only_start(1_000.0)
            thread = rebuilt._grant_recheck_thread
            assert thread is not None
            thread.join(5.0)
            assert not thread.is_alive()
    assert rebuilt._service_manager is not None
    assert world.directory.reads == []
    assert _withdrawals(rebuilt) == []
    assert path.is_file()
    assert keys.Ledger(world.ledger).rows == {row.key: row}
    scheduler = world.schedulers[-1]
    first_tick = scheduler.callback
    assert first_tick is not None
    if lock_contention:
        with ProcessFileLock(path.parent / ".write.lock") as lock:
            lock.acquire(timeout=1.0)
            first_tick()
            assert world.directory.reads == ["id:grant-node"]
            assert path.read_text().strip() == json.dumps({"KEY": MARKER})
            assert keys.Ledger(world.ledger).rows == {row.key: row}
            assert _withdrawals(rebuilt) == []
        assert scheduler.callback is not first_tick
    assert scheduler.callback is not None
    scheduler.callback()
    assert world.directory.reads == ["id:grant-node"]
    assert not path.exists()
    assert keys.Ledger(world.ledger).rows == {}
    assert _withdrawals(rebuilt) == [{"org": ORG, "grantId": GRANT_ID, "grantor": "alice", "reason": "expired"}]
    assert scheduler.callback is not None
    scheduler.callback()
    assert len(_withdrawals(rebuilt)) == 1
    assert rebuilt.desired_state.load().service_connections == ()
    assert rebuilt.controller.calls == []


@pytest.mark.parametrize(
    "condition, starts",
    [("empty-ledger", False), ("legacy-names-only", False), ("no-runtime", False),
     ("protected-record", True), ("connection-intent", True), ("effective-grant", True)],
)
def test_startup_preserves_other_activation_conditions(startup_world, condition, starts):
    world = startup_world
    app = world.new_app(runtime=condition != "no-runtime")
    if condition in {"empty-ledger", "legacy-names-only"}:
        ledger = keys.Ledger(world.ledger)
        if condition == "legacy-names-only":
            ledger.connections.add("old-name")
        assert ledger.save()
    elif condition == "protected-record":
        write_access(app._service_access_path())
    elif condition == "connection-intent":
        app.desired_state.set_service_connection("sample", 18447)
    elif condition == "effective-grant":
        world.directory.record = _expiring_record()
    app._start_service_connect()
    assert (app._service_manager is not None) is starts
    assert len(world.schedulers) == int(starts)
    assert world.directory.reads == (["id:grant-node"] if condition == "effective-grant" else [])


@pytest.mark.parametrize("metadata", ["ledger", "device"])
@pytest.mark.parametrize("activation", ["startup", "maintenance"])
def test_expired_key_recovers_after_metadata_handoff_interruption(
    startup_world, monkeypatch, metadata, activation,
):
    world = startup_world
    world.directory.record = _expiring_record()
    marker_path = SecretResolver(world.home, None).write_user_provider(ENTRY_ID, {"KEY": MARKER})
    info = marker_path.stat()
    row = keys.KeyRow(
        ORG, GRANT_ID, "alice", ENTRY_ID, hashlib.sha256(MARKER.encode()).hexdigest(),
        "sample-envelope-digest", info.st_size, info.st_mtime_ns,
    )
    ledger = keys.Ledger(world.ledger)
    ledger.claim(row)
    assert ledger.save()
    persisted = world.ledger.read_bytes()
    world.now[0] = EXPIRES
    app = world.new_app(runtime=activation == "startup")
    assert not app._service_access_path().exists()
    assert app.desired_state.load().service_connections == ()
    if activation == "maintenance":
        app._start_service_connect()
        assert app._service_manager is None
        app._orgfs_runtime = SimpleNamespace(facade=world.directory)

    settlement_at_event = []
    original_log = app._log

    def log(level, component, event, **fields):
        if event == WITHDRAWN:
            settlement_at_event.append((marker_path.exists(), keys.Ledger(world.ledger).rows))
        original_log(level, component, event, **fields)

    monkeypatch.setattr(app, "_log", log)
    reads = {"ledger": 0, "device": 0}
    real_read_bytes = Path.read_bytes

    def read_metadata(kind):
        reads[kind] += 1
        if metadata == kind and reads[kind] > 1:
            raise OSError("temporary metadata read failure")

    def read_ledger_bytes(path):
        if path == world.ledger:
            read_metadata("ledger")
        return real_read_bytes(path)

    def read_device_record(home):
        assert home == world.home
        read_metadata("device")
        return SimpleNamespace(device_id="device-b")

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "read_bytes", read_ledger_bytes)
        interrupted.setattr(startup, "read_device_record", read_device_record)
        interrupted.setattr(services, "device_id_of", startup.device_id_of)
        if activation == "startup":
            app._start_service_connect()
        else:
            app._recheck_grant_only_start(1_000.0)
            thread = app._grant_recheck_thread
            assert thread is not None
            thread.join(5.0)
            assert not thread.is_alive()

    assert all(reads.values())
    assert app._service_manager is not None
    assert world.directory.reads == []
    assert world.ledger.read_bytes() == persisted
    assert marker_path.is_file()
    assert _withdrawals(app) == []
    scheduler = world.schedulers[-1]
    with ProcessFileLock(marker_path.parent / ".write.lock") as lock:
        lock.acquire(timeout=1.0)
        scheduler.callback()
        assert world.ledger.read_bytes() == persisted
        assert marker_path.is_file()
        assert _withdrawals(app) == []

    scheduler.callback()
    assert not marker_path.exists()
    assert keys.Ledger(world.ledger).rows == {}
    assert _withdrawals(app) == [{"org": ORG, "grantId": GRANT_ID, "grantor": "alice", "reason": "expired"}]
    scheduler.callback()
    assert len(_withdrawals(app)) == 1
    assert settlement_at_event == [(False, {})]
    assert app.desired_state.load().service_connections == ()
    assert app.controller.calls == []
