# Decision notes (service grant recipient side, 2026-11-26):
# - The opened Key becomes one user-provider entry, named by the full
#   (org, grantor, grant id) document identity. A user entry that already
#   owns that name is never overwritten. A ledger row naming a different
#   destination cannot authorize a write to the derived name.
# - Recipient side fix (2026-11-27): the first write goes through identity's
#   create-only entry, which checks and writes under the record's own write
#   lock. The lstat beforehand only saves opening a credential for nothing;
#   an entry that appears after it is refused by identity ("entry-exists"),
#   never merged over.
# - Recipient side fix (2026-11-27): each ledger row also records a digest of
#   the credential ciphertext (never of the plaintext). When the grantor
#   replaces the ciphertext under the same origin, the credential is
#   opened again and, while the entry still holds the Key this slice wrote,
#   identity compares the KEY digest and replaces that field under one write
#   lock. Renewal keeps entry names, other values and their configured routes.
#   A user-written Key is left alone; a replacement that cannot be opened
#   keeps the entry and row, reports the reason, and is retried next tick.
#   A ledger row without the credential digest is not read (no migration:
#   nothing of this slice has shipped), which fails towards keeping files.
# - Ownership is proved by a private ledger, not by the name: one row per
#   origin naming the entry id and the digest of the Key value this
#   slice wrote into it. The proof is about the Key, not about the file: the
#   recipient is expected to rewrite the entry (binding it to a model
#   connection adds route metadata beside the value), and a granted Key must
#   still be taken back after that. An entry is deleted only when the ledger
#   claims it for the withdrawn grant AND its KEY field still holds the value
#   this slice wrote. An entry whose Key the user replaced, or one this slice
#   never wrote, is left alone.
# - The private ledger contains only metadata and digests. A create-only
#   write stages the file identity in the ledger before publication. Recovery
#   requires the published file to match that identity and the saved digest.
#   A same-name file with the same Key alone cannot establish ownership.
# - A steady tick only stats the entries (one lstat each): nothing is read,
#   rewritten or opened again while size and mtime are the recorded ones. A
#   changed stat is settled by reading the Key value once and comparing
#   digests. A missing entry is restored; one holding another Key stops being
#   managed.
# - The credential is opened only when can_open_grant_credential says so,
#   with the grantor from the document path, and only after two probes that
#   create nothing: this device's key record is there, and the key store's
#   lock is free (the periodic path never waits on the store's own 15 s lock).
#   Without a key record the store is never entered, so refusing a grant
#   leaves no directory and no lock file behind. No key is ever created here.
# - Plaintext never leaves these functions in a message: every failure carries
#   one of two fixed reasons, never the text of the underlying error.
#   "key-unavailable" means this device cannot open anything (no committed
#   account, no key, unusable or busy key store). "credential-unopenable"
#   means this device is fine but the credential is not sealed to it as this
#   exact grant: the store rebuilds the header from the grant fields and
#   refuses an envelope whose own header differs, which is what a copied or
#   mis-addressed ciphertext always is.
# - Received status (2026-11-27): a readonly query combines the ledger's
#   ownership claim with a regular-file lstat; it never reads the Key value.
# - Rotation records the staged file identity and new digests before the
#   provider rename. A private receipt written under the provider lock after
#   publication lets recovery verify the new Key after an owner edits other
#   fields. With only staging evidence, recovery needs the original file
#   identity. A successful recovery only repairs the ledger.
"""Write, keep and delete the user-provider entry of a granted Key."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import stat
from base64 import b32encode
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from hyprial.daemon.impl.desired_state import ServiceGrantOrigin
from hyprial.identity import (
    EncryptionKey,
    IdentityRecordError,
    SecretResolutionError,
    create_user_provider,
    machine_fingerprint,
    read_onboarding_subject,
    read_user_provider_value,
    update_user_provider_field_if_digest,
)
from hyprial.kernel import (
    DaemonRequestError,
    FileLockBusy,
    PrivateAccessUnsupported,
    ProcessFileLock,
    read_private_file,
    write_private_file_atomic,
)

from .derive import KEY_FIELD, DerivedGrant, Rejection

LEDGER_RELPATH = "state/service-grants/consumer-ledger.json"
CREDENTIAL_UNOPENABLE = "credential-unopenable"
KEY_UNAVAILABLE = "key-unavailable"
ENTRY_EXISTS = "entry-exists"
ENTRY_MODIFIED = "entry-modified"
PROVIDERS_DIRNAME = Path("secrets") / "providers"
_LOCK_PROBE_SECONDS = 0.25
_LOCK_POLL_SECONDS = 0.02


def entry_id_for_grant(org: str, grantor: str, grant_id: str) -> str:
    """The provider name determined by the grant's three stable document identifiers."""

    encoded = json.dumps((org, grantor, grant_id), separators=(",", ":")).encode("ascii")
    return "grant." + b32encode(hashlib.sha256(encoded).digest()).decode("ascii").rstrip("=").lower()


