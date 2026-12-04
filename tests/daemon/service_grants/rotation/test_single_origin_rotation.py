from __future__ import annotations

import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, keys
from mobe.identity import SecretResolver, read_user_provider_value
from mobe.kernel import ProcessFileLock
from tests.daemon.service_grants.consumer.support import device_row
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade, envelope_shape

ORG = "group-sample"
GRANTOR = "alice"
GRANT_ID = "sg." + "a" * 26
ENTRY_ID = keys.entry_id_for_grant(ORG, GRANTOR, GRANT_ID)
RECIPIENT = {"owner": "bob", "deviceId": "device-b"}
BEFORE = "ordinary test marker before rotation"
AFTER = "ordinary test marker after rotation"
USER = "ordinary test marker written by owner"
MARKERS = {"AA==": BEFORE, "AQ==": AFTER}
RECEIVED = "service.grant.received"
REJECTED = "service.grant.rejected"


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


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _credential(marker):
    payload = envelope_shape(GRANT_ID)
    payload["header"].update(
        org=ORG, service={"owner": GRANTOR, "deviceId": "device-a", "port": 8447}, recipient=RECIPIENT,
    )
    payload["payload"]["ciphertext"] = marker
    return payload


def _credential_sha(marker):
    return _digest(json.dumps(_credential(marker), sort_keys=True, separators=(",", ":")))


