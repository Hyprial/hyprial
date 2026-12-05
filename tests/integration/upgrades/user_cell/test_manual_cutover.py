"""Exercise the operator's cold backup and rollback using only synthetic installations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from mobe.core.domain.cells.user_agent.naming import is_user_agent
from mobe.core.edge.adapters.platform.lark.credentials import identities
from mobe.core.edge.adapters.storage.user_delivery.interface import (
    OutboundAttempts,
    UserDeliveryLedger,
)
from mobe.identity import read_device_record, read_home_binding
from tests.daemon.application.adapters.test_daemon_adapter_reload import (
    open_adapter_application,
)
from tests.daemon.conversations.user_target.user_target_support import (
    boot_with_user_agent,
)
from tests.support.golden.app import (
    ADAPTER,
    FROZEN_MS,
    build_golden_daemon,
    close_golden_daemon,
    release_determinism,
)

from .installed_cases import (
    SAMPLES,
    delivered_installation,
    guest_installation,
    unknown_installation,
)


from .installed_home import read_installed_grants


def file_inventory(root: Path) -> dict[str, str]:
    inventory = {}
    for path in root.rglob("*"):
        key = path.relative_to(root).as_posix()
        if path.is_symlink():
            inventory[key] = "link:" + str(path.readlink())
        elif path.is_file():
            inventory[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            inventory[key] = "directory"
        else:
            raise AssertionError(f"unexpected live or special file: {key}")
    return inventory


def cold_backup(home: Path, path: Path) -> str:
    with tarfile.open(path, "x") as archive:
        archive.add(home, arcname="home")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def restore(archive: Path, digest: str, destination: Path) -> Path:
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("backup digest mismatch")
    destination.mkdir(mode=0o700)
    with tarfile.open(archive) as stream:
        stream.extractall(destination, filter="data")
    return destination / "home"


def offline_db(path: Path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def check_delivered(home, sample):
    delivery = sample["delivery"]
    state = home / "state"
    assert read_home_binding(home).as_dict() == sample["inventory"]["homeAccount"]
    device = read_device_record(home)
    assert device is not None
    assert device.owner == sample["inventory"]["device"]["owner"]
    assert device.device_id == sample["inventory"]["device"]["deviceId"]
    assert read_installed_grants(home) == sample["inventory"]["effectiveGrantIds"]
    assert device.device_uid == sample["inventory"]["device"]["deviceUid"]
    assert device.key_generation == sample["inventory"]["device"]["keyGeneration"]
    with (
        offline_db(state / "inbox.sqlite3") as queues,
        offline_db(state / "conversation-records.sqlite3") as history,
    ):
        for table, position in (("inbox", "arrival_id"), ("sender_copies", "rowid")):
            rows = queues.execute(
                f"SELECT {position}, sender, recipient, conversation_id FROM {table} WHERE message_id=?",
                (delivery["messageId"],),
            ).fetchall()
            [(offset, sender, recipient, conversation)] = rows
            assert {"sender": sender, "recipient": recipient} == sample["queues"][table]
            assert conversation == delivery["conversationId"]
            records = history.execute(
                "SELECT status FROM records WHERE source=? AND position=?",
                (table, offset),
            ).fetchall()
            assert len(records) == 1 and records[0][0] in {"recorded", "granted"}
        assert not queues.execute(
            "SELECT 1 FROM outbox WHERE message_id=?", (delivery["messageId"],)
        ).fetchall()


def check_unknown(home, sample):
    request = sample["request"]
    ledger = UserDeliveryLedger(
        home / "state" / "user-deliveries.json", clock_ms=lambda: FROZEN_MS
    )
    receipt = ledger.by_message_id(request["messageId"])
    assert receipt is not None and receipt == ledger.get(request["idempotencyKey"])
    assert receipt.code == sample["receipt"]["code"]
    assert (
        receipt.accepted is False
        and receipt.definitely_not_sent is False
        and receipt.native_message_id is None
    )
    with offline_db(home / "state" / "inbox.sqlite3") as db:
        for table in ("inbox", "outbox", "sender_copies"):
            assert not db.execute(
                f"SELECT 1 FROM {table} WHERE message_id=?", (request["messageId"],)
            ).fetchall()


def inspect_route_and_registry(home, sample, monkeypatch, *, reconfigure):
    gateway = SimpleNamespace(list_chats_page=lambda **_: ((), None))
    monkeypatch.setattr(
        identities, "configured_identity_gateway", lambda *a, **kw: ("fixture", gateway)
    )
    app = open_adapter_application(home.parent, home, home / "state")
    try:
        agents = app.agents.list()
        registry = sample["inventory"]["registry"]
        assert sorted(a.actor for a in agents) == registry["includingHidden"]
        assert (
            sorted(a.actor for a in agents if not is_user_agent(a))
            == registry["visible"]
        )
        assert sorted(a.actor for a in agents if is_user_agent(a)) == sorted(
            item["actor"] for item in registry["userAgents"]
        )
        args = {"name": ADAPTER}
        before = app.handle("adapter.routes.list", args)["adapter"]
        assert before["defaultRoute"] == "dm"
        if not reconfigure:
            return
        app.handle(
            "adapter.routes.add",
            {
                **args,
                "route": "uc09",
                "chatId": "oc_uc09_fixture",
                "makeDefault": True,
                "expectedRevision": before["revision"],
            },
        )
        after = app.handle("adapter.routes.list", args)["adapter"]
        assert after["defaultRoute"] == "uc09"
        assert any(
            r["name"] == "uc09" and r["nativeId"] == "oc_uc09_fixture"
            for r in after["routes"]
        )
    finally:
        close_golden_daemon(app)


@pytest.mark.parametrize("case", ["delivered", "unknown", "guest"])
def test_cold_cutover_and_rollback(case, tmp_path, monkeypatch):
    source = tmp_path / "old"
    source.mkdir(mode=0o700)
    home = source / "home"
    sample = json.loads((SAMPLES / f"{case}.json").read_text())
    guest_key = None
    if case == "guest":
        guest_key = guest_installation(home)
    else:
        with pytest.MonkeyPatch.context() as patch:
            daemon = build_golden_daemon(
                source, patch, bypass=False, links=False, user_agent=True
            )
            try:
                booted = boot_with_user_agent(lambda **_: daemon, patch)
                if case == "delivered":
                    delivered_installation(booted)
                else:
                    unknown_installation(booted, patch)
            finally:
                close_golden_daemon(daemon.app)
                release_determinism()

    expected = file_inventory(home)
    archive = tmp_path / "before.tar"
    digest = cold_backup(home, archive)
    working = restore(archive, digest, tmp_path / "working")
    assert file_inventory(working) == expected
    if case == "delivered":
        check_delivered(working, sample)
        inspect_route_and_registry(working, sample, monkeypatch, reconfigure=True)
        journal = Path("state/user-push-attempts.sqlite3")
        destination = {
            "device": "d." + sample["inventory"]["device"]["deviceUid"],
            "epoch": 1,
        }
        attempts = OutboundAttempts(working / journal)
        assert attempts.reserve(
            "uc09-after-freeze", "fixture-content", destination
        ) == (True, destination, None)
    after = tmp_path / "after.tar"
    after_digest = cold_backup(working, after)
    rolled_back = restore(archive, digest, tmp_path / "rollback")
    assert file_inventory(rolled_back) == expected == file_inventory(home)
    assert hashlib.sha256(after.read_bytes()).hexdigest() == after_digest
    if case == "delivered":
        check_delivered(rolled_back, sample)
        inspect_route_and_registry(rolled_back, sample, monkeypatch, reconfigure=False)
        [old_gateway] = json.loads((rolled_back / "channels.json").read_text())[
            "gateways"
        ]
        [new_gateway] = json.loads((working / "channels.json").read_text())["gateways"]
        assert (
            old_gateway["defaultRoute"] == "dm"
            and new_gateway["defaultRoute"] == "uc09"
        )
        assert digest != after_digest
        audit_copy = restore(after, after_digest, tmp_path / "after-audit")
        with offline_db(audit_copy / journal) as db:
            [(original_destination, reply)] = db.execute(
                "SELECT destination, reply FROM attempts WHERE operation=?",
                ("uc09-after-freeze",),
            ).fetchall()
        assert json.loads(original_destination) == destination and reply is None
        assert not (rolled_back / journal).exists()
    elif case == "unknown":
        check_unknown(working, sample)
        check_unknown(rolled_back, sample)
    else:
        for recovered in (working, rolled_back):
            assert read_home_binding(recovered) is None
            with offline_db(recovered / "state" / "users.sqlite3") as db:
                assert db.execute(
                    "SELECT user_key, kind, owner, nickname FROM users"
                ).fetchall() == [(guest_key, sample["kind"], None, sample["nickname"])]


def test_restore_rejects_damaged_archive_and_existing_destination(tmp_path):
    source = tmp_path / "home"
    source.mkdir()
    (source / "entry").write_text("original")
    archive = tmp_path / "before.tar"
    digest = cold_backup(source, archive)
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "entry").write_text("keep")
    with pytest.raises(FileExistsError):
        restore(archive, digest, existing)
    assert file_inventory(existing) == {"entry": hashlib.sha256(b"keep").hexdigest()}
    with archive.open("ab") as damaged:
        damaged.write(b"changed")
    fresh = tmp_path / "fresh"
    with pytest.raises(ValueError, match="backup digest mismatch"):
        restore(archive, digest, fresh)
    assert not fresh.exists()