def entry_path(home: Path, entry_id: str) -> Path:
    return home / PROVIDERS_DIRNAME / f"{entry_id}.json"


@dataclass(frozen=True, slots=True)
class KeyRow:
    """The ledger's proof that one entry holds the Key this slice wrote for one grant.

    ``digest`` is the SHA-256 of the Key value as written and
    ``credential_digest`` the SHA-256 of the ciphertext it was opened from;
    ``size`` and ``mtime_ns`` describe the entry file right after the write,
    so a steady tick can tell an untouched entry by one lstat.
    """

    org: str
    grant_id: str
    grantor: str
    entry_id: str
    digest: str
    credential_digest: str
    size: int
    mtime_ns: int

    @property
    def key(self) -> ServiceGrantOrigin:
        return ServiceGrantOrigin(self.org, self.grantor, self.grant_id)

    def record(self) -> dict[str, Any]:
        return {
            "org": self.org,
            "grantId": self.grant_id,
            "grantor": self.grantor,
            "entryId": self.entry_id,
            "digest": self.digest,
            "credentialDigest": self.credential_digest,
            "size": self.size,
            "mtimeNs": self.mtime_ns,
        }


_ROW_TEXT = ("org", "grantId", "grantor", "entryId", "digest", "credentialDigest")
_ROW_INTS = ("size", "mtimeNs")


def _row_from_record(value: Any) -> KeyRow | None:
    if not isinstance(value, dict) or set(value) != set(_ROW_TEXT + _ROW_INTS):
        return None
    if not all(isinstance(value[name], str) for name in _ROW_TEXT):
        return None
    if not all(type(value[name]) is int for name in _ROW_INTS):
        return None
    return KeyRow(*(value[name] for name in _ROW_TEXT + _ROW_INTS))


def _publication_path(home: Path, publication_id: str) -> Path:
    return home / PROVIDERS_DIRNAME / f".service-grant-rotation.{publication_id}.published"


@dataclass(frozen=True, slots=True)
class _PendingPublication:
    row: KeyRow
    device: int
    inode: int
    publication_id: str | None

    @classmethod
    def from_record(cls, value: Any) -> _PendingPublication | None:
        if not isinstance(value, dict) or set(value) - {"row", "device", "inode", "publicationId"}:
            return None
        row = _row_from_record(value.get("row"))
        device, inode = value.get("device"), value.get("inode")
        if row is None or type(device) is not int or type(inode) is not int:
            return None
        publication_id = value.get("publicationId")
        if publication_id is not None and (
            not isinstance(publication_id, str) or len(publication_id) != 32
            or any(char not in "0123456789abcdef" for char in publication_id)
        ):
            return None
        return cls(row, device, inode, publication_id)

    def record(self) -> dict[str, Any]:
        record = {"row": self.row.record(), "device": self.device, "inode": self.inode}
        if self.publication_id is not None:
            record["publicationId"] = self.publication_id
        return record

    def matches_file(self, info: os.stat_result) -> bool:
        return (self.device, self.inode) == (info.st_dev, info.st_ino) and _unchanged(self.row, info)

    def published(self, home: Path, info: os.stat_result) -> bool | None:
        if self.matches_file(info):
            return True
        if self.publication_id is None:
            return False
        try:
            data, _ = read_private_file(_publication_path(home, self.publication_id), max_bytes=1)
        except FileNotFoundError:
            return False
        except (OSError, PrivateAccessUnsupported):
            return None
        return data == b"1"


