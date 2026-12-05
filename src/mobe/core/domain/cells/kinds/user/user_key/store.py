# Decision record (service grant device encryption key, 2026-11-26: a bounded lock wait):
# - ``locked()`` and ``ensure()`` take an optional timeout for this store's
#   own file lock.  The default is the 15 s every existing caller waited
#   before, so none of them changes behaviour.
# - A caller on a periodic maintenance path passes a short one.  Before this,
#   a lock held by another process stalled that path for the full default,
#   once per call.  A lock not obtained in time is reported as
#   ``USER_KEY_QUARANTINED``, the code the fence already uses for a refused
#   lock; the store adds no new error code.
# - Only the wait is bounded.  Everything inside the lock (the fence checks,
#   the read, the write) is unchanged, and a lock that is obtained still
#   serialises readers and writers exactly as before.
"""Fenced daemon-state key storage; login is the only generation operation."""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mobe.core.runtime.agent.home.provisioner import AgentHomeProvisioner
from mobe.core.app.identity.impl.identity_slug import identity_slug
from mobe.kernel import (
    ProcessFileLock,
    atomic_json_write,
    inspect_private_file,
    ipc_errors,
    private_access_supported,
    read_private_file,
)
from .crypto import decode, generate, key_id
from .models import Error, Record


def unique_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError
        value[key] = item
    return value


