"""Typed, bounded native wire owner for one forwarding sidecar process."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from hyprial.kernel import (
    SERVICE_CONTROL_TIMEOUT_SECONDS,
    MEMBERSHIP_REPLY_MARGIN_SECONDS,
    ActorSpec,
    AdmissionResult,
    ipc_errors,
)

from .policy import ADMISSION_KEYS, ForwardingSidecarError, membership_wait_seconds
from .services import (
    ServiceControlError,
    _MapServiceSidecar,
    _SERVICE_COMMANDS,
    _ServiceStatusSidecar,
    _UnmapServiceSidecar,
    safe_service_error,
    validate_service_mapping,
)


@dataclass(frozen=True, slots=True)
class _StatusSidecar:
    operation_id: str


@dataclass(frozen=True, slots=True)
class _MapSidecarPeer:
    operation_id: str
    peer: str
    address: str
    slot: str


@dataclass(frozen=True, slots=True)
class _UnmapSidecarPeer:
    operation_id: str
    peer: str


@dataclass(frozen=True, slots=True)
class _ExposeSidecar:
    operation_id: str
    exposure: Mapping[str, object]
    admission: str
    keys: tuple[str, ...] = ()
    preserve_admission: bool = False


@dataclass(frozen=True, slots=True)
class _UnexposeSidecar:
    operation_id: str
    port: int


@dataclass(frozen=True, slots=True)
class _PeerKeySidecar:
    operation_id: str
    address: str


@dataclass(frozen=True, slots=True)
class _MembershipSidecar:
    operation_id: str
    op: str
    params: Mapping[str, Any]
    timeout: float
    deadline: float


@dataclass(frozen=True, slots=True)
class _DeriveClientKeySidecar:
    operation_id: str
    server_public: str


@dataclass(frozen=True, slots=True)
class _CloseSidecar:
    operation_id: str


class _SidecarReply:
    def __init__(self) -> None:
        self.ready = threading.Event()
        self.value: object | None = None
        self.error: BaseException | None = None
        self.leg = "sidecar-queue"


class ExposureControl:
    """Confirmed exposure configurations for one incarnation of the sidecar."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        self._lock = threading.Lock()
        self._applied: dict[int, dict[str, object]] = {}

    def _apply_exposure(
        self, exposure: Mapping[str, object], *, admission: str, keys: Sequence[str],
    ) -> dict[str, object]:
        applied = self._controller.expose(exposure, admission=admission, keys=keys)
        port = applied["port"]
        assert isinstance(port, int)
        self._applied[port] = dict(applied)
        return applied

    def expose(
        self, exposure: Mapping[str, object], *, admission: str, keys: Sequence[str] = (),
    ) -> dict[str, object]:
        with self._lock:
            return self._apply_exposure(exposure, admission=admission, keys=keys)

    def ensure_exposure(self, exposure: Mapping[str, object]) -> dict[str, object] | None:
        """Install with empty admission only if this configuration needs to be applied."""

        port = exposure.get("port")
        with self._lock:
            if isinstance(port, int) and self._applied.get(port) == exposure:
                return None
            return self._apply_exposure(exposure, admission=ADMISSION_KEYS, keys=())

    def unexpose(self, port: int) -> None:
        with self._lock:
            self._controller.unexpose(port)
            self._applied.pop(port, None)


