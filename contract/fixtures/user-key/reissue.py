"""Re-sign the synthetic user-key binding fixture with the product's own names.

Usage::

    uv run --no-sync python contract/fixtures/user-key/reissue.py --write
    uv run --no-sync python contract/fixtures/user-key/reissue.py --check

Decision (2026-12-03, product rename): the binding and revocation tokens of
``bindings.json`` carry three claims the product names (``typ``, ``aud`` and
``owner``) under an RS256 signature. The rename changed those claims in the
product, so no signature made before it verifies again, and the private key
that signed the previous fixture was never committed. A new synthetic key
pair was generated once; its private key is stored beside the tokens it
signs, marked as test data. Nothing trusts this key: the fixture is
``synthetic-local-verification-only``, its issuer is under the reserved
``.invalid`` domain, and no product code names either. Every token can be
derived again: this script signs the documented claims and ``--check`` fails
when the file differs by one byte. The negative sample keeps its
construction, the binding token with one signature byte flipped.

``AUDIENCE`` and ``OWNER`` are the two claim values the product compares with
inline literals. They are repeated here and nowhere else, and
``test_the_reissue_script_reproduces_the_fixture_from_its_own_key`` fails if
the product's literals move away from them.
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from mobe.core.domain.cells.kinds.user.user_key import binding as product

FIXTURE = Path(__file__).with_name("bindings.json")
AUDIENCE = "mobe-user-key"
OWNER = "mobe"
KID = "test-rsa"
NOW = 1001
FLIPPED_BYTE = 5
BINDING_CLAIMS = {
    "iss": "https://issuer.test.invalid",
    "aud": AUDIENCE,
    "sub": "test-sub",
    "name": "alice@test.invalid",
    "owner": OWNER,
    "keyId": "ed25519:6f7c2da3c44932124d7f6d3e202d1f30",
    "publicKey": "gP9I7DbSp7QZlhwEewvqaX/e62Rg4upvzz10TvXrtF4=",
    "keyAlg": "Ed25519",
    "deviceUid": "test-device",
    "iat": 1000,
    "nbf": 1000,
    "exp": 2593000,
    "jti": "test-jti",
}
REVOCATION_CLAIMS = {
    "iss": "https://issuer.test.invalid",
    "aud": AUDIENCE,
    "sub": "test-sub",
    "seq": 1,
    "revokedKeyIds": [],
    "iat": 1000,
    "exp": 87400,
}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _sign(key: rsa.RSAPrivateKey, typ: str, claims: dict[str, object]) -> str:
    header = {"alg": "RS256", "kid": KID, "typ": typ}
    signing_input = "{}.{}".format(
        _b64(json.dumps(header, separators=(",", ":")).encode()),
        _b64(json.dumps(claims, separators=(",", ":")).encode()),
    )
    signature = key.sign(
        signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256()
    )
    return signing_input + "." + _b64(signature)


def tokens(key: rsa.RSAPrivateKey) -> dict[str, str]:
    """The three tokens the fixture holds, signed with ``key``."""

    binding = _sign(key, product.BINDING_TYP, BINDING_CLAIMS)
    revocations = _sign(key, product.REVOCATION_TYP, REVOCATION_CLAIMS)
    head, payload, signature = binding.split(".")
    raw = bytearray(base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)))
    raw[FLIPPED_BYTE] ^= 1
    return {"binding": binding, "revocations": revocations,
            "badSignature": f"{head}.{payload}.{_b64(bytes(raw))}"}


def private_key(fixture: dict[str, object]) -> rsa.RSAPrivateKey:
    key = serialization.load_pem_private_key(str(fixture["privateKeyPem"]).encode(), password=None)
    assert isinstance(key, rsa.RSAPrivateKey)
    return key


def regenerated(fixture: dict[str, object]) -> dict[str, object]:
    """The fixture as it must be, from its own key and the documented claims."""

    key = private_key(fixture)
    numbers = key.private_numbers().public_numbers
    return {
        "status": "synthetic-local-verification-only",
        "issuer": BINDING_CLAIMS["iss"],
        "now": NOW,
        "kid": KID,
        "n": str(numbers.n),
        "e": numbers.e,
        "publicKey": BINDING_CLAIMS["publicKey"],
        "privateKeyPem": fixture["privateKeyPem"],
        **tokens(key),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    options = parser.parse_args()
    existing = json.loads(FIXTURE.read_text())
    wanted = json.dumps(regenerated(existing), indent=2) + "\n"
    if options.check:
        if FIXTURE.read_text() != wanted:
            raise SystemExit(f"FAIL {FIXTURE.name} differs from its re-signed form")
        print(f"PASS {FIXTURE.name}")
        return
    FIXTURE.write_text(wanted)
    print(f"wrote {FIXTURE}")


if __name__ == "__main__":
    main()
