"""Device membership converges independently of delivery order and login alias."""
from itertools import permutations

import pytest

from mobe.core.domain.cells.kinds.user.impl.devices import (
    DEVICE_MEMBERSHIP_PURPOSE,
    DeviceEvent,
    DeviceRegistry,
)
from mobe.core.domain.cells.kinds.user.user_key import crypto
from mobe.core.domain.cells.model import CellError
from mobe.core.domain.cells.ports import CellIdentity

UID = "u.12345678-1234-4321-8123-123456789abc"
ALICE = CellIdentity("user:" + UID, "https://issuer.example.org", "user:alice", home_bound=True)
PHONE = "d." + "a" * 32
LAPTOP = "d." + "b" * 32


def event(device=PHONE, generation=1, state="active", keys=None):
    kid, public, private = keys or crypto.generate()
    return DeviceEvent.sign(ALICE, device, generation, state, kid, public, private)


def test_concurrent_devices_revocation_and_rotation_are_order_independent():
    keys = crypto.generate()
    first = event(keys=keys)
    other = event(LAPTOP)
    revoked = event(state="revoked", keys=keys)
    rotated = event(generation=2)
    for seq in permutations((first, other, revoked)):
        registry = DeviceRegistry(ALICE, seq + (first,))
        assert registry.state(PHONE) == "revoked"
        assert registry.members() == (other.member,)
        assert registry.signing_key(PHONE, first.key_id) is None
        later = DeviceRegistry(ALICE, seq + (rotated, first))
        assert later.signing_key(PHONE, rotated.key_id) == rotated.public_key


def test_conflicting_keys_are_unusable_until_verified_higher_generation():
    first, competing = event(), event()
    for seq in ((first, competing), (competing, first)):
        registry = DeviceRegistry(ALICE, seq)
        assert registry.state(PHONE) == "conflict"
        assert registry.members() == ()
        assert registry.signing_key(PHONE, first.key_id) is None
        repair = event(generation=2)
        repaired = DeviceRegistry(ALICE, seq + (repair,))
        assert repaired.state(PHONE) == "active"
        assert repaired.members() == (repair.member,)


@pytest.mark.parametrize("field,value", [
    ("uid", "u.12345678-1234-4321-8123-000000000000"),
    ("issuer", "https://other.example.org"), ("generation", True),
    ("device", LAPTOP), ("state", "revoked"), ("purpose", "org.join"),
    ("privateKey", "not-a-key"),
])
def test_owner_scope_and_possession_proof_are_checked_on_admission(field, value):
    wire = event().wire()
    with pytest.raises(CellError):
        DeviceEvent.read(ALICE, {**wire, field: value})


def test_current_registry_checks_purpose_for_every_signature():
    trusted = event()
    registry = DeviceRegistry(ALICE, (trusted,))
    assert registry.state(PHONE) == "active"
    assert registry.signing_key(PHONE, trusted.key_id) == trusted.public_key
    assert registry.signing_key(LAPTOP, trusted.key_id) is None
    assert DeviceEvent.read(ALICE, trusted.wire()) == trusted
    assert trusted.purpose == DEVICE_MEMBERSHIP_PURPOSE
