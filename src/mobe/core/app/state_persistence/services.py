"""Typed desired-port helpers for service-connect durable mutations."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import uuid4

from mobe.core.runtime.agent.desired_state import ServiceGrantOrigin, ServiceRegistry
from .commands import (
    RecordHarnessRestoreSettlement,
    RemoveServiceConnection,
    SetServiceConnection,
    SetServiceRegistry,
)
from .commands import _snapshot_payload


class ServiceDesiredPortMixin:
    """Adds small typed mutations without creating a second persistence lane."""

    def harness_restore_settlement(self, operation_id: str):
        return self._owner.read_harness_restore_settlement(operation_id)

    def record_harness_restore_settlement(
        self, operation_id, attempted, restored, failed, deferred
    ):
        return self._owner._call(
            RecordHarnessRestoreSettlement(
                f"state-restore-record-{uuid4().hex}", operation_id,
                attempted, restored, failed, deferred,
            )
        )

    def set_service_connection(
        self, name: str, local_port: int, grant_origin: ServiceGrantOrigin | None = None,
    ):
        return self._owner._call(
            SetServiceConnection(f"state-service-set-{uuid4().hex}", name, local_port, grant_origin)
        )

    def remove_service_connection(self, name: str):
        return self._owner._call(
            RemoveServiceConnection(f"state-service-remove-{uuid4().hex}", name)
        )

    def set_service_registry(self, cache: Mapping[str, object] | ServiceRegistry | None):
        if cache is None or isinstance(cache, ServiceRegistry):
            frozen = cache
        elif isinstance(cache, Mapping):
            frozen = ServiceRegistry.from_json(cache)
        else:
            raise TypeError("service registry must be a mapping, ServiceRegistry, or None")
        return self._owner._call(
            SetServiceRegistry(
                f"state-service-registry-{uuid4().hex}",
                _snapshot_payload(frozen),
            )
        )