class _World:
    def __init__(self, home, record_property):
        self.home = home
        home.mkdir(mode=0o700)
        self.fs = _Directory(owner=f"user:{GRANTOR}")
        self.fs.create_space(ORG, space_id="sample-space")
        self.directory = OrgFsDirectoryStore(self.fs)
        self.directory.ensure_org_directory_roots(ORG)
        self.directory.put_org_meta(ORG, {"state": "active"})
        self.directory.put_device(ORG, device_row("device-a", GRANTOR))
        self.path = keys.entry_path(home, ENTRY_ID)
        self.ledger = home / keys.LEDGER_RELPATH
        self.resolver = SecretResolver(home, None)
        self.record_property = record_property
        self.events = []
        self.opens = []
        self.before_open = None
        self.now = 99
        self.consumer = self.new_consumer()
        self.put_grant("AA==")
        first = self.tick("first receipt")
        self.assert_owner(first, BEFORE, "AA==")
        assert first["events"] == [RECEIVED]
        assert self.events[0]["disk"]["key"] == BEFORE
        assert self.events[0]["fields"]["entryId"] == ENTRY_ID
        self.resolver.configure_model_service(
            ENTRY_ID, field_name="TOKEN", value="ordinary extra field", endpoint="https://sample.invalid/v1",
            protocol="openai-completions", vendor_id="deepseek",
        )
        self.resolver.write_user_provider(ENTRY_ID, {"BASE_URL": "https://sample.invalid/test"})
        initial = self.tick("owner metadata added")
        assert initial["events"] == initial["opens"] == []
        self.assert_owner(initial, BEFORE, "AA==")
        self.extra = initial["disk"]["extra"]
        assert self.extra["values"] == {"BASE_URL": "https://sample.invalid/test", "TOKEN": "ordinary extra field"}
        assert self.extra["routes"]["TOKEN"]["endpoint"] == "https://sample.invalid/v1"
        self.original = initial["disk"]

    def new_consumer(self):
        return GrantConsumer(
            orgfs=self.fs, home=self.home, state_dir=self.home / "state", owner=RECIPIENT["owner"],
            device_id=RECIPIENT["deviceId"], now_ms=lambda: self.now,
            logger=self._event, open_credential=self._open,
        )

    def put_grant(self, marker):
        self.directory.put_service_grant(ORG, GRANTOR, GRANT_ID, {
            "schemaVersion": 1, "grantId": GRANT_ID,
            "service": {"deviceId": "device-a", "port": 8447, "name": "edge", "protocol": "tcp", "note": None},
            "recipient": RECIPIENT, "grantedAtMs": 1, "expiresAtMs": None,
            "revokedAtMs": None, "credential": _credential(marker),
        })

    def _open(self, stored):
        marker = stored.grant.credential["payload"]["ciphertext"]
        self.opens.append(marker)
        if self.before_open is not None:
            self.before_open()
        return MARKERS[marker].encode()

    def disk(self):
        raw = self.path.read_bytes()
        info = self.path.stat()
        provider = json.loads(raw)
        key = read_user_provider_value(self.home, ENTRY_ID, "KEY")
        extra = {**provider, "values": {k: v for k, v in provider["values"].items() if k != "KEY"}} if "values" in provider else {}
        ledger = json.loads(self.ledger.read_bytes()) if self.ledger.exists() else {"entries": []}
        return {
            "entryIds": sorted(path.stem for path in self.path.parent.glob("*.json")),
            "key": key, "fieldDigest": _digest(key), "extra": extra,
            "providerDigest": hashlib.sha256(raw).hexdigest(), "size": info.st_size,
            "mtimeNs": info.st_mtime_ns, "inode": info.st_ino, "ledger": ledger,
        }

    def _event(self, _level, _component, name, **fields):
        if fields.get("grantId") == GRANT_ID:
            self.events.append({"name": name, "fields": fields, "nowMs": self.now, "disk": self.disk()})

    def tick(self, phase):
        event_start, open_start = len(self.events), len(self.opens)
        self.now += 1
        self.consumer.refresh()
        emitted = self.events[event_start:]
        received = sum(event["name"] == RECEIVED for event in self.events)
        result = {
            "phase": phase, "nowMs": self.now, "events": [event["name"] for event in emitted],
            "eventSnapshots": emitted, "opens": self.opens[open_start:], "disk": self.disk(),
            "initialReceived": int(received >= 1), "rotationReceived": max(0, received - 1),
            "ownsEntry": self.consumer.owns_entry(ENTRY_ID), "hasOwnership": self.consumer.has_key_ownership,
        }
        for event in emitted:
            assert {key: event["fields"][key] for key in ("org", "grantor", "grantId")} == {
                "org": ORG, "grantor": GRANTOR, "grantId": GRANT_ID,
            }
            assert event["nowMs"] == self.now
        self.record_property("rotation_observation", json.dumps(result, sort_keys=True))
        return result

    def assert_owner(self, observed, key, marker):
        disk = observed["disk"]
        assert disk["entryIds"] == [ENTRY_ID]
        assert disk["key"] == key and disk["fieldDigest"] == _digest(key)
        assert observed["ownsEntry"] and observed["hasOwnership"]
        assert disk["ledger"]["entries"] == [{
            "org": ORG, "grantId": GRANT_ID, "grantor": GRANTOR, "entryId": ENTRY_ID,
            "digest": _digest(key), "credentialDigest": _credential_sha(marker),
            "size": disk["size"], "mtimeNs": disk["mtimeNs"],
        }]

    def assert_extra(self, observed):
        assert observed["disk"]["extra"] == self.extra

    def fail_post_write_save(self, patch):
        write = keys.write_private_file_atomic
        attempts = []

        def fail(path, data):
            if path == self.ledger and read_user_provider_value(self.home, ENTRY_ID, "KEY") == AFTER:
                attempts.append(_digest(AFTER))
                raise OSError("synthetic ledger persistence fault after provider update")
            return write(path, data)

        patch.setattr(keys, "write_private_file_atomic", fail)
        return attempts


@pytest.fixture
def world(tmp_path, record_property):
    return _World(tmp_path / "home", record_property)


def _assert_rotated(world, observed):
    world.assert_owner(observed, AFTER, "AQ==")
    world.assert_extra(observed)
    assert observed["initialReceived"] == observed["rotationReceived"] == 1


def test_same_origin_rotation_updates_only_the_target_and_is_quiet_next_round(world):
    world.put_grant("AQ==")
    rotated = world.tick("rotate")
    steady = world.tick("next unchanged round")

    for observed in (rotated, steady):
        _assert_rotated(world, observed)
    assert rotated["events"] == [RECEIVED] and rotated["opens"] == ["AQ=="]
    assert rotated["eventSnapshots"][0]["disk"]["fieldDigest"] == _digest(AFTER)
    assert steady["events"] == steady["opens"] == []
    assert steady["disk"] == rotated["disk"]


