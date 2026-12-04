"""One member's malformed grant document never hides anyone else's grants.

Decision (service grant documents fix, 2026-11-26): every parse or validation
failure of a single document, including ``RecursionError``, skips only that
document. Bodies over 64 KiB are refused by byte count before parsing, and
``credential`` must have the fixed key set and scalar types of the sealed
envelope. Bob writes in his own path, so the OrgFS author rule admits every one
of these documents.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFs
from mobe.core.domain.cells.service_grants import ServiceGrantService, is_grant_effective, load_org_service_grants
from mobe.core.domain.cells.service_grants import ipc as grant_ipc
from mobe.core.domain.cells.service_grants import service as grant_service
from mobe.core.domain.cells.service_grants.models import ServiceGrant

from tests.daemon.org_membership.storage.support import FakeFacade
from tests.daemon.service_grants.test_service_grants_core import (
    ORG,
    _as,
    _device,
    harness,
)

_FIXTURES = (harness,)
BETA = "group-beta"
BOB_GOOD = "sg.bbbbbbbbbbbbbbbbbbbbbbbbbb"
BOB_BAD = "sg.eeeeeeeeeeeeeeeeeeeeeeeeee"


def _record(grant_id: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schemaVersion": 1,
        "grantId": grant_id,
        "service": {"deviceId": "device-b", "port": 8447, "name": "svc", "protocol": "tcp", "note": None},
        "recipient": {"owner": "alice", "deviceId": "device-a"},
        "grantedAtMs": 1,
        "expiresAtMs": None,
        "revokedAtMs": None,
        "credential": None,
    }
    base.update(over)
    return base


def envelope_shape(grant_id: str = BOB_GOOD) -> dict[str, Any]:
    """A credential with the sealed envelope's exact key set and scalar types."""

    return {
        "header": {
            "v": 1,
            "alg": "A256GCM",
            "wrap": "X25519-HKDF-SHA256-A256GCM",
            "org": ORG,
            "grantId": grant_id,
            "service": {"owner": "bob", "deviceId": "device-b", "port": 8447},
            "recipient": {"owner": "alice", "deviceId": "device-a"},
            "encryptionKeyId": "x25519:" + "0" * 32,
        },
        "recipients": [
            {"recipientKeyId": "x25519:" + "0" * 32, "epk": "AA==", "nonce": "AA==", "wrappedDek": "AA=="}
        ],
        "payload": {"nonce": "AA==", "ciphertext": "AA=="},
    }


class _GrantDocumentFacade(FakeFacade):
    def _info(self, space_id, entry):
        info = super()._info(space_id, entry)
        if entry.kind == "doc":
            content = self._content[(space_id, entry.node_id)]
            return replace(info, size=len(content.encode("utf-8")))
        return info

    def listdir(self, space_id, node):
        return super().listdir(space_id, self.stat(space_id, node).path)

    def document_authors(self, space_id, node):
        return (self.stat(space_id, node).modified_by,)


@pytest.fixture
def grant_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fs = _GrantDocumentFacade(owner="user:bob")
    space = fs.create_space(ORG)
    fs.mkdir(space.space_id, "directory/service-grants")
    store = OrgFsDirectoryStore(cast(OrgFs, fs))
    events = []
    now = [100]
    app = SimpleNamespace(
        owner="user:bob", mobe_home=tmp_path,
        _require_orgfs_runtime=lambda: SimpleNamespace(facade=fs),
        _log=lambda _level, _component, event, **fields: events.append((event, fields)),
    )
    monkeypatch.setattr(grant_ipc, "read_device_record", lambda _home: SimpleNamespace(device_id="device-b"))
    monkeypatch.setattr(grant_service, "_now_ms", lambda: now[0])
    return SimpleNamespace(store=store, fs=fs, space=space.space_id, app=app, events=events, now=now)


@pytest.fixture(params=["revoked-with-credential", "unnamed-with-credential"])
def conflicting_grant(request: pytest.FixtureRequest):
    raw = _record(BOB_BAD, credential=envelope_shape(BOB_BAD))
    if request.param == "revoked-with-credential":
        raw["revokedAtMs"] = 20
        reason = "revoked"
    else:
        raw["service"]["name"] = None
        reason = "name"
    return raw, reason


def test_shared_grant_model_rejects_conflicting_credential_fields(conflicting_grant) -> None:
    raw, reason = conflicting_grant
    with pytest.raises(ValueError, match=reason):
        ServiceGrant.from_record(raw)


def test_batch_skips_conflicting_grant_and_keeps_valid_grants(grant_documents, conflicting_grant) -> None:
    raw, _reason = conflicting_grant
    named = _record(BOB_GOOD, credential=envelope_shape(BOB_GOOD))
    nameless = _record("sg.cccccccccccccccccccccccccc")
    nameless["service"]["name"] = None
    store = grant_documents.store
    for record in (raw, named, nameless):
        store.put_service_grant(ORG, "bob", record["grantId"], record)
    assert {grant_id for _owner, grant_id, _record_data in store.list_service_grants(ORG)} == {
        BOB_BAD, BOB_GOOD, nameless["grantId"],
    }
    loaded = {item.grant.grant_id: item.grant for item in load_org_service_grants(store, ORG)}
    assert loaded == {
        record["grantId"]: ServiceGrant.from_record(record) for record in (named, nameless)
    }
    assert all(is_grant_effective(grant, now_ms=100) for grant in loaded.values())


