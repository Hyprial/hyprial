from __future__ import annotations

from base64 import b64encode
from hashlib import sha256
from types import SimpleNamespace

import pytest

from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.service_grants import ipc as grant_ipc
from mobe.core.domain.cells.service_grants import service as grant_service
from mobe.identity import directory_device_path
from mobe.kernel import DaemonRequestError, ipc_errors
from tests.daemon.service_grants.fixes.test_reader_hardening import _GrantDocumentFacade, envelope_shape
from tests.daemon.service_grants.test_service_grants_core import ORG, _device

PORT = 8447
GRANT_ID = "sg." + "a" * 26
PUBLIC_BYTES = b"\x09" + bytes(31)
MARKER = b"plain test marker"


class _RecipientDirectory(_GrantDocumentFacade):
    members_now: tuple[SimpleNamespace, ...] = (SimpleNamespace(user="user:bob"),)

    def members(self, space_id):
        assert space_id in self._spaces
        return self.members_now

    def document_authors(self, space_id, node):
        path = self.stat(space_id, node).path
        if path == directory_device_path("bob", "device-b"):
            return ("user:bob",)
        return super().document_authors(space_id, node)


@pytest.mark.parametrize("operation", ["create", "renew"])
@pytest.mark.parametrize("eligibility", ["current-member", "removed-member", "missing-device"])
def test_grant_checks_current_recipient_eligibility_before_side_effects(
    operation, eligibility, tmp_path, monkeypatch,
):
    fs = _RecipientDirectory(owner="user:alice")
    space = fs.create_space(ORG)
    store = OrgFsDirectoryStore(fs)
    store.ensure_org_directory_roots(ORG)
    caller = _device("device-a", "alice")
    target = _device(
        "device-b", "bob",
        encryption_key_id="x25519:" + sha256(PUBLIC_BYTES).hexdigest()[:32],
        encryption_public_key=b64encode(PUBLIC_BYTES).decode("ascii"),
    )
    store.put_device(ORG, caller)
    if eligibility != "missing-device":
        store.put_device(ORG, target)
    assert store.is_member(ORG, "bob")
    assert (target in store.list_devices(ORG)) is (eligibility != "missing-device")

    if operation == "renew":
        store.put_service_grant(ORG, "alice", GRANT_ID, {
            "schemaVersion": 1,
            "grantId": GRANT_ID,
            "service": {"deviceId": "device-a", "port": PORT, "name": "svc", "protocol": "tcp", "note": None},
            "recipient": {"owner": "bob", "deviceId": "device-b"},
            "grantedAtMs": 10,
            "expiresAtMs": 200,
            "revokedAtMs": None,
            "credential": None,
        })
    if eligibility == "removed-member":
        fs.members_now = ()
        assert not store.is_member(ORG, "bob")
        assert target in store.list_devices(ORG)

    before = store.list_service_grants(ORG)
    app = SimpleNamespace(
        owner="user:alice",
        mobe_home=tmp_path,
        _require_orgfs_runtime=lambda: SimpleNamespace(facade=fs),
        _exposure_store=SimpleNamespace(list=lambda: ({"port": PORT},)),
    )
    monkeypatch.setattr(grant_ipc, "read_device_record", lambda _home: SimpleNamespace(device_id="device-a"))
    monkeypatch.setattr(grant_service, "_now_ms", lambda: 100)
    monkeypatch.setattr(grant_service, "generate_grant_id", lambda: GRANT_ID)
    effects = []

    def observe(effect):
        effects.append(effect)
        assert eligibility == "current-member", f"unexpected {effect} for an ineligible recipient"

    def read_key(home, entry_id, field_name):
        observe("read-key")
        assert (home, entry_id, field_name) == (tmp_path, "sample", "KEY")
        return MARKER.decode("ascii")

    def seal(value, **fields):
        observe("seal")
        assert value == MARKER and fields["recipient_public_key"] == PUBLIC_BYTES
        assert (fields["org"], fields["grant_id"]) == (ORG, GRANT_ID)
        assert (fields["recipient_owner"], fields["recipient_device"]) == ("bob", "device-b")
        dummy = envelope_shape(GRANT_ID)
        dummy["header"]["service"] = {"owner": "alice", "deviceId": "device-a", "port": PORT}
        dummy["header"]["recipient"] = {"owner": "bob", "deviceId": "device-b"}
        return dummy

    write_text = fs.write_text

    def write_grant(space_id, path, content, **kwargs):
        observe("write-document")
        assert space_id == space.space_id
        assert path == f"directory/service-grants/alice/{GRANT_ID}.json"
        return write_text(space_id, path, content, **kwargs)

    monkeypatch.setattr(grant_service, "read_user_provider_value", read_key)
    monkeypatch.setattr(grant_service.SealedEnvelope, "seal_service_grant", seal)
    monkeypatch.setattr(fs, "write_text", write_grant)
    params = {
        "org": ORG, "port": PORT, "device": "bob/device-b", "name": "svc", "expiresAtMs": 300,
        "credential": {"entryId": "sample", "fieldName": "KEY"},
    }
    if eligibility != "current-member":
        with pytest.raises(DaemonRequestError) as caught:
            grant_ipc.handle_service_grants(app, "service.grant", params)
        assert effects == []
        assert caught.value.code == (
            ipc_errors.SERVICE_NOT_AUTHORIZED if eligibility == "removed-member"
            else ipc_errors.SERVICE_DEVICE_UNAVAILABLE
        )
        assert store.list_service_grants(ORG) == before
        return

    result = grant_ipc.handle_service_grants(app, "service.grant", params)
    assert effects == ["read-key", "seal", "write-document"]
    assert result["updated"] is (operation == "renew")
    assert store.service_grant_ids(ORG, "alice") == [GRANT_ID]
    record = store.read_service_grant(ORG, "alice", GRANT_ID)
    assert record is not None
    assert record["grantedAtMs"] == (10 if operation == "renew" else 100)
    assert record["updatedAtMs"] == (100 if operation == "renew" else None)
    assert record["expiresAtMs"] == 300
    assert record["credential"]["header"]["recipient"] == {"owner": "bob", "deviceId": "device-b"}