def test_user_write_between_rotation_inspection_and_provider_lock_is_preserved(world):
    world.put_grant("AQ==")
    user_writes = []

    def owner_write():
        world.resolver.write_user_provider(ENTRY_ID, {"KEY": USER})
        user_writes.append(world.disk()["providerDigest"])

    world.before_open = owner_write
    raced = world.tick("owner writes before conditional update")
    world.before_open = None
    next_round = world.tick("retry with user value present")

    assert len(user_writes) == 1 and raced["opens"] == ["AQ=="]
    assert raced["events"] == [REJECTED]
    assert raced["eventSnapshots"][0]["fields"]["reason"] == "entry-modified"
    for observed in (raced, next_round):
        assert observed["disk"]["fieldDigest"] == _digest(USER)
        assert observed["disk"]["providerDigest"] == user_writes[0]
        assert observed["disk"]["ledger"]["entries"] == []
        assert not observed["ownsEntry"] and not observed["hasOwnership"]
        assert observed["initialReceived"] == 1 and observed["rotationReceived"] == 0
        world.assert_extra(observed)
    assert next_round["opens"] == []


def test_provider_write_lock_defers_rotation_then_retries(world):
    world.put_grant("AQ==")
    with ProcessFileLock(world.path.parent / ".write.lock") as lock:
        lock.acquire(timeout=1.0)
        blocked = world.tick("provider write lock held")
    retried = world.tick("provider write lock released")
    steady = world.tick("next unchanged round")

    world.assert_owner(blocked, BEFORE, "AA==")
    assert blocked["disk"]["ledger"]["entries"] == world.original["ledger"]["entries"]
    assert blocked["disk"]["providerDigest"] == world.original["providerDigest"]
    assert blocked["events"] == [REJECTED]
    assert blocked["eventSnapshots"][0]["fields"]["reason"] == "key-unavailable"
    assert blocked["initialReceived"] == 1 and blocked["rotationReceived"] == 0
    for observed in (retried, steady):
        _assert_rotated(world, observed)
    assert retried["events"] == [RECEIVED] and retried["opens"] == ["AQ=="]
    assert steady["events"] == steady["opens"] == []
    assert steady["disk"] == retried["disk"]


@pytest.mark.parametrize("rebuild", [False, True], ids=["same-consumer", "rebuilt-consumer"])
def test_completed_provider_write_recovers_from_ledger_save_failure(world, monkeypatch, rebuild):
    world.put_grant("AQ==")
    with monkeypatch.context() as patch:
        attempts = world.fail_post_write_save(patch)
        failed = world.tick("provider updated, ledger save failed")
    if rebuild:
        world.consumer = world.new_consumer()
    reopened = world.tick("ledger writable again")
    stable = world.tick("next unchanged round")

    assert attempts and set(attempts) == {_digest(AFTER)}
    assert failed["disk"]["fieldDigest"] == _digest(AFTER)
    assert failed["disk"]["ledger"]["entries"] == world.original["ledger"]["entries"]
    assert failed["events"] == [RECEIVED] and failed["opens"] == ["AQ=="]
    assert failed["eventSnapshots"][0]["disk"]["fieldDigest"] == _digest(AFTER)
    world.assert_extra(failed)
    for observed in (reopened, stable):
        _assert_rotated(world, observed)
        assert observed["events"] == observed["opens"] == []
        for field in ("providerDigest", "inode", "mtimeNs"):
            assert observed["disk"][field] == failed["disk"][field]


def test_rebuild_after_ledger_save_failure_keeps_a_later_user_write(world, monkeypatch):
    world.put_grant("AQ==")
    with monkeypatch.context() as patch:
        attempts = world.fail_post_write_save(patch)
        failed = world.tick("provider updated, ledger save failed")
    assert attempts and failed["disk"]["fieldDigest"] == _digest(AFTER)
    world.resolver.write_user_provider(ENTRY_ID, {"KEY": USER})
    owner_disk = world.disk()
    world.consumer = world.new_consumer()
    settled = world.tick("rebuild after owner writes")
    next_round = world.tick("next unchanged round")

    for observed in (settled, next_round):
        assert observed["disk"]["fieldDigest"] == _digest(USER)
        assert observed["disk"]["providerDigest"] == owner_disk["providerDigest"]
        assert observed["disk"]["ledger"]["entries"] == []
        assert not observed["ownsEntry"] and not observed["hasOwnership"]
        assert observed["initialReceived"] == observed["rotationReceived"] == 1
        world.assert_extra(observed)