class Ledger:
    """What this slice wrote, and which derived connections are alive right now."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows: dict[ServiceGrantOrigin, KeyRow] = {}
        self.publications: dict[ServiceGrantOrigin, _PendingPublication] = {}
        self._retired_publications: set[Path] = set()
        self.connections: set[str] = set()
        self._saved: str | None = None
        self._load()

    def _load(self) -> None:
        try:
            value = json.loads(self.path.read_bytes().decode("utf-8"))
            if value.get("schemaVersion") != 1 or not isinstance(value.get("entries"), list):
                return
            if not isinstance(value.get("connections"), list):
                return
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            return
        for item in value["entries"]:
            row = _row_from_record(item)
            if row is not None:
                self.rows[row.key] = row
        for field in ("creations", "rotations"):
            records = value.get(field)
            if not isinstance(records, list):
                continue
            for item in records:
                publication = _PendingPublication.from_record(item)
                if publication is None:
                    continue
                row = publication.row
                previous = self.rows.get(row.key)
                if field == "creations":
                    expected = entry_id_for_grant(row.org, row.grantor, row.grant_id)
                    if previous is not None or row.entry_id != expected or publication.publication_id is not None:
                        continue
                elif previous is None or row.entry_id != previous.entry_id:
                    continue
                self.publications[row.key] = publication
        self.connections = {name for name in value["connections"] if isinstance(name, str)}
        self._saved = self._serialize()

    def _serialize(self) -> str:
        rows = sorted(self.rows.values(), key=lambda row: row.key)
        record: dict[str, Any] = {
            "schemaVersion": 1,
            "entries": [row.record() for row in rows],
            "connections": sorted(self.connections),
        }
        for key in sorted(self.publications):
            field = "rotations" if key in self.rows else "creations"
            record.setdefault(field, []).append(self.publications[key].record())
        return json.dumps(record, sort_keys=True, separators=(",", ":"))

    def save(self) -> bool:
        """Write the ledger when it changed; ``False`` when the write failed."""

        text = self._serialize()
        if text != self._saved:
            try:
                write_private_file_atomic(self.path, (text + "\n").encode("utf-8"))
            except Exception:
                return False
            self._saved = text
        for path in tuple(self._retired_publications):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            self._retired_publications.discard(path)
        return True

    def claim(self, row: KeyRow) -> None:
        self.rows[row.key] = row

    def stage_publication(
        self, row: KeyRow, info: os.stat_result, publication_id: str | None = None,
    ) -> None:
        self.publications[row.key] = _PendingPublication(row, info.st_dev, info.st_ino, publication_id)
        if not self.save():
            self.publications.pop(row.key)
            raise OSError("could not persist the staged provider publication")

    def _retire_publication(self, key: ServiceGrantOrigin, home: Path) -> _PendingPublication:
        publication = self.publications.pop(key)
        if publication.publication_id is not None:
            self._retired_publications.add(_publication_path(home, publication.publication_id))
        return publication

    def finish_publication(self, key: ServiceGrantOrigin, home: Path) -> None:
        self.claim(self._retire_publication(key, home).row)

    def recover_publications(self, home: Path) -> set[ServiceGrantOrigin]:
        """Repair ownership for published entries and return pending reads to retry."""

        unavailable = set()
        for key, publication in tuple(self.publications.items()):
            row = publication.row
            path = entry_path(home, row.entry_id)
            state = _inspect(path)
            if state.info is None and state.occupied:
                unavailable.add(key)
                continue
            if state.info is not None:
                published = publication.published(home, state.info)
                matches = _key_still_ours(row, home) if published else published
                if matches and key not in self.rows:
                    latest = _inspect(path)
                    if latest.info is None and latest.occupied:
                        unavailable.add(key)
                        continue
                    matches = latest.info is not None and publication.matches_file(latest.info)
                if matches is None:
                    unavailable.add(key)
                    continue
                if matches:
                    self.claim(dataclasses.replace(row, size=state.info.st_size, mtime_ns=state.info.st_mtime_ns))
            self._retire_publication(key, home)
        return unavailable

    def row_of(self, grant: DerivedGrant) -> KeyRow | None:
        return self.rows.get(grant.origin)

    def release(self, key: ServiceGrantOrigin) -> KeyRow | None:
        self.publications.pop(key, None)
        return self.rows.pop(key, None)


class KeyUnavailable(Exception):
    """The credential could not be opened; ``reason`` is fixed and carries no material."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _key_missing() -> KeyUnavailable:
    return KeyUnavailable(KEY_UNAVAILABLE)


