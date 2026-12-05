"""The old journal fences admissions before giving the new device its receipts."""

import json
from dataclasses import replace

import pytest

from mobe.core.domain.cells.codec import decode
from mobe.core.domain.cells.kinds.user.interface import (
    DeviceEvent,
    DeviceReceiver,
    DeviceRegistry,
    ReceivingDevice,
)
from mobe.core.domain.cells.kinds.user.user_key import crypto
from mobe.core.domain.cells.ports import CellIdentity
from mobe.core.edge.adapters.storage.user_delivery.interface import HandoffJournal
from mobe.core.runtime.ports.interface import HandoffError
from mobe.core.runtime.ports.user_delivery import (
    UserDeliveryRequest,
    UserDeliveryResult,
)

from .test_receiving_device import A, B, selected


def test_lost_reply_only_queries_the_original_operation(tmp_path):
    cell = decode(json.dumps(selected()))
    identity = CellIdentity(
        cell.authority, cell.params["user.issuer"], "user:demo", home_bound=True
    )
    keys = {device: crypto.generate() for device in (A, B)}
    registry = DeviceRegistry(
        identity,
        [
            DeviceEvent.sign(identity, device, 1, "active", *key)
            for device, key in keys.items()
        ],
    )
    old_policy = ReceivingDevice.from_cell(cell)
    new_policy = ReceivingDevice(B, 2, "work", "inbox")
    request = UserDeliveryRequest(
        "message", "key", cell.authority, "sender", "hello", "conversation"
    )
    pushes = []

    def lost_reply(policy, message):
        pushes.append((policy.device, message.idempotency_key))
        raise TimeoutError

    def node(device):
        journal = HandoffJournal(
            tmp_path / device, cell.authority, identity.issuer, device
        )
        return DeviceReceiver(
            device, registry, journal, lambda policy: True, lost_reply
        )

    before = replace(cell, params={"user.issuer": identity.issuer}, revision=1)
    approvals = {
        d: node(d).approve_initial(
            before, old_policy, expect_revision=1, signing_key=keys[d]
        )
        for d in keys
    }
    node(A).initialize(
        before, old_policy, expect_revision=before.revision, approvals=approvals
    )
    assert not node(A).deliver(cell, request).accepted
    assert not node(A).deliver(cell, request).accepted
    ready = node(B).offer(
        cell, new_policy, expect_revision=cell.revision, signing_key=keys[B]
    )
    with pytest.raises(HandoffError, match="original operation"):
        node(A).release(
            cell, new_policy, ready, expect_revision=cell.revision, signing_key=keys[A]
        )
    with pytest.raises(HandoffError):
        node(A).deliver(cell, replace(request, idempotency_key="another"))
    with pytest.raises(HandoffError):
        node(B).deliver(cell, request)
    final = UserDeliveryResult(request.message_id, True, native_message_id="native-1")
    assert node(A).reconcile(request, lambda original: final).accepted
    handoff = node(A).release(
        cell, new_policy, ready, expect_revision=cell.revision, signing_key=keys[A]
    )
    next_cell = replace(
        cell,
        revision=cell.revision + 1,
        params={**cell.params, "user.delivery": new_policy.document()},
    )
    wrong = {**handoff, "receipts": []}
    with pytest.raises(HandoffError, match="invalid device proof"):
        node(B).activate(cell, next_cell, wrong)
    with pytest.raises(HandoffError, match="stale"):
        node(A).release(
            cell,
            new_policy,
            ready,
            expect_revision=cell.revision - 1,
            signing_key=keys[A],
        )
    with pytest.raises(HandoffError, match="conflict"):
        node(A).receipt(replace(request, message="different content"))
    node(B).activate(cell, next_cell, handoff)
    node(B).activate(cell, next_cell, handoff)
    assert node(B).deliver(next_cell, request).native_message_id == "native-1"
    assert pushes == [(A, "key")]


def test_conflicting_first_votes_cannot_activate_two_receivers(tmp_path):
    before = decode(json.dumps(selected()))
    before = replace(
        before, revision=1, params={"user.issuer": before.params["user.issuer"]}
    )
    identity = CellIdentity(
        before.authority, before.params["user.issuer"], "user:demo", home_bound=True
    )
    keys = {device: crypto.generate() for device in (A, B)}
    registry = DeviceRegistry(
        identity,
        [DeviceEvent.sign(identity, d, 1, "active", *k) for d, k in keys.items()],
    )
    nodes = {
        d: DeviceReceiver(
            d,
            registry,
            HandoffJournal(tmp_path / d, before.authority, identity.issuer, d),
            lambda policy: True,
            lambda *_: pytest.fail("unexpected push"),
        )
        for d in keys
    }
    first = ReceivingDevice(A, 1, "work", "inbox")
    vote = nodes[A].approve_initial(
        before, first, expect_revision=1, signing_key=keys[A]
    )
    with pytest.raises(HandoffError, match="majority"):
        nodes[A].initialize(before, first, expect_revision=1, approvals={A: vote})
    alternate = replace(first, device=B)
    with pytest.raises(HandoffError, match="different initial selection"):
        nodes[A].approve_initial(
            before, alternate, expect_revision=1, signing_key=keys[A]
        )
    with pytest.raises(HandoffError, match="expected unconfigured"):
        nodes[B].approve_initial(before, first, expect_revision=2, signing_key=keys[B])
    with pytest.raises(HandoffError, match="invalid device proof"):
        nodes[B].initialize(
            before, alternate, expect_revision=1, approvals={A: vote, B: vote}
        )