def test_rebuild_after_ledger_save_failure_keeps_ownership_after_metadata_write(world, monkeypatch):
    world.put_grant("AQ==")
    with monkeypatch.context() as patch:
        attempts = world.fail_post_write_save(patch)
        failed = world.tick("provider updated, ledger save failed")
    assert attempts and failed["disk"]["fieldDigest"] == _digest(AFTER)
    assert failed["disk"]["ledger"]["entries"] == world.original["ledger"]["entries"]
    assert failed["events"] == [RECEIVED]

    new_url = "https://sample.invalid/user-updated-a-longer-base-url"
    world.resolver.write_user_provider(ENTRY_ID, {"BASE_URL": new_url})
    owner_disk = world.disk()
    assert owner_disk["size"] != failed["disk"]["size"]
    assert owner_disk["inode"] != failed["disk"]["inode"]
    assert owner_disk["fieldDigest"] == failed["disk"]["fieldDigest"]
    expected_extra = {**world.extra, "values": {**world.extra["values"], "BASE_URL": new_url}}
    assert owner_disk["extra"] == expected_extra
    world.record_property("owner_metadata_write", json.dumps(owner_disk, sort_keys=True))

    world.consumer = world.new_consumer()
    recovered = world.tick("rebuild after owner changes metadata only")
    steady = world.tick("next unchanged round")
    for observed in (recovered, steady):
        world.assert_owner(observed, AFTER, "AQ==")
        assert observed["initialReceived"] == observed["rotationReceived"] == 1
        assert observed["events"] == observed["opens"] == []
        assert observed["disk"]["extra"] == expected_extra
        assert not observed["disk"]["ledger"].get("rotations")
        for field in ("providerDigest", "inode", "mtimeNs", "size"):
            assert observed["disk"][field] == owner_disk[field]


def test_staged_only_rotation_does_not_claim_a_matching_user_value(world, monkeypatch):
    world.put_grant("AQ==")
    replace = os.replace
    attempts = []

    def fail_publication(source, destination):
        if destination == world.path:
            assert source.is_file()
            (rotation,) = world.disk()["ledger"]["rotations"]
            assert rotation["row"]["digest"] == _digest(AFTER)
            attempts.append(source)
            raise OSError("synthetic provider publish failure")
        return replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_publication)
        staged = world.tick("replacement staged, publication failed")
    assert len(attempts) == 1
    world.assert_owner(staged, BEFORE, "AA==")
    assert staged["disk"]["providerDigest"] == world.original["providerDigest"]
    assert staged["initialReceived"] == 1 and staged["rotationReceived"] == 0
    assert staged["events"] == [REJECTED]
    assert staged["eventSnapshots"][0]["fields"]["reason"] == "key-unavailable"
    world.record_property("staged_file_after_failure", json.dumps(attempts[0].exists()))

    world.resolver.write_user_provider(ENTRY_ID, {"KEY": AFTER})
    owner_disk = world.disk()
    assert owner_disk["fieldDigest"] == _digest(AFTER)
    world.record_property("owner_writes_staged_value", json.dumps(owner_disk, sort_keys=True))
    world.consumer = world.new_consumer()
    recovered = world.tick("rebuild after owner writes same staged value")
    steady = world.tick("next unchanged round")
    for observed in (recovered, steady):
        assert observed["disk"]["fieldDigest"] == _digest(AFTER)
        assert not observed["ownsEntry"] and not observed["hasOwnership"]
        assert observed["disk"]["ledger"]["entries"] == []
        assert not observed["disk"]["ledger"].get("rotations")
        assert observed["opens"] == []
        assert observed["initialReceived"] == 1 and observed["rotationReceived"] == 0
        world.assert_extra(observed)
        for field in ("providerDigest", "inode", "mtimeNs", "size"):
            assert observed["disk"][field] == owner_disk[field]
    assert not attempts[0].exists()