class Store:
    def __init__(self, *, state_dir: Path, owner: str, subject: str,
                 device_uid: str, fingerprint: str):
        self.state_dir = Path(state_dir)
        self.owner = owner
        self.subject = subject
        self.device_uid = device_uid
        self.fingerprint = fingerprint
        try:
            slug = identity_slug(owner)
            if (not self.state_dir.is_absolute() or slug in {".", ".."}
                    or not slug[0].isalnum() or len(slug) > 200):
                raise ValueError
        except (ValueError, TypeError, IndexError):
            raise Error(ipc_errors.USER_KEY_QUARANTINED) from None
        self.root = self.state_dir / "identity" / "user-keys" / slug

    @staticmethod
    def supported() -> bool:
        """No permissive fallback for missing privacy or locking primitives."""
        return private_access_supported()

    @staticmethod
    def require_supported() -> None:
        if not Store.supported():
            raise Error(ipc_errors.USER_KEY_UNBOUND)

    def prepare(self) -> None:
        """Fence before every operation, including access to a cached Store."""
        self.require_supported()
        paths = (self.state_dir, self.state_dir / "identity", self.root.parent, self.root)
        try:
            for index, path in enumerate(paths):
                if not (path.exists() or path.is_symlink()):
                    try:
                        path.mkdir(mode=0o700, parents=index == 0)
                    except FileExistsError:
                        pass  # Concurrent creation is validated below.
                AgentHomeProvisioner.safe_directory(
                    path, self.owner, "user-key", mode=None if index == 0 else 0o700)
        except (OSError, RuntimeError, ValueError):
            raise Error(ipc_errors.USER_KEY_QUARANTINED) from None

    @staticmethod
    def check_file(path: Path, *, absent: bool = False) -> None:
        Store.require_supported()
        try:
            inspect_private_file(path)
        except FileNotFoundError:
            if absent:
                return
            raise Error(ipc_errors.USER_KEY_ABSENT) from None
        except (OSError, RuntimeError, ValueError):
            raise Error(ipc_errors.USER_KEY_QUARANTINED) from None

    @contextmanager
    def locked(self, *, timeout: float = 15.0):
        """Hold this store's file lock; ``timeout`` bounds the wait for a lock held elsewhere.

        A lock that is not free within ``timeout`` seconds is reported as
        ``USER_KEY_QUARANTINED``, the same code as any other refused fence.
        """

        self.prepare()
        path = self.root / ".lock"
        lock = ProcessFileLock(path)
        try:
            lock.acquire(timeout=timeout)
            self.check_file(path)
            self.prepare()
        except Error:
            raise
        except (OSError, RuntimeError, ValueError):
            raise Error(ipc_errors.USER_KEY_QUARANTINED) from None
        try:
            yield
        finally:
            lock.release()

    def _write(self, record: Record) -> None:
        self.prepare()
        self.check_file(self.root / "key.json", absent=True)
        atomic_json_write(self.root / "key.json", record.disk())

    def _read(self) -> Record:
        path = self.root / "key.json"
        self.check_file(path)
        try:
            raw, _ = read_private_file(path, max_bytes=16384)
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
            fields = {"schemaVersion", "algorithm", "keyId", "publicKey", "privateKey", "owner",
                      "subject", "deviceUid", "machineFingerprint", "createdAt", "state"}
            if (not isinstance(value, dict) or set(value) not in (fields, fields - {"privateKey"})
                    or type(value["schemaVersion"]) is not int or value["schemaVersion"] != 1
                    or value["algorithm"] != "Ed25519"
                    or value["state"] not in {"unbound", "bound", "quarantined", "retired"}
                    or any(not isinstance(v, str) or not v for k, v in value.items() if k != "schemaVersion")
                    or value["owner"] != self.owner):
                raise ValueError
            public = decode(value["publicKey"], 32)
            if value["keyId"] != key_id(public):
                raise ValueError
            private = value.get("privateKey")
            if private is not None:
                if Ed25519PrivateKey.from_private_bytes(decode(private, 32)).public_key().public_bytes_raw() != public:
                    raise ValueError
            elif value["state"] not in {"retired", "quarantined"}:
                raise ValueError
            record = Record(value["owner"], value["subject"], value["deviceUid"],
                            value["machineFingerprint"], value["keyId"], value["publicKey"],
                            private, value["createdAt"], value["state"])
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            raise Error(ipc_errors.USER_KEY_QUARANTINED) from None
        if (record.machine_fingerprint != self.fingerprint
                or record.device_uid != self.device_uid or record.subject != self.subject):
            if record.state != "quarantined":
                record = replace(record, state="quarantined")
                self._write(record)
        return record

    def load_for_signing(self) -> Record:
        """Private material is consumed by the local signer, never an IPC handler."""
        with self.locked():
            record = self._read()
            if record.state == "quarantined":
                raise Error(ipc_errors.USER_KEY_QUARANTINED)
            if record.state == "retired" or record.private_key is None:
                raise Error(ipc_errors.USER_KEY_UNBOUND)
            return record

    def status(self) -> dict:
        with self.locked():
            try:
                return self._read().public()
            except Error as error:
                if error.code != ipc_errors.USER_KEY_ABSENT:
                    raise
                return {"keyId": None, "publicKey": None, "state": "absent",
                        "bindingExp": None, "revocationSeq": None}

    def ensure(self, *, lock_timeout: float = 15.0) -> dict:
        """Idempotent login generation, without binding or network access.

        ``lock_timeout`` bounds the wait for the store's file lock; the
        default is the store's usual wait.
        """

        if any(not isinstance(v, str) or not v or len(v) > 1024
               for v in (self.owner, self.subject, self.device_uid, self.fingerprint)):
            raise Error(ipc_errors.USER_KEY_ABSENT)
        with self.locked(timeout=lock_timeout):
            try:
                record = self._read()
            except Error as error:
                if error.code != ipc_errors.USER_KEY_ABSENT:
                    raise
            else:
                if record.state in {"unbound", "bound"}:
                    return record.public()
                quarantine = self.root / "quarantine"
                try:
                    quarantine.mkdir(mode=0o700, exist_ok=True)
                    AgentHomeProvisioner.safe_directory(quarantine, self.owner, "quarantine", mode=0o700)
                    destination = quarantine / (record.key_id + ".json")
                    self.check_file(destination, absent=True)
                    # Scrub the current file first. A crash can leave only a
                    # quarantined public record, never an archived private key.
                    record = replace(record, private_key=None)
                    self._write(record)
                    atomic_json_write(destination, record.disk(include_private=False))
                except (OSError, RuntimeError, ValueError):
                    raise Error(ipc_errors.USER_KEY_QUARANTINED) from None
            kid, public, private = generate()
            record = Record(self.owner, self.subject, self.device_uid, self.fingerprint,
                            kid, public, private, datetime.now(UTC).isoformat())
            self._write(record)
            return record.public()