def default_opener(
    stored: Any, *, home: Path, state_dir: Path, owner: str, device_id: str
) -> bytes:
    """Open one granted credential with this device's key; never create a key store."""

    try:
        subject = read_onboarding_subject(home)
    except IdentityRecordError:
        raise _key_missing() from None
    except (OSError, ValueError, TypeError, AttributeError):
        raise _key_missing() from None
    if subject is None or not subject.device_uid or not subject.user_id:
        raise _key_missing()
    try:
        store = EncryptionKey.Store(
            state_dir=state_dir,
            kind="user",
            casdoor_sub=subject.user_id,
            device_uid=subject.device_uid,
            fingerprint=machine_fingerprint(),
        )
        if not _key_record_present(store.root / "key.json"):
            raise _key_missing()
        if not _lock_is_free(store.root / ".lock"):
            raise _key_missing()
        service = stored.grant.service
        assert service is not None
        opened = store.open_service_grant(
            dict(stored.grant.credential),
            org=stored.org,
            grant_id=stored.grant.grant_id,
            grantor=stored.grantor,
            service_device=service.device_id,
            port=service.port,
            recipient_owner=owner,
            recipient_device=device_id,
        )
    except DaemonRequestError as error:
        raise KeyUnavailable(
            KEY_UNAVAILABLE if str(error.code).startswith("USER_KEY_") else CREDENTIAL_UNOPENABLE
        ) from None
    except KeyUnavailable:
        raise
    except Exception:
        raise _key_missing() from None
    return opened