def test_owner_revoke_repairs_conflicting_grant_in_place(grant_documents, conflicting_grant) -> None:
    raw, _reason = conflicting_grant
    _assert_owner_revoke(grant_documents, raw, tombstone=True)


def test_owner_revoke_of_valid_grant_remains_idempotent(grant_documents) -> None:
    raw = _record(BOB_GOOD, credential=envelope_shape())
    assert ServiceGrant.from_record(raw).credential is not None
    _assert_owner_revoke(grant_documents, raw, tombstone=False)


def _assert_owner_revoke(world, raw, *, tombstone):
    grant_id = raw["grantId"]
    world.store.put_service_grant(ORG, "bob", grant_id, raw)
    path = f"directory/service-grants/bob/{grant_id}.json"
    before = world.fs.stat(world.space, path)
    params = {"org": ORG, "grantId": grant_id}
    assert grant_ipc.handle_service_grants(world.app, "service.revoke", params) == {
        "grantId": grant_id, "revoked": True,
    }
    after = world.fs.stat(world.space, path)
    assert (after.node_id, after.doc_id) == (before.node_id, before.doc_id)
    assert after.version != before.version
    repaired = world.store.read_service_grant(ORG, "bob", grant_id)
    assert repaired == {**raw, "credential": None, "revokedAtMs": world.now[0], "updatedAtMs": None}
    stored = ServiceGrant.from_record(repaired)
    assert stored.credential is None and stored.revoked_at_ms == world.now[0]
    assert not is_grant_effective(stored, now_ms=world.now[0])
    assert [item.grant for item in load_org_service_grants(world.store, ORG)] == [stored]
    world.now[0] += 1
    assert grant_ipc.handle_service_grants(world.app, "service.revoke", params) == {
        "grantId": grant_id, "revoked": False,
    }
    assert world.fs.stat(world.space, path).version == after.version
    assert world.store.read_service_grant(ORG, "bob", grant_id) == repaired
    assert [fields["tombstone"] for event, fields in world.events if event == "service.grant.revoked"] == [tombstone]


def _bob_writes_text(harness: dict[str, Any], grant_id: str, text: str) -> None:
    store: OrgFsDirectoryStore = harness["store"]
    runtime = harness["runtime"]
    space_id = store._space_id(ORG)
    with _as(runtime, "bob"):
        store._mkdir_if_absent(space_id, "directory/service-grants/bob")
        runtime.facade.write_text(space_id, f"directory/service-grants/bob/{grant_id}.json", text)


def _bob_writes(harness: dict[str, Any], grant_id: str, record: dict[str, Any]) -> None:
    _bob_writes_text(harness, grant_id, json.dumps(record))


def _seed_good_grants(harness: dict[str, Any]) -> str:
    service: ServiceGrantService = harness["service"]
    own = service.grant(org=ORG, port=8447, device="@members")["grant"]["grantId"]
    _bob_writes(harness, BOB_GOOD, _record(BOB_GOOD))
    return own


def _listed(service: ServiceGrantService, **kwargs: Any) -> tuple[list[str], list[str]]:
    view = service.grants(**kwargs)
    return (
        [item["grantId"] for item in view["granted"]],
        [item["grantId"] for item in view["received"]],
    )


def _deep_dict(depth: int) -> object:
    nested: object = {"x": 1}
    for _ in range(depth):
        nested = {"n": nested}
    return nested


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("[" * 100000 + "]" * 100000, id="deep-array-200k"),
        pytest.param("[" * 30000 + "]" * 30000, id="deep-array-under-64k"),
        pytest.param(json.dumps(_record(BOB_BAD, credential=_deep_dict(700))), id="nested-credential-700"),
    ],
)
def test_malformed_member_document_does_not_hide_valid_grants(
    harness: dict[str, Any], body: str
) -> None:
    """Each malformed body lists the other valid grants instead of raising."""

    service: ServiceGrantService = harness["service"]
    own = _seed_good_grants(harness)
    _bob_writes_text(harness, BOB_BAD, body)

    assert _listed(service, org=ORG) == ([own], [BOB_GOOD])
    assert _listed(service) == ([own], [BOB_GOOD])
    loaded = load_org_service_grants(harness["store"], ORG)
    assert sorted(item.grant.grant_id for item in loaded) == sorted([own, BOB_GOOD])
    assert service.revoke(org=ORG, grant_id="sg.zzzzzzzzzzzzzzzzzzzzzzzzzz") == {
        "grantId": "sg.zzzzzzzzzzzzzzzzzzzzzzzzzz",
        "revoked": False,
    }


