"""Signed device membership records for a User Cell."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from mobe.core.domain.cells.model import CellError, CellMember
from mobe.core.domain.cells.ports import CellIdentity
from mobe.core.domain.cells.kinds.user.user_key.crypto import canonical_bytes, decode, key_id
from mobe.core.domain.cells.kinds.user.user_key.models import Error as UserKeyError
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
            private = Ed25519PrivateKey.from_private_bytes(decode(private_key, 32))
            public = decode(public_key, 32)
            if private.public_key().public_bytes_raw() != public or key_id(public) != key_id_value:
                raise ValueError
            signature = base64.b64encode(private.sign(_signing_input(values))).decode("ascii")
        except (ValueError, TypeError, CellError, UserKeyError):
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
            public = Ed25519PublicKey.from_public_bytes(decode(values["publicKey"], 32))
            if key_id(decode(values["publicKey"], 32)) != values["keyId"]:
                raise ValueError
            public.verify(decode(signature, 64), _signing_input(values))
        except (InvalidSignature, ValueError, TypeError, CellError, UserKeyError):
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
    return DEVICE_MEMBERSHIP_PURPOSE.encode("ascii") + b"\0" + canonical_bytes(values)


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

