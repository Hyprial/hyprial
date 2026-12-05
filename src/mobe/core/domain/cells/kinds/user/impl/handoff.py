"""Daemon-side handoff between two registered User Cell receiving devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, replace

from mobe.core.domain.cells.model import Cell
from mobe.core.runtime.ports.interface import (
    HandoffError,
    ReceivingJournal,
    UserDeliveryRequest,
    UserDeliveryResult,
)
from mobe.kernel import ipc_errors

from .devices import DeviceRegistry
from .proofs import digest, sign, verify
from .selection import ReceivingDevice

_PURPOSE = "mobe-user-delivery-handoff-v1"


def operation_identity(request: UserDeliveryRequest) -> tuple[str, str]:
    return (
        request.operation_key,
        digest(asdict(replace(request, attempt_id=None))),
    )


class DeviceReceiver:
    def __init__(
        self,
        device: str,
        registry: DeviceRegistry,
        journal: ReceivingJournal,
        available: Callable[[ReceivingDevice], bool],
        push: Callable[[ReceivingDevice, UserDeliveryRequest], UserDeliveryResult],
    ):
        self.device = device
        self.registry = registry
        self.journal = journal
        self.available = available
        self.push = push

    def _owner(self, cell: Cell) -> None:
        identity = self.registry.identity
        if (
            not identity.home_bound
            or cell.kind != "user"
            or cell.retired
            or cell.authority != identity.authority
            or cell.params["user.issuer"] != identity.issuer
        ):
            raise HandoffError("cell does not match bound identity")

    def _eligible(self, cell: Cell, selection: ReceivingDevice) -> None:
        if (
            not cell.has_member(selection.device)
            or self.registry.state(selection.device) != "active"
        ):
            raise HandoffError("receiving device is not an active member")

    def _local(self, cell: Cell, selection: ReceivingDevice) -> None:
        self._owner(cell)
        self._eligible(cell, selection)
        if selection.device != self.device or not self.available(selection):
            raise HandoffError("local device or adapter route unavailable")

    def _initial(
        self, cell: Cell, first: ReceivingDevice, expect_revision: int
    ) -> dict:
        self._owner(cell)
        self._eligible(cell, first)
        if (
            cell.revision != expect_revision
            or first.epoch != 1
            or ReceivingDevice.from_cell(cell) is not None
        ):
            raise HandoffError(
                "initial selection requires the expected unconfigured cell"
            )
        members = sorted(member.ref for member in cell.members)
        if members != [member.ref for member in self.registry.members()]:
            raise HandoffError(
                "initial selection requires the complete admitted device roster"
            )
        return {
            "purpose": "mobe-user-delivery-bootstrap-v1",
            "authority": cell.authority,
            "issuer": cell.params["user.issuer"],
            "cell": cell.cell_id,
            "revision": cell.revision,
            "members": members,
            "to": first.document(),
        }

    def approve_initial(self, cell, first, *, expect_revision, signing_key) -> dict:
        header = self._initial(cell, first, expect_revision)
        if first.device == self.device:
            self._local(cell, first)
        proof = sign(self.registry, self.device, signing_key, header)
        self.journal.vote(digest(header))
        return proof

    def initialize(
        self,
        cell: Cell,
        first: ReceivingDevice,
        *,
        expect_revision: int,
        approvals: dict,
    ) -> None:
        self._local(cell, first)
        header = self._initial(cell, first, expect_revision)
        if (
            first.device not in approvals
            or not set(approvals).issubset(header["members"])
            or len(approvals) * 2 <= len(header["members"])
        ):
            raise HandoffError("waiting for a majority of the initial device roster")
        for device, proof in approvals.items():
            verify(self.registry, device, proof, header)
        self.journal.initialize(first.document())

    def _operation(self, request: UserDeliveryRequest) -> tuple[str, str]:
        if request.owner != self.registry.identity.authority or not all(
            isinstance(value, str) and value
            for value in (
                request.message_id,
                request.idempotency_key,
                request.sender,
                request.conversation_id,
                request.message,
            )
        ):
            raise HandoffError("request does not identify an operation for this owner")
        return operation_identity(request)

    def _result(self, request, result):
        if result is not None and result.message_id != request.message_id:
            raise HandoffError("receipt message does not match operation")
        if result is None:
            return UserDeliveryResult(
                request.message_id, False, code=ipc_errors.SUBMIT_OUTCOME_UNKNOWN
            )
        if result.accepted or result.definitely_not_sent:
            operation, fingerprint = self._operation(request)
            self.journal.settle(operation, fingerprint, asdict(result))
        return result

    def receipt(self, request: UserDeliveryRequest) -> UserDeliveryResult:
        operation, fingerprint = self._operation(request)
        stored = self.journal.receipt(operation, fingerprint)
        if stored is None:
            return UserDeliveryResult(
                request.message_id, False, code=ipc_errors.SUBMIT_OUTCOME_UNKNOWN
            )
        return replace(UserDeliveryResult(**stored), duplicate=True)

    def reconcile(
        self, request: UserDeliveryRequest, query: Callable
    ) -> UserDeliveryResult:
        previous = self.receipt(request)
        if previous.accepted or previous.definitely_not_sent:
            return previous
        return self._result(request, query(request))

    def deliver(self, cell: Cell, request: UserDeliveryRequest) -> UserDeliveryResult:
        policy = ReceivingDevice.from_cell(cell)
        if policy is None:
            raise HandoffError("no selected receiver")
        self._local(cell, policy)
        operation, fingerprint = self._operation(request)
        if not self.journal.admit(policy.document(), operation, fingerprint):
            return self.receipt(request)
        try:
            result = self.push(policy, request)
        except (TimeoutError, ConnectionError):
            result = None
        return self._result(request, result)

    def _offer_header(self, cell, successor):
        return {
            "purpose": "mobe-user-delivery-ready-v1",
            "authority": cell.authority,
            "issuer": cell.params["user.issuer"],
            "cell": cell.cell_id,
            "revision": cell.revision,
            "to": successor.document(),
        }

    def offer(self, cell, successor, *, expect_revision, signing_key) -> dict:
        self._local(cell, successor)
        old = ReceivingDevice.from_cell(cell)
        if (
            old is None
            or cell.revision != expect_revision
            or successor.epoch != old.epoch + 1
        ):
            raise HandoffError("stale device selection")
        return sign(
            self.registry, self.device, signing_key, self._offer_header(cell, successor)
        )

    def release(
        self,
        cell: Cell,
        successor: ReceivingDevice,
        ready: dict,
        *,
        expect_revision: int,
        signing_key: tuple,
    ) -> dict:
        self._owner(cell)
        old = ReceivingDevice.from_cell(cell)
        if (
            old is None
            or old.device != self.device
            or cell.revision != expect_revision
            or successor.epoch != old.epoch + 1
        ):
            raise HandoffError("stale device selection")
        self._eligible(cell, successor)
        verify(
            self.registry, successor.device, ready, self._offer_header(cell, successor)
        )
        rows = self.journal.release(old.document(), successor.document())
        header = self._header(cell, old, successor, rows)
        return {
            "receipts": rows,
            "proof": sign(self.registry, self.device, signing_key, header),
        }

    def _header(self, cell, old, successor, rows) -> dict:
        return {
            "purpose": _PURPOSE,
            "authority": cell.authority,
            "issuer": cell.params["user.issuer"],
            "cell": cell.cell_id,
            "revision": cell.revision,
            "from": old.document(),
            "to": successor.document(),
            "receiptsDigest": digest(rows),
        }

    def check_handoff(self, before: Cell, after: Cell, handoff: dict) -> list:
        self._owner(before)
        old = ReceivingDevice.from_cell(before)
        new = ReceivingDevice.from_cell(after)
        if (
            old is None
            or new is None
            or new.epoch != old.epoch + 1
            or after.revision != before.revision + 1
        ):
            raise HandoffError("handoff does not match successive revisions")
        self._local(after, new)
        if (
            before.authority != after.authority
            or before.cell_id != after.cell_id
            or before.members != after.members
        ):
            raise HandoffError("handoff changed the cell subject or roster")
        rows = handoff.get("receipts")
        if not isinstance(rows, list):
            raise HandoffError("missing handoff receipts")
        verify(
            self.registry,
            old.device,
            handoff.get("proof"),
            self._header(before, old, new, rows),
        )
        return rows

    def activate(self, before: Cell, after: Cell, handoff: dict) -> None:
        rows = self.check_handoff(before, after, handoff)
        selection = ReceivingDevice.from_cell(after)
        self.journal.install(selection.document(), rows)