class ForwardingControllerAuthority:
    """Typed, bounded native wire owner for one forwarding sidecar process."""

    def __init__(
        self,
        controller: Any,
        *,
        capacity: int = 16,
        timeout: float = 12.0,
        actor_host=None,
        exposure_control: ExposureControl | None = None,
    ):
        if capacity < 1 or timeout <= 0:
            raise ValueError("forwarding authority capacity and timeout must be positive")
        if actor_host is None:
            raise ValueError("forwarding controller authority requires an actor host")
        self._controller = controller
        self._exposure_control = exposure_control or ExposureControl(controller)
        self._capacity = capacity
        self._guard = threading.Lock()
        self._pending: dict[str, _SidecarReply] = {}
        self._closed = False
        self._timeout = timeout
        self._peers_reported: bool | None = None
        self._connection_telemetry: dict[str, Any] | None = None
        self._cell = actor_host.spawn(
            ActorSpec(
                name="forwarding-sidecar-io",
                handler_factory=lambda: self._receive,
                mailbox_capacity=capacity,
                supervision_profile="external_io",
            )
        )

    @property
    def pid(self) -> int | None:
        value = getattr(self._controller, "pid", None)
        return value if isinstance(value, int) else None

    @property
    def peers_reported(self) -> bool | None:
        with self._guard:
            return self._peers_reported

    @property
    def connection_telemetry(self) -> dict[str, Any] | None:
        with self._guard:
            return self._connection_telemetry

    @property
    def slots_reported(self) -> tuple[str, ...] | None:
        """The slot wire ids the sidecar reported, in request order.

        Read through to the wire owner rather than cached on the status
        path: the ``up`` answer already names the slots, and the tcp
        transport needs them before the first status poll.
        """

        value = getattr(self._controller, "slots_reported", None)
        if isinstance(value, tuple) and all(isinstance(item, str) for item in value):
            return value
        return None

    @property
    def server_public(self) -> str | None:
        return getattr(self._controller, "server_public", None)

    @property
    def supports_service_connect(self) -> bool:
        return getattr(self._controller, "supports_service_connect", False) is True

    def _require_service_capability(self) -> None:
        if not self.supports_service_connect:
            raise ServiceControlError(
                ipc_errors.SERVICE_SIDECAR_UNSUPPORTED,
                "forwarding sidecar does not support service connect",
            )

    def _call(
        self, command: object, *, service: bool = False, timeout: float | None = None
    ) -> object | None:
        operation_id = command.operation_id  # type: ignore[attr-defined]
        reply = _SidecarReply()
        with self._guard:
            if self._closed or len(self._pending) >= self._capacity:
                if service:
                    raise ServiceControlError(
                        ipc_errors.SERVICE_UNAVAILABLE,
                        "forwarding service I/O owner is closed or overloaded",
                    )
                raise ForwardingSidecarError("forwarding sidecar I/O owner overloaded")
            self._pending[operation_id] = reply
            admitted = self._cell.tell(command)
            if admitted is not AdmissionResult.ACCEPTED:
                self._pending.pop(operation_id)
                if service:
                    raise ServiceControlError(
                        ipc_errors.SERVICE_UNAVAILABLE,
                        "forwarding service I/O admission was refused",
                    )
                raise ForwardingSidecarError(
                    f"forwarding sidecar I/O admission {admitted.value}"
                )
        wait_timeout = min(self._timeout, SERVICE_CONTROL_TIMEOUT_SECONDS) if service else self._timeout
        if timeout is not None:
            wait_timeout = min(wait_timeout, timeout)
        membership = isinstance(command, _MembershipSidecar)
        if membership:
            wait_timeout = max(0.0, command.deadline - time.monotonic()) + MEMBERSHIP_REPLY_MARGIN_SECONDS
        if not reply.ready.wait(wait_timeout):
            if membership:
                raise ForwardingSidecarError(
                    f"Tailnet membership command {command.op} leg {reply.leg} timed out "
                    f"after {wait_timeout:g}s.",
                    code=ipc_errors.MEMBERSHIP_SIDECAR_TIMEOUT,
                    details={"operation": command.op, "leg": reply.leg,
                             "budgetSeconds": wait_timeout},
                )
            raise TimeoutError(
                f"forwarding sidecar command {operation_id} remains accepted"
            )
        if reply.error is not None:
            raise safe_service_error(reply.error) if service else reply.error
        return reply.value

    def _receive(self, command: object) -> None:
        try:
            if isinstance(command, _StatusSidecar):
                value = self._controller.status()
                reported = getattr(self._controller, "peers_reported", None)
                telemetry = getattr(self._controller, "connection_telemetry", None)
                with self._guard:
                    self._peers_reported = reported
                    self._connection_telemetry = telemetry
            elif isinstance(command, _MapSidecarPeer):
                value = self._controller.map_peer(
                    command.peer, command.address, command.slot
                )
            elif isinstance(command, _UnmapSidecarPeer):
                value = self._controller.unmap_peer(command.peer)
            elif isinstance(command, _ExposeSidecar) and command.preserve_admission:
                value = self._exposure_control.ensure_exposure(command.exposure)
            elif isinstance(command, _ExposeSidecar):
                value = self._exposure_control.expose(
                    command.exposure, admission=command.admission, keys=command.keys
                )
            elif isinstance(command, _UnexposeSidecar):
                value = self._exposure_control.unexpose(command.port)
            elif isinstance(command, _PeerKeySidecar):
                value = self._controller.peer_key(command.address)
            elif isinstance(command, _MembershipSidecar):
                remaining = command.deadline - time.monotonic()
                if remaining <= 0:
                    raise ForwardingSidecarError(
                        f"Tailnet membership command {command.op} timed out in the sidecar queue "
                        f"after {command.timeout:g}s.",
                        code=ipc_errors.MEMBERSHIP_SIDECAR_TIMEOUT,
                        details={"operation": command.op, "leg": "sidecar-queue",
                                 "budgetSeconds": command.timeout},
                    )
                with self._guard:
                    reply = self._pending.get(command.operation_id)
                    if reply is not None:
                        reply.leg = command.op
                value = self._controller.membership_request(
                    command.op, command.params, timeout=remaining
                )
            elif isinstance(command, _DeriveClientKeySidecar):
                value = self._controller.derive_client_key(command.server_public)
            elif isinstance(command, _MapServiceSidecar):
                value = self._controller.map_service(
                    command.name,
                    command.device_id,
                    command.address,
                    command.server_public,
                    command.remote_port,
                    command.record_generation,
                    command.local_port,
                )
            elif isinstance(command, _UnmapServiceSidecar):
                value = self._controller.unmap_service(command.name)
            elif isinstance(command, _ServiceStatusSidecar):
                value = self._controller.service_status()
            elif isinstance(command, _CloseSidecar):
                value = self._controller.close()
            else:
                raise TypeError("unsupported forwarding sidecar command")
            error = None
        except BaseException as caught:
            value = None
            error = safe_service_error(caught) if isinstance(command, _SERVICE_COMMANDS) else caught
        with self._guard:
            reply = self._pending.pop(command.operation_id, None)  # type: ignore[attr-defined]
            if reply is not None:
                reply.value = value
                reply.error = error
                reply.ready.set()

    def status(self) -> tuple[tuple[str, ...], dict[str, str]]:
        result = self._call(_StatusSidecar(uuid.uuid4().hex))
        assert isinstance(result, tuple)
        return result

    def map_peer(self, peer: str, address: str, slot: str, *, timeout: float | None = None) -> str:
        """Bind ``peer`` onto the fixed ``slot`` (protocol v7).

        Returns the bound slot wire id (the resolved id on a tcp growth
        bind); the fixed slot pool is the only mapping shape.
        """
        result = self._call(_MapSidecarPeer(uuid.uuid4().hex, peer, address, slot), timeout=timeout)
        assert isinstance(result, str)
        return result

    def unmap_peer(self, peer: str) -> None:
        self._call(_UnmapSidecarPeer(uuid.uuid4().hex, peer))

    def expose(
        self, exposure: Mapping[str, object], *, admission: str, keys: Sequence[str] = ()
    ) -> dict[str, object]:
        result = self._call(
            _ExposeSidecar(uuid.uuid4().hex, dict(exposure), admission, tuple(keys))
        )
        assert isinstance(result, dict)
        return result

    def ensure_exposure(self, exposure: Mapping[str, object]) -> dict[str, object] | None:
        result = self._call(
            _ExposeSidecar(uuid.uuid4().hex, dict(exposure), ADMISSION_KEYS, preserve_admission=True)
        )
        assert result is None or isinstance(result, dict)
        return result

    def unexpose(self, port: int) -> None:
        self._call(_UnexposeSidecar(uuid.uuid4().hex, port))

    def peer_key(self, address: str) -> dict[str, object]:
        result = self._call(_PeerKeySidecar(uuid.uuid4().hex, address))
        assert isinstance(result, dict)
        return result

    def membership_request(
        self, op: str, params: Mapping[str, Any], *, timeout: float | None = None
    ) -> dict[str, Any]:
        wait = membership_wait_seconds(op, timeout)
        result = self._call(
            _MembershipSidecar(uuid.uuid4().hex, op, dict(params), wait, time.monotonic() + wait)
        )
        assert isinstance(result, dict)
        return result

    def derive_client_key(self, server_public: str) -> str:
        result = self._call(
            _DeriveClientKeySidecar(uuid.uuid4().hex, server_public)
        )
        assert isinstance(result, str)
        return result

    def map_service(
        self,
        name: str,
        device_id: str,
        address: str,
        server_public: str,
        remote_port: int,
        record_generation: int,
        local_port: int = 0,
    ) -> dict[str, object]:
        self._require_service_capability()
        result = self._call(
            _MapServiceSidecar(
                uuid.uuid4().hex,
                name,
                device_id,
                address,
                server_public,
                remote_port,
                record_generation,
                local_port,
            ),
            service=True,
        )
        try:
            mapping = validate_service_mapping(result)
        except ServiceControlError as error:
            raise safe_service_error(error) from error
        if (
            mapping["name"] != name
            or mapping["deviceId"] != device_id
            or mapping["remotePort"] != remote_port
            or mapping["recordGeneration"] != record_generation
            or (local_port != 0 and mapping["localPort"] != local_port)
        ):
            raise ServiceControlError(
                ipc_errors.SERVICE_UNAVAILABLE,
                "forwarding service authority result is invalid",
            )
        return mapping

    def unmap_service(self, name: str) -> bool:
        self._require_service_capability()
        result = self._call(
            _UnmapServiceSidecar(uuid.uuid4().hex, name), service=True
        )
        if not isinstance(result, bool):
            raise ServiceControlError(
                ipc_errors.SERVICE_UNAVAILABLE,
                "forwarding service authority result is invalid",
            )
        return result

    def service_status(self) -> dict[str, object]:
        self._require_service_capability()
        result = self._call(_ServiceStatusSidecar(uuid.uuid4().hex), service=True)
        if not isinstance(result, dict) or set(result) != {"services"}:
            raise ServiceControlError(
                ipc_errors.SERVICE_UNAVAILABLE,
                "forwarding service authority result is invalid",
            )
        services = result["services"]
        if not isinstance(services, list):
            raise ServiceControlError(
                ipc_errors.SERVICE_UNAVAILABLE,
                "forwarding service authority result is invalid",
            )
        return {"services": [validate_service_mapping(item) for item in services]}

    def close(self) -> None:
        with self._guard:
            if self._closed:
                return
        self._call(_CloseSidecar(uuid.uuid4().hex))
        with self._guard:
            self._closed = True
        if not self._cell.stop(self._timeout):
            raise TimeoutError("forwarding sidecar I/O owner did not drain")