def _key_record_present(path: Path) -> bool:
    """Whether a key record is there to open with; ``True`` when that cannot be told.

    Entering the store's own lock creates its directory and lock file, so a
    device that has no key must be answered before that. Any doubt (an
    unreadable path, a directory) goes on to the store, which owns the verdict.
    """

    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _lock_is_free(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode):
        return True
    probe = ProcessFileLock(path)
    try:
        probe.acquire(timeout=_LOCK_PROBE_SECONDS, poll_interval=_LOCK_POLL_SECONDS)
    except (FileLockBusy, OSError):
        return False
    probe.release()
    return True


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def credential_digest(grant: DerivedGrant) -> str:
    """The SHA-256 of the grant's ciphertext as canonical JSON; it never sees a plaintext."""

    try:
        text = json.dumps(grant.stored.grant.credential, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        return ""
    return _digest(text)


def _key_still_ours(row: KeyRow, home: Path) -> bool | None:
    """Compare the Key through identity's rules, or return None when it cannot be read."""

    try:
        return _digest(read_user_provider_value(home, row.entry_id, KEY_FIELD)) == row.digest
    except Exception:
        return None


def stored_key(home: Path, origin: ServiceGrantOrigin) -> str | None:
    """Return the owned entry name only while its regular entry file is present.

    Ownership comes from the durable ledger; the file probe reads no Key value.
    A missing or non-regular entry is not reported as stored.
    """

    ledger = Ledger(Path(home) / LEDGER_RELPATH)
    row = ledger.rows.get(origin)
    if row is None:
        return None
    state = _inspect(entry_path(Path(home), row.entry_id))
    return row.entry_id if state.info is not None else None


@dataclass(frozen=True, slots=True)
class EntryState:
    """What the file at one entry path is, as far as a single lstat can tell."""

    info: os.stat_result | None
    occupied: bool

    @property
    def missing(self) -> bool:
        return self.info is None and not self.occupied


def _inspect(path: Path) -> EntryState:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return EntryState(None, False)
    except OSError:
        return EntryState(None, True)
    return EntryState(info if stat.S_ISREG(info.st_mode) else None, True)


@dataclass(frozen=True, slots=True)
class KeyOutcome:
    """What one credential-bearing grant did to its entry this tick.

    ``stored`` says the entry is on disk and claimed by the ledger;
    ``written`` says this tick is the one that put it there.
    """

    entry_id: str
    stored: bool
    written: bool = False
    rejection: Rejection | None = None

    @classmethod
    def refused(cls, grant: DerivedGrant, reason: str) -> KeyOutcome:
        return cls(
            entry_id_for_grant(grant.org, grant.grantor, grant.grant_id), False, False,
            Rejection(grant.org, grant.grant_id, grant.grantor, reason),
        )


def sync_entry(
    grant: DerivedGrant,
    ledger: Ledger,
    opener: Callable[[Any], bytes],
    home: Path,
) -> KeyOutcome:
    """Bring the entry of one effective, credential-bearing grant in line with the grant."""

    entry_id = entry_id_for_grant(grant.org, grant.grantor, grant.grant_id)
    path = entry_path(home, entry_id)
    row = ledger.row_of(grant)
    if row is not None and row.entry_id != entry_id:
        return KeyOutcome.refused(grant, KEY_UNAVAILABLE)
    state = _inspect(path)
    if row is None:
        if not state.missing:
            return KeyOutcome.refused(grant, ENTRY_EXISTS)
        return _restore(grant, ledger, opener, home, entry_id)
    if state.missing:
        ledger.release(row.key)
        return _restore(grant, ledger, opener, home, entry_id)
    if state.info is None:
        return KeyOutcome.refused(grant, KEY_UNAVAILABLE)
    if not _unchanged(row, state.info):
        matches = _key_still_ours(row, home)
        if matches is None:
            return KeyOutcome.refused(grant, KEY_UNAVAILABLE)
        if not matches:
            ledger.release(row.key)
            return KeyOutcome.refused(grant, ENTRY_MODIFIED)
        row = dataclasses.replace(row, size=state.info.st_size, mtime_ns=state.info.st_mtime_ns)
        ledger.claim(row)
    if row.credential_digest != credential_digest(grant):
        return _rotate(grant, ledger, opener, home, row)
    return KeyOutcome(entry_id, True)


def _unchanged(row: KeyRow, info: os.stat_result) -> bool:
    return info.st_size == row.size and info.st_mtime_ns == row.mtime_ns


def _open(grant: DerivedGrant, opener: Callable[[Any], bytes]) -> str:
    """The plaintext Key; failures raise :class:`KeyUnavailable` with a fixed reason only."""

    try:
        return opener(grant.stored).decode("utf-8")
    except KeyUnavailable:
        raise
    except Exception:
        raise KeyUnavailable(CREDENTIAL_UNOPENABLE) from None


def _written_row(grant: DerivedGrant, entry_id: str, text: str, info: os.stat_result) -> KeyRow:
    return KeyRow(
        grant.org, grant.grant_id, grant.grantor, entry_id, _digest(text),
        credential_digest(grant), info.st_size, info.st_mtime_ns,
    )


def _rotate(
    grant: DerivedGrant,
    ledger: Ledger,
    opener: Callable[[Any], bytes],
    home: Path,
    row: KeyRow,
) -> KeyOutcome:
    """The ciphertext changed: open it again and replace the Key of an entry that is still ours."""

    try:
        text = _open(grant, opener)
    except KeyUnavailable as error:
        return KeyOutcome(row.entry_id, True, False, Rejection(grant.org, grant.grant_id, grant.grantor, error.reason))

    publication_id = uuid4().hex

    def stage(info: os.stat_result) -> None:
        ledger.stage_publication(_written_row(grant, row.entry_id, text, info), info, publication_id)

    def record_publication() -> None:
        try:
            write_private_file_atomic(_publication_path(home, publication_id), b"1")
        except (OSError, PrivateAccessUnsupported):
            return

    try:
        outcome, info = update_user_provider_field_if_digest(
            home, row.entry_id, KEY_FIELD, row.digest, value=text,
            before_publish=stage, after_publish=record_publication,
        )
    except Exception:
        return KeyOutcome(row.entry_id, True, False, Rejection(grant.org, grant.grant_id, grant.grantor, KEY_UNAVAILABLE))
    if outcome != "updated" or info is None:
        ledger.release(row.key)
        return KeyOutcome.refused(grant, ENTRY_MODIFIED)
    ledger.finish_publication(row.key, home)
    return KeyOutcome(row.entry_id, True, True)


def _restore(
    grant: DerivedGrant,
    ledger: Ledger,
    opener: Callable[[Any], bytes],
    home: Path,
    entry_id: str,
) -> KeyOutcome:
    try:
        text = _open(grant, opener)
    except KeyUnavailable as error:
        return KeyOutcome.refused(grant, error.reason)

    def stage(info: os.stat_result) -> None:
        ledger.stage_publication(_written_row(grant, entry_id, text, info), info)

    try:
        create_user_provider(home, entry_id, {KEY_FIELD: text}, before_publish=stage)
    except SecretResolutionError as error:
        return KeyOutcome.refused(grant, ENTRY_EXISTS if error.category == "exists" else KEY_UNAVAILABLE)
    except Exception:
        return KeyOutcome.refused(grant, KEY_UNAVAILABLE)
    ledger.finish_publication(grant.origin, home)
    return KeyOutcome(entry_id, True, True)


def withdraw_entry(row: KeyRow, home: Path) -> str:
    """Retire only the Key the grant saved, preserving retryable failures."""

    try:
        outcome, _ = update_user_provider_field_if_digest(home, row.entry_id, KEY_FIELD, row.digest)
    except Exception:
        return "retry"
    return outcome


__all__ = [
    "CREDENTIAL_UNOPENABLE",
    "ENTRY_EXISTS",
    "ENTRY_MODIFIED",
    "KEY_UNAVAILABLE",
    "LEDGER_RELPATH",
    "credential_digest",
    "EntryState",
    "KeyOutcome",
    "KeyRow",
    "KeyUnavailable",
    "Ledger",
    "default_opener",
    "entry_id_for_grant",
    "entry_path",
    "sync_entry",
    "stored_key",
    "withdraw_entry",
]
