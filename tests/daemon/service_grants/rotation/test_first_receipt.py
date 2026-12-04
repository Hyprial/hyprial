from __future__ import annotations

import hashlib
import json
import os
import secrets
from types import SimpleNamespace

import pytest

from mobe.core.app.application.netendpoints import services
from mobe.core.runtime.agent.desired_state import ServiceGrantOrigin
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, keys
from mobe.identity import SecretResolver
from tests.daemon.service_grants.consumer.support import device_row
from tests.daemon.service_grants.rotation.test_single_origin_rotation import (
    ENTRY_ID,
    GRANT_ID,
    GRANTOR,
    ORG,
    RECEIVED,
    RECIPIENT,
    _credential,
    _credential_sha,
    _Directory,
)

ORIGIN = ServiceGrantOrigin(ORG, GRANTOR, GRANT_ID)
EXPIRES = 200
WITHDRAWN = "service.grant.withdrawn"


class _FirstReceipt:
    def __init__(self, home, record_property):
        self.home = home
        self.home.mkdir(mode=0o700)
        self.granted = secrets.token_hex(32)
        self.changed = secrets.token_hex(32)
        self.path = keys.entry_path(home, ENTRY_ID)
        self.ledger_path = home / keys.LEDGER_RELPATH
        self.record_property = record_property
        self.events = []
        self.opens = 0
        self.now = 100
        self.fs = _Directory(owner=f"user:{GRANTOR}")
        self.fs.create_space(ORG, space_id="sample-space")
        directory = OrgFsDirectoryStore(self.fs)
        directory.ensure_org_directory_roots(ORG)
        directory.put_org_meta(ORG, {"state": "active"})
        directory.put_device(ORG, device_row("device-a", GRANTOR))
        directory.put_service_grant(ORG, GRANTOR, GRANT_ID, {
            "schemaVersion": 1, "grantId": GRANT_ID,
            "service": {"deviceId": "device-a", "port": 8447, "name": "edge", "protocol": "tcp", "note": None},
            "recipient": RECIPIENT, "grantedAtMs": 1, "expiresAtMs": EXPIRES,
            "revokedAtMs": None, "credential": _credential("AA=="),
        })
        self.consumer = self.new_consumer()

    def new_consumer(self):
        return GrantConsumer(
            orgfs=self.fs, home=self.home, state_dir=self.home / "state", owner=RECIPIENT["owner"],
            device_id=RECIPIENT["deviceId"], now_ms=lambda: self.now,
            logger=self.log_event, open_credential=self.open_credential,
        )

    def open_credential(self, _stored):
        self.opens += 1
        return self.granted.encode()

    def log_event(self, _level, _component, event, **fields):
        self.events.append({"event": event, "fields": fields, "provider": self.provider()})

    def ledger(self):
        try:
            raw = self.ledger_path.read_bytes()
        except FileNotFoundError:
            return {"entries": []}
        if self.granted.encode() in raw or self.changed.encode() in raw:
            pytest.fail("plaintext present in ownership ledger")
        return json.loads(raw)

    def provider(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return None
        info = self.path.stat()
        return {
            "fingerprint": hashlib.sha256(raw).hexdigest(),
            "keyDigest": hashlib.sha256(json.loads(raw)["KEY"].encode()).hexdigest(),
            "device": info.st_dev, "inode": info.st_ino, "size": info.st_size, "mtimeNs": info.st_mtime_ns,
        }

    def record(self, label, value):
        serialized = json.dumps(value, sort_keys=True)
        if self.granted in serialized or self.changed in serialized:
            pytest.fail("plaintext present in test observation")
        self.record_property(label, serialized)

    def tick(self, phase):
        event_start, open_start = len(self.events), self.opens
        self.consumer.refresh()
        value = {
            "phase": phase, "events": self.events[event_start:], "opens": self.opens - open_start,
            "provider": self.provider(), "ledger": self.ledger(),
            "owned": self.consumer.owns_entry(ENTRY_ID),
            "maintenanceNeeded": self.consumer.has_key_ownership,
            "keyStored": keys.stored_key(self.home, ORIGIN) == ENTRY_ID,
        }
        self.record("first_receipt_observation", value)
        return value

    def user_write(self, *, same_value):
        SecretResolver(self.home, None).write_user_provider(
            ENTRY_ID, {"KEY": self.granted if same_value else self.changed},
        )
        snapshot = self.provider()
        self.record("user_write", snapshot)
        return snapshot

    def fail_final_save(self, patch):
        write = keys.write_private_file_atomic
        attempts = []

        def fail(path, data, **kwargs):
            if path == self.ledger_path and self.path.is_file() and json.loads(data)["entries"]:
                attempts.append(self.ledger())
                raise OSError("synthetic ownership save failure after publication")
            return write(path, data, **kwargs)

        patch.setattr(keys, "write_private_file_atomic", fail)
        return attempts

    def assert_received(self, count):
        events = [record for record in self.events if record["event"] == RECEIVED]
        assert len(events) == count
        for record in events:
            assert record["fields"] == {"org": ORG, "grantor": GRANTOR, "grantId": GRANT_ID, "entryId": ENTRY_ID}
            assert record["provider"]["keyDigest"] == hashlib.sha256(self.granted.encode()).hexdigest()


@pytest.fixture
def first(tmp_path, record_property):
    return _FirstReceipt(tmp_path / "home", record_property)


@pytest.mark.parametrize("timing", ["effective", "expired-before-rebuild"])
def test_first_publication_recovers_ownership_and_withdraws(first, monkeypatch, timing):
    with monkeypatch.context() as patch:
        attempts = first.fail_final_save(patch)
        published = first.tick("actual publication, ownership save fails")
    first.record("faults", attempts)
    assert attempts and published["ledger"]["entries"] == []
    first.assert_received(1)

    if timing == "expired-before-rebuild":
        first.now = EXPIRES
    first.consumer = first.new_consumer()
    monkeypatch.setattr(services, "device_id_of", lambda _home: RECIPIENT["deviceId"])
    effective_grant = services.has_effective_grant
    monkeypatch.setattr(services, "has_effective_grant", lambda **kwargs: effective_grant(
        **kwargs, now_ms=lambda: first.now,
    ))
    app = SimpleNamespace(
        mobe_home=first.home, owner=RECIPIENT["owner"],
        _grant_source=lambda *_args, **_kwargs: first.consumer,
        _log=lambda *_args, **_kwargs: None,
    )
    scheduled = services._ServiceConnectOpsMixin._held_grant(app, SimpleNamespace(facade=first.fs))
    first.record("startup_schedules_cleanup", scheduled is first.consumer)
    recovered = first.tick("rebuilt consumer")
    steady = first.tick("unchanged reread")
    first.now = EXPIRES
    withdrawn = first.tick("expired")
    settled = first.tick("expired reread")

    assert scheduled is first.consumer
    assert published["opens"] == 1
    assert recovered["opens"] == steady["opens"] == withdrawn["opens"] == settled["opens"] == 0
    assert settled["events"] == []
    if timing == "effective":
        for observed in (recovered, steady):
            assert observed["provider"] == published["provider"]
            assert observed["owned"] and observed["keyStored"]
            assert not observed["events"]
            row = {
                "org": ORG, "grantor": GRANTOR, "grantId": GRANT_ID, "entryId": ENTRY_ID,
                "digest": observed["provider"]["keyDigest"], "credentialDigest": _credential_sha("AA=="),
                "size": observed["provider"]["size"], "mtimeNs": observed["provider"]["mtimeNs"],
            }
            assert observed["ledger"]["entries"] == [row]
        ended = withdrawn
    else:
        ended = recovered
        assert steady["events"] == withdrawn["events"] == []
    assert ended["provider"] is None and ended["ledger"]["entries"] == []
    assert not ended["owned"] and not ended["keyStored"] and not ended["maintenanceNeeded"]
    assert not ended["ledger"].get("creations")
    assert [event["event"] for event in ended["events"]] == [WITHDRAWN]
    assert ended["events"][0]["fields"]["reason"] == "expired"
    first.assert_received(1)


@pytest.mark.parametrize("user_entry", [False, True], ids=["absent", "same-name-same-value"])
def test_failed_publication_proves_no_owned_entry(first, monkeypatch, user_entry):
    link = os.link
    attempts = []

    def refuse_link(source, destination, **kwargs):
        if destination == first.path:
            attempts.append(first.ledger())
            raise OSError("synthetic provider publication failure")
        return link(source, destination, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", refuse_link)
        failed = first.tick("publication fails after staging")
    first.record("publication_attempts", attempts)
    assert len(attempts) == 1 and failed["provider"] is None
    assert not failed["owned"] and failed["opens"] == 1
    expected = first.user_write(same_value=True) if user_entry else None
    if not user_entry:
        first.now = EXPIRES
    first.consumer = first.new_consumer()
    rebuilt = first.tick("rebuilt without a successful publication")
    first.now = EXPIRES
    expired = first.tick("expired")
    for observed in (rebuilt, expired):
        assert observed["provider"] == expected and observed["ledger"]["entries"] == []
        assert not observed["owned"] and not observed["keyStored"]
        assert not observed["ledger"].get("creations")
        assert observed["opens"] == 0
    first.assert_received(0)


@pytest.mark.parametrize("owner_action", ["before-publication", "changed-value", "recreated-same-value"])
def test_first_receipt_does_not_claim_an_independent_user_entry(first, monkeypatch, owner_action):
    if owner_action == "before-publication":
        owner_entry = first.user_write(same_value=True)
    else:
        with monkeypatch.context() as patch:
            attempts = first.fail_final_save(patch)
            published = first.tick("actual publication, ownership save fails")
        first.record("faults", attempts)
        assert attempts and published["ledger"]["entries"] == []
        if owner_action == "recreated-same-value":
            first.path.unlink()
        owner_entry = first.user_write(same_value=owner_action == "recreated-same-value")
    first.consumer = first.new_consumer()
    recovered = first.tick("rebuilt with independent owner entry")
    first.now = EXPIRES
    expired = first.tick("expired")
    for observed in (recovered, expired):
        assert observed["provider"] == owner_entry
        assert observed["ledger"]["entries"] == []
        assert not observed["owned"] and not observed["keyStored"]
        assert observed["opens"] == 0
    first.assert_received(int(owner_action != "before-publication"))
