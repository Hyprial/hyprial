"""Seed synthetic pre-cutover records and read their public inventory projections."""

from __future__ import annotations

import json
from pathlib import Path

from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.edge.adapters.storage.replicated_spaces.runtime import OrgFsRuntime
from mobe.core.domain.cells.service_grants import (
    effective_grants_for_service,
    load_org_service_grants,
)
from mobe.identity import (
    DeviceRecord,
    read_device_record,
    read_home_binding,
    write_device_record,
)
from tests.support.golden.app import NODE, ORG, OWNER, OWNER_UID, OWNER_USER


def installed_identity(home: Path) -> dict:
    path = home / "settings.json"
    settings = json.loads(path.read_text()) if path.exists() else {}
    settings["homeAccount"] = {
        "issuer": "https://issuer.example.test",
        "userId": OWNER_UID,
        "owner": OWNER,
    }
    path.write_text(json.dumps(settings))
    binding = read_home_binding(home)
    assert binding is not None
    write_device_record(
        home,
        DeviceRecord(
            NODE,
            OWNER,
            "nodekey:synthetic-server",
            "nodekey:synthetic-client",
            device_uid="89abcdef01234567a9abcdef01234567",
            name="sample-device",
        ),
    )
    device = read_device_record(home)
    assert device is not None
    return {
        "homeAccount": binding.as_dict(),
        "device": {
            "owner": device.owner,
            "deviceId": device.device_id,
            "deviceUid": device.device_uid,
            "keyGeneration": device.key_generation,
        },
    }


def installed_grants(home: Path) -> list[str]:
    runtime = OrgFsRuntime(home / "baseline-orgfs", node_id=NODE, author=OWNER_USER)
    try:
        runtime.facade.create_space(ORG)
        directory = OrgFsDirectoryStore(runtime.facade)
        directory.ensure_org_directory_roots(ORG)
        for grant_id, revoked in [("sg." + "a" * 26, None), ("sg." + "b" * 26, 20)]:
            directory.put_service_grant(
                ORG,
                OWNER,
                grant_id,
                {
                    "schemaVersion": 1,
                    "grantId": grant_id,
                    "service": {
                        "deviceId": NODE,
                        "port": 8447,
                        "name": "sample",
                        "protocol": "tcp",
                        "note": None,
                    },
                    "recipient": "@members",
                    "credential": None,
                    "grantedAtMs": 10,
                    "expiresAtMs": None,
                    "revokedAtMs": revoked,
                },
            )
        return effective_ids(directory)
    finally:
        runtime.close()


def effective_ids(directory: OrgFsDirectoryStore) -> list[str]:
    stored = load_org_service_grants(directory, ORG)
    assert len(stored) == 2
    active = effective_grants_for_service(
        stored, owner=OWNER_USER, device_id=NODE, port=8447, now_ms=30
    )
    return [item.grant.grant_id for item in active]


def read_installed_grants(home: Path) -> list[str]:
    runtime = OrgFsRuntime(home / "baseline-orgfs", node_id=NODE, author=OWNER_USER)
    try:
        return effective_ids(OrgFsDirectoryStore(runtime.facade))
    finally:
        runtime.close()
