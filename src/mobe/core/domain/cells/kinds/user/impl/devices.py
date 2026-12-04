"""Signed device membership records for a User Cell."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from typing import Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from mobe.core.domain.cells.model import CellError, CellMember
from mobe.core.domain.cells.ports import CellIdentity
from mobe.kernel import is_device_id_segment

_FIELDS = frozenset({
    "authority", "issuer", "device", "generation", "state", "keyId", "publicKey",
    "purpose", "signature",
})
_STATES = frozenset({"active", "revoked"})
DEVICE_MEMBERSHIP_PURPOSE = "mobe-user-device-membership-v1"


@dataclass(frozen=True, slots=True)
class DeviceEvent:
    authority: str
    issuer: str
    device: str
    generation: int
    state: str
    key_id: str
    public_key: str
    purpose: str
    signature: str

    @property
    def member(self) -> CellMember:
        return CellMember(self.device, "device")

    @classmethod
    def sign(
        cls,
        identity: CellIdentity,
        device: str,
        generation: int,
        state: str,
        key_id_value: str,
        public_key: str,
        private_key: str,
    ) -> "DeviceEvent":
        values = {
            "authority": identity.authority,
            "issuer": identity.issuer,
            "device": device,
            "generation": generation,
            "state": state,
            "keyId": key_id_value,
            "publicKey": public_key,
            "purpose": DEVICE_MEMBERSHIP_PURPOSE,
        }
        _validate_values(values, identity)
        try:
            private = Ed25519PrivateKey.from_private_bytes(_decode_bytes(private_key, 32))
            public = _decode_bytes(public_key, 32)
            if private.public_key().public_bytes_raw() != public or _key_id(public) != key_id_value:
                raise ValueError
            signature = base64.b64encode(private.sign(_signing_input(values))).decode("ascii")
        except (ValueError, TypeError, CellError):
            raise CellError("device-proof-invalid", "device possession proof is invalid") from None
        return cls.from_values(values, signature)

    @classmethod
    def read(cls, identity: CellIdentity, value: object) -> "DeviceEvent":
        if not isinstance(value, dict) or set(value) != _FIELDS:
            raise CellError("device-record-invalid", "device record fields are invalid")
        signature = value.get("signature")
        values = {key: value[key] for key in _FIELDS if key != "signature"}
        _validate_values(values, identity)
        try:
            public_bytes = _decode_bytes(values["publicKey"], 32)
            public = Ed25519PublicKey.from_public_bytes(public_bytes)
            if _key_id(public_bytes) != values["keyId"]:
                raise ValueError
            public.verify(_decode_bytes(signature, 64), _signing_input(values))
        except (InvalidSignature, ValueError, TypeError, CellError):
            raise CellError("device-proof-invalid", "device possession proof is invalid") from None
        return cls.from_values(values, signature)

    @classmethod
    def from_values(cls, values: dict[str, object], signature: str) -> "DeviceEvent":
        return cls(
            values["authority"], values["issuer"], values["device"], values["generation"],
            values["state"], values["keyId"], values["publicKey"], values["purpose"], signature,
        )

    def wire(self) -> dict[str, object]:
        return {
            "authority": self.authority,
            "issuer": self.issuer,
            "device": self.device,
            "generation": self.generation,
            "state": self.state,
            "keyId": self.key_id,
            "publicKey": self.public_key,
            "purpose": self.purpose,
            "signature": self.signature,
        }


def _validate_values(values: dict[str, object], identity: CellIdentity) -> None:
    if not identity.home_bound or values.get("authority") != identity.authority or values.get("issuer") != identity.issuer:
        raise CellError("device-subject-mismatch", "device record is for another User Cell")
    device = values.get("device")
    if not isinstance(device, str) or not is_device_id_segment(device):
        raise CellError("device-record-invalid", "device reference is invalid")
    generation = values.get("generation")
    if type(generation) is not int or generation < 1:
        raise CellError("device-record-invalid", "device generation is invalid")
    if values.get("state") not in _STATES:
        raise CellError("device-record-invalid", "device state is invalid")
    if values.get("purpose") != DEVICE_MEMBERSHIP_PURPOSE:
        raise CellError("device-record-invalid", "device signature purpose is invalid")
    for key in ("authority", "issuer", "keyId", "publicKey"):
        if not isinstance(values.get(key), str) or not values[key]:
            raise CellError("device-record-invalid", "device record text is invalid")


def _signing_input(values: dict[str, object]) -> bytes:
    return DEVICE_MEMBERSHIP_PURPOSE.encode("ascii") + b"\0" + _canonical_bytes(values)


def _canonical_bytes(value: object) -> bytes:
    def checked(item: object, depth: int = 0) -> object:
        if depth > 20:
            raise ValueError
        if item is None or type(item) is bool:
            return item
        if type(item) is int and abs(item) <= 9007199254740991:
            return item
        if isinstance(item, str):
            item.encode("utf-8", errors="strict")
            return item
        if isinstance(item, list):
            return [checked(entry, depth + 1) for entry in item]
        if isinstance(item, dict) and all(isinstance(key, str) for key in item):
            return {
                key: checked(item[key], depth + 1)
                for key in sorted(item, key=lambda entry: entry.encode("utf-16-be"))
            }
        raise ValueError

    try:
        encoded = json.dumps(
            checked(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        if len(encoded) > 65536:
            raise ValueError
        return encoded
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError from None


def _decode_bytes(value: str, length: int) -> bytes:
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) != length or base64.b64encode(raw).decode() != value:
            raise ValueError
        return raw
    except (ValueError, TypeError):
        raise ValueError from None


def _key_id(public: bytes) -> str:
    return "ed25519:" + hashlib.sha256(public).hexdigest()[:32]


class DeviceRegistry:
    """Merge signed device events without allowing stale or conflicting keys."""

    def __init__(self, identity: CellIdentity, events: Iterable[DeviceEvent]) -> None:
        self.identity = identity
        self._events: dict[str, DeviceEvent | None] = {}
        self._generations: dict[str, int] = {}
        for event in events:
            checked = DeviceEvent.read(identity, event.wire())
            self._merge(checked)

    def _merge(self, event: DeviceEvent) -> None:
        current = self._events.get(event.device)
        if current is None and event.device in self._events:
            if event.generation > self._generations[event.device]:
                self._events[event.device] = event
                self._generations[event.device] = event.generation
            return
        if current is None:
            self._events[event.device] = event
            self._generations[event.device] = event.generation
            return
        if event.generation > current.generation:
            self._events[event.device] = event
            self._generations[event.device] = event.generation
        elif event.generation < current.generation:
            return
        elif event.key_id != current.key_id or event.public_key != current.public_key:
            self._events[event.device] = None
            self._generations[event.device] = event.generation
        elif event.state == "revoked" or current.state == "revoked":
            self._events[event.device] = event if event.state == "revoked" else current

    def state(self, device: str) -> str:
        event = self._events.get(device)
        if event is None:
            return "conflict" if device in self._events else "absent"
        return event.state

    def members(self) -> tuple[CellMember, ...]:
        return tuple(
            event.member
            for _, event in sorted(self._events.items())
            if event is not None and event.state == "active"
        )

    def signing_key(self, device: str, key_id_value: str) -> str | None:
        event = self._events.get(device)
        if event is None or event.state != "active" or event.key_id != key_id_value:
            return None
        return event.public_key

