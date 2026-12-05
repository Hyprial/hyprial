"""Device-key proofs bound to one owner, purpose and immutable payload."""

import base64
import hashlib
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from mobe.core.runtime.ports.interface import HandoffError

from .devices import DeviceRegistry


def digest(value: object) -> str:
    wire = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(wire.encode()).hexdigest()


def sign(
    registry: DeviceRegistry, device: str, keys: tuple[str, str, str], header: dict
) -> dict:
    kid, public, private = keys
    if registry.signing_key(device, kid) != public:
        raise HandoffError("device signing key is not registered")
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private, validate=True))
    if base64.b64encode(key.public_key().public_bytes_raw()).decode() != public:
        raise HandoffError("device signing key mismatch")
    signature = key.sign(header["purpose"].encode() + b"\x00" + digest(header).encode())
    return {
        "device": device,
        "keyId": kid,
        "signature": base64.b64encode(signature).decode(),
    }


def verify(registry: DeviceRegistry, device: str, proof: dict, header: dict) -> None:
    try:
        public = registry.signing_key(device, proof["keyId"])
        if proof["device"] != device or public is None:
            raise HandoffError("signer is not the admitted device")
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(public, validate=True)
        )
        key.verify(
            base64.b64decode(proof["signature"], validate=True),
            header["purpose"].encode() + b"\x00" + digest(header).encode(),
        )
    except (InvalidSignature, KeyError, TypeError, ValueError) as error:
        raise HandoffError("invalid device proof") from error
