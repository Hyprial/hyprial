"""Bind the internal device-change and UID push operations to the serving daemon."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from mobe.core.app.composition.cells import cell_runtime
from mobe.core.app.user_key.ipc import signer_for
from mobe.core.domain.cells.codec import decode, encode
from mobe.core.domain.cells.kinds.user.interface import (
    DeviceReceiver,
    DeviceRegistry,
    ReceivingDevice,
)
from mobe.core.edge.adapters.storage.user_delivery.interface import HandoffJournal
from mobe.core.edge.adapters.transport.network.interface import (
    push_selected_route,
    selected_route_available,
)
from mobe.core.runtime.ports.interface import HandoffError
from mobe.identity import read_device_record
from mobe.kernel import subject_cell_id


class OwnerDeviceDelivery:
    """Internal daemon operations; membership records come from the owner's admitted device registry."""

    def __init__(self, app, registry_for: Callable[[], DeviceRegistry]):
        registry = registry_for()
        runtime = cell_runtime(app)
        device = read_device_record(app.mobe_home)
        if (
            runtime is None
            or runtime.identity != registry.identity
            or not registry.identity.home_bound
        ):
            raise HandoffError("serving User Cell identity is unavailable")
        if device is None or not device.device_uid or device.owner != app.owner:
            raise HandoffError("local device identity is unavailable")
        local_device = "d." + device.device_uid
        self.app = app
        self.runtime = runtime
        self.cell_id = subject_cell_id(
            "user", registry.identity.authority.removeprefix("user:")
        )
        self.device = local_device
        self.registry_for = registry_for
        self.journal = HandoffJournal(
            app.state_dir / "user-receiver.sqlite3",
            registry.identity.authority,
            registry.identity.issuer,
            local_device,
        )

    @property
    def receiver(self):
        registry = self.registry_for()
        if (
            cell_runtime(self.app) is not self.runtime
            or registry.identity != self.runtime.identity
        ):
            raise HandoffError("serving device generation changed")
        return DeviceReceiver(
            self.device,
            registry,
            self.journal,
            lambda policy: selected_route_available(
                self.app, policy.adapter, policy.route
            ),
            lambda policy, request: push_selected_route(
                self.app, policy.adapter, policy.route, request
            ),
        )

    def _cell(self):
        cell = self.runtime.lookup(self.cell_id)
        if cell is None or cell.retired:
            raise HandoffError("owner cell is unavailable")
        return cell

    def _key(self):
        record = signer_for(self.app).store.load_for_signing()
        if (
            "d." + record.device_uid != self.device
            or record.casdoor_sub != self.app.user_id
            or not record.private_key
        ):
            raise HandoffError("local signing identity mismatch")
        return record.key_id, record.public_key, record.private_key

    def approve_initial(self, policy: ReceivingDevice, *, expect_revision: int) -> dict:
        return self.receiver.approve_initial(
            self._cell(),
            policy,
            expect_revision=expect_revision,
            signing_key=self._key(),
        )

    def select_initial(
        self, policy: ReceivingDevice, approvals: dict, *, expect_revision: int
    ):
        cell = self._cell()
        self.receiver.initialize(
            cell, policy, expect_revision=expect_revision, approvals=approvals
        )
        return self.runtime.update(
            cell.cell_id,
            params={**cell.params, "user.delivery": policy.document()},
            expect_revision=expect_revision,
        )

    def offer(self, successor: ReceivingDevice, *, expect_revision: int) -> dict:
        return self.receiver.offer(
            self._cell(),
            successor,
            expect_revision=expect_revision,
            signing_key=self._key(),
        )

    def release(
        self, successor: ReceivingDevice, ready: dict, *, expect_revision: int
    ) -> dict:
        cell = self._cell()
        evidence = self.receiver.release(
            cell,
            successor,
            ready,
            expect_revision=expect_revision,
            signing_key=self._key(),
        )
        return {
            "before": encode(cell),
            "successor": successor.document(),
            "handoff": evidence,
        }

    def accept(self, transfer: dict):
        before = decode(transfer["before"])
        successor = ReceivingDevice(**transfer["successor"])
        after = replace(
            before,
            params={**before.params, "user.delivery": successor.document()},
            revision=before.revision + 1,
        )
        rows = self.receiver.check_handoff(before, after, transfer["handoff"])
        current = self._cell()
        if current == before:
            current = self.runtime.update(
                current.cell_id, params=after.params, expect_revision=before.revision
            )
        if (
            current.revision != after.revision
            or current.params != after.params
            or current.members != before.members
        ):
            raise HandoffError("local cell changed during handoff")
        self.receiver.journal.install(successor.document(), rows)
        return current

    def deliver(self, request):
        return self.receiver.deliver(self._cell(), request)

    def receipt(self, request):
        return self.receiver.receipt(request)

    def listen(self, session, keys):
        from .peer import SelectedDeviceEndpoint

        return SelectedDeviceEndpoint(session, keys, self)