def test_malformed_document_in_one_org_leaves_other_orgs_listed(harness: dict[str, Any]) -> None:
    """Listing every org keeps an unaffected org's grants when another org holds the bad document."""

    service: ServiceGrantService = harness["service"]
    store: OrgFsDirectoryStore = harness["store"]
    runtime = harness["runtime"]
    space = runtime.facade.create_space(BETA)
    runtime.facade.invite(space.space_id, "user:bob", "rw")
    store.ensure_org_directory_roots(BETA)
    store.put_device(BETA, _device("device-a", "alice"))
    beta = service.grant(org=BETA, port=8447, device="@members")["grant"]["grantId"]
    _bob_writes(harness, BOB_BAD, _record(BOB_BAD, credential=_deep_dict(700)))

    assert _listed(service) == ([beta], [])


def test_body_over_64_kib_is_skipped_by_byte_count(harness: dict[str, Any]) -> None:
    """A schema-valid document whose UTF-8 body exceeds 64 KiB is not read."""

    service: ServiceGrantService = harness["service"]
    text = json.dumps(_record(BOB_BAD))
    padded = text[:-1] + " " * (64 * 1024 - len(text) + 1) + "}"
    assert len(padded.encode("utf-8")) > 64 * 1024
    _bob_writes_text(harness, BOB_BAD, padded)
    _bob_writes(harness, BOB_GOOD, _record(BOB_GOOD))

    assert _listed(service, org=ORG) == ([], [BOB_GOOD])


@pytest.mark.parametrize(
    "credential",
    [
        pytest.param({"anything": True}, id="arbitrary-object"),
        pytest.param({**envelope_shape(), "sealedBy": "x"}, id="extra-top-key"),
        pytest.param({**envelope_shape(), "recipients": []}, id="no-recipient-row"),
        pytest.param({**envelope_shape(), "payload": {"nonce": 1, "ciphertext": "AA=="}}, id="non-string-nonce"),
        pytest.param(
            {**envelope_shape(), "header": {**envelope_shape()["header"], "v": True}},
            id="boolean-version",
        ),
        pytest.param(
            {**envelope_shape(), "header": {**envelope_shape()["header"], "service": {"owner": "bob"}}},
            id="short-header-service",
        ),
    ],
)
def test_credential_must_match_the_sealed_envelope_shape(
    harness: dict[str, Any], credential: dict[str, Any]
) -> None:
    """A credential that is not a sealed envelope invalidates its document."""

    service: ServiceGrantService = harness["service"]
    _bob_writes(harness, BOB_BAD, _record(BOB_BAD, credential=credential))
    _bob_writes(harness, BOB_GOOD, _record(BOB_GOOD, credential=envelope_shape()))

    view = service.grants(org=ORG)
    assert [item["grantId"] for item in view["received"]] == [BOB_GOOD]
    assert view["received"][0]["hasCredential"] is True


def test_reader_skips_mismatched_id_extra_key_and_members_with_credential(
    harness: dict[str, Any],
) -> None:
    """Each invalid document is skipped and the valid one stays."""

    service: ServiceGrantService = harness["service"]
    _bob_writes(harness, "sg.cccccccccccccccccccccccccc", _record("sg.dddddddddddddddddddddddddd"))
    _bob_writes(harness, "sg.ffffffffffffffffffffffffff", {**_record("sg.ffffffffffffffffffffffffff"), "owner": "alice"})
    _bob_writes(
        harness,
        "sg.gggggggggggggggggggggggggg",
        _record("sg.gggggggggggggggggggggggggg", recipient="@members", credential=envelope_shape()),
    )
    _bob_writes(harness, BOB_GOOD, _record(BOB_GOOD))

    assert _listed(service, org=ORG, include_revoked=True) == ([], [BOB_GOOD])


@pytest.mark.parametrize(
    "service_record",
    [
        pytest.param({"deviceId": "device-b", "port": 8447, "name": "../x", "protocol": "tcp", "note": None}, id="name-path"),
        pytest.param({"deviceId": "device-b", "port": 8447, "name": "svc", "protocol": "tcp", "note": "n" * 513}, id="note-513"),
        pytest.param({"deviceId": "device-b", "port": 8447, "name": "svc", "protocol": "tcp", "note": "a\nb"}, id="note-control"),
        pytest.param({"deviceId": "@device-b", "port": 8447, "name": "svc", "protocol": "tcp", "note": None}, id="device-selector"),
        pytest.param({"deviceId": "d" * 257, "port": 8447, "name": "svc", "protocol": "tcp", "note": None}, id="device-257"),
    ],
)
def test_reader_applies_the_write_rules_to_names_notes_and_identifiers(
    harness: dict[str, Any], service_record: dict[str, Any]
) -> None:
    """On the read side: a document the writer would refuse is skipped."""

    service: ServiceGrantService = harness["service"]
    _bob_writes(harness, BOB_BAD, _record(BOB_BAD, service=service_record))
    _bob_writes(harness, BOB_GOOD, _record(BOB_GOOD))

    assert _listed(service, org=ORG) == ([], [BOB_GOOD])
