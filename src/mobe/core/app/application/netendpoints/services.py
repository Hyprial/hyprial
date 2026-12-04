# Decision notes (service grant recipient side, 2026-11-26):
# - The worker also starts for a home that has neither a protected record nor
#   persisted connections when the local Key ledger has ownership rows, or any
#   org holds an effective grant addressed to this device. The worker's grant
#   consumer handles expiry and retries through its normal cadence.
# - That startup question uses only an OrgFS runtime the daemon already has.
#   The grant consumer reads the device identity and ownership metadata once.
#   On a hit, the manager takes that same consumer so a second read cannot
#   discard the identity or ledger rows. With no ownership rows the existing
#   grant check reads the directory within a short budget.
# - A home with a record or with connections takes exactly the path it took
#   before the question is ever asked.
# - Integration fix (2026-11-27): a grant-only recipient whose first grant
#   arrives after startup must not wait for a service request either. While
#   no manager exists and an OrgFS runtime is already built, the maintenance
#   tick asks the same bounded startup question again, at most once every
#   GRANT_RECHECK_SECONDS (the first tick after startup asks once more). The
#   tick only starts a short-lived thread and returns; at most one check runs
#   at a time, and a failure is logged as service.grant.recheck_failed and
#   never reaches the tick. A hit builds the manager under the manager lock,
#   after which the tick stops asking. Daemon shutdown calls
#   _stop_grant_recheck before closing service-connect: the stop flag is set
#   under the same lock, so a check that answers after it never builds a
#   manager. A home without an OrgFS runtime is never asked, so the recheck
#   builds nothing for it.
# - The service manager owns its private scheduler; it must not shut down the
#   application's shared maintenance scheduler during its earlier close.
"""Service-connect composition over existing daemon-owned authorities."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mobe.core.domain.cells.kinds.org.network.ipc import invalid_device_diagnostics
from mobe.core.edge.services.service_connect import ServiceManager
from mobe.core.domain.cells.service_grants.consumer import (
    GrantConsumer,
    device_id_of,
    has_effective_grant,
)

GRANT_RECHECK_SECONDS = 60.0
GRANT_RECHECK_STOP_SECONDS = 1.0
RECHECK_FAILED_EVENT = "service.grant.recheck_failed"


class _ServiceScheduler:
    """One long-lived cadence thread, created only for an active manager."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._scheduled: dict[str, tuple[float, int, Callable[[int], None]]] = {}
        self._closed = False
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="service-connect-scheduler",
        )
        self._thread.start()

    def schedule(
        self,
        key: str,
        generation: int,
        delay: float,
        callback: Callable[[int], None],
    ) -> bool:
        with self._condition:
            if self._closed:
                return False
            self._scheduled[key] = (
                time.monotonic() + max(0.0, delay),
                generation,
                callback,
            )
            self._condition.notify()
            return True

    def cancel(self, key: str) -> None:
        with self._condition:
            self._scheduled.pop(key, None)
            self._condition.notify()

    def shutdown(self, timeout: float) -> bool:
        with self._condition:
            self._closed = True
            self._scheduled.clear()
            self._condition.notify_all()
        self._thread.join(max(0.0, timeout))
        return not self._thread.is_alive()

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._closed and not self._scheduled:
                    self._condition.wait()
                if self._closed:
                    return
                key, scheduled = min(
                    self._scheduled.items(), key=lambda item: item[1][0]
                )
                deadline, generation, callback = scheduled
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    self._condition.wait(remaining)
                    continue
                if self._scheduled.get(key) != scheduled:
                    continue
                self._scheduled.pop(key, None)
            try:
                callback(generation)
            except BaseException:
                # The callback owns diagnostics and rescheduling. One bad
                # reconcile must not create replacement scheduler threads.
                continue


def _access_record_present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        # An unreadable or otherwise invalid present record activates the
        # fail-closed manager so the operator gets one transition diagnostic.
        return True
    return True


class _ServiceConnectOpsMixin:
    """Compose and expose one service manager without owning its dependencies."""

    def _service_controller(self) -> object | None:
        backend = self._forwarding_backend()
        return None if backend is None else getattr(backend, "controller", None)

    def _start_service_connect(self, *, force: bool = False) -> None:
        if self._start_service_admission():
            self._service_admission_changed("sidecar-installed")
        if self._service_manager is not None:
            return
        with self._service_manager_lock:
            if self._service_manager is not None:
                return
            state = self._service_state()
            access_path = self._service_access_path()
            runtime = None
            grant_source = None
            if not force:
                snapshot = state.load()
                if not snapshot.service_connections and not _access_record_present(
                    access_path
                ):
                    runtime = self._orgfs_runtime
                    grant_source = self._held_grant(runtime)
                    if grant_source is None:
                        return
            self._build_service_manager(state, access_path, runtime, grant_source=grant_source)

    def _start_service_admission(self) -> bool:
        """Install admission after forwarding and OrgFS startup are complete."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return False
        with self._service_admission_lock:
            if self._forwarding_supervisor is None or self._orgfs_runtime is None:
                return False
            if getattr(self, "_service_admission_cadence", None) is not None:
                return False
            from mobe.core.domain.cells.service_grants.enforcement.wiring import install

            install(self)
            return True

    def _service_admission_installed(self) -> None:
        """Re-derive admission after the sidecar is installed."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return
        self._start_service_admission()
        self._service_admission_changed("sidecar-installed")

    def _service_admission_changed(self, method: str) -> None:
        """Mark admission stale after a grant, exposure, or sidecar change."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return
        self._start_service_admission()
        from mobe.core.domain.cells.service_grants.enforcement.wiring import (
            mark_stale,
            trigger_failed,
        )

        failure = mark_stale(self)
        if failure is not None:
            trigger_failed(self, method, failure)

    def _service_port_unexposing(self, port: int, remove: Any) -> Any:
        """Remove a port and revoke its admission without reopening it."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return remove()
        self._start_service_admission()
        from mobe.core.domain.cells.service_grants.enforcement.wiring import unexpose_port

        return unexpose_port(self, port, remove)

    def _retire_service_admission(self) -> None:
        """Close admission before its forwarding supervisor goes away."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return
        with self._service_admission_lock:
            if self._forwarding_supervisor is None or self._orgfs_runtime is None:
                return
            if (
                getattr(self, "_service_admission_cadence", None) is None
                and getattr(self, "_service_admission_enforcer", None) is None
            ):
                return
            from mobe.core.domain.cells.service_grants.enforcement.wiring import retire

            retire(self)

    def _offer_service_admission_tick(self) -> None:
        """Offer a maintenance tick after ensuring admission is installed."""

        if self._forwarding_supervisor is None or self._orgfs_runtime is None:
            return
        self._start_service_admission()
        from mobe.core.domain.cells.service_grants.enforcement.wiring import offer_tick

        try:
            offer_tick(self)
        except Exception as error:  # noqa: BLE001 - one concern of the tick
            self._log(
                "warn",
                "service",
                "service.grant.admission_tick_deferred",
                errorType=type(error).__name__,
            )

    def _service_state(self) -> object:
        return getattr(
            self._state_persistence,
            "settled_desired",
            self.desired_state,
        )

    def _service_access_path(self) -> Path:
        return self.mobe_home / "state" / "tailcat" / "service-access.json"

    def _build_service_manager(
        self, state, access_path: Path, runtime, *, grant_source: GrantConsumer | None,
    ) -> None:
        """Build and keep the manager; the caller holds the manager lock."""

        scheduler = _ServiceScheduler()
        try:
            manager = ServiceManager(
                orgfs=(runtime or self._require_orgfs_runtime()).facade,
                state=state,
                persistence_late_result=self._state_persistence.result,
                controller_factory=self._service_controller,
                access_path=access_path,
                scheduler=scheduler,
                service_discovery=self._service_discovery,
                actor_host=self._agent_session_domains.actor_hosts.host_for("service-connect"),
                derived_source=grant_source if grant_source is not None else self._grant_source(),
            )
        except BaseException:
            scheduler.shutdown(5.0)
            raise
        self._service_manager = manager

    def _recheck_grant_only_start(self, now: float) -> None:
        """From the maintenance tick: ask the startup grant question again, off the tick.

        ``now`` is the tick's monotonic time. Returns at once in every case and
        never raises.
        """

        try:
            if self._service_manager is not None or self._grant_recheck_stopped:
                return
            runtime = self._orgfs_runtime
            if runtime is None or now < self._grant_recheck_due:
                return
            with self._grant_recheck_lock:
                if self._grant_recheck_stopped:
                    return
                running = self._grant_recheck_thread
                if running is not None and running.is_alive():
                    return
                self._grant_recheck_due = now + GRANT_RECHECK_SECONDS
                thread = threading.Thread(
                    target=self._grant_recheck_run,
                    args=(runtime,),
                    daemon=True,
                    name="service-grant-recheck",
                )
                self._grant_recheck_thread = thread
                thread.start()
        except Exception as error:
            self._grant_recheck_failed(error)

    def _grant_recheck_run(self, runtime) -> None:
        try:
            grant_source = self._held_grant(runtime)
            if grant_source is None:
                return
            with self._service_manager_lock:
                if self._grant_recheck_stopped or self._service_manager is not None:
                    return
                if self._orgfs_runtime is not runtime:
                    return
                self._build_service_manager(
                    self._service_state(), self._service_access_path(), runtime, grant_source=grant_source
                )
        except Exception as error:
            self._grant_recheck_failed(error)

    def _grant_recheck_failed(self, error: Exception) -> None:
        try:
            self._log("warn", "service", RECHECK_FAILED_EVENT, errorType=type(error).__name__)
        except Exception:
            pass

    def _stop_grant_recheck(self, timeout: float = GRANT_RECHECK_STOP_SECONDS) -> bool:
        """Stop asking for good; ``True`` once no check is still running."""

        with self._service_manager_lock:
            self._grant_recheck_stopped = True
        thread = self._grant_recheck_thread
        if thread is None:
            return True
        thread.join(max(0.0, timeout))
        return not thread.is_alive()

    def _held_grant(self, runtime) -> GrantConsumer | None:
        """Prepare the consumer when a held grant or Key ownership warrants starting it."""

        if runtime is None:
            return None
        device_id = device_id_of(self.mobe_home)
        if not device_id:
            return None
        source = self._grant_source(runtime, device_id=device_id)
        if source.has_key_ownership or has_effective_grant(
            orgfs=runtime.facade,
            home=self.mobe_home,
            owner=self.owner,
            device_id=device_id,
            logger=self._log,
            invalid_devices=invalid_device_diagnostics(self),
        ):
            return source
        return None

    def _grant_source(self, runtime=None, *, device_id: str | None = None) -> GrantConsumer:
        """The grants addressed to this device, as service-connect's second source."""

        return GrantConsumer(
            orgfs=(runtime or self._require_orgfs_runtime()).facade,
            home=self.mobe_home,
            state_dir=self.state_dir,
            owner=self.owner,
            device_id=device_id if device_id is not None else device_id_of(self.mobe_home),
            logger=self._log,
            invalid_devices=invalid_device_diagnostics(self),
        )

    def _handle_service_connect(
        self, method: str, params: dict[str, object]
    ) -> dict[str, object]:
        manager = self._service_manager
        if manager is None:
            self._start_service_connect(force=True)
            with self._service_manager_lock:
                manager = self._service_manager
        assert manager is not None
        return manager.handle(method, params)

    def _close_service_connect(self, timeout: float) -> bool:
        with self._service_manager_lock:
            manager = self._service_manager
            if manager is None:
                return True
            # Fence new IPC acquisition before waiting for the manager's accepted
            # persistence/control work and private scheduler to drain. Retain the
            # manager itself until close confirms success: a timeout is
            # observational and must not discard the only retry/custody handle.
            closed = manager.close(timeout)
            if closed and self._service_manager is manager:
                self._service_manager = None
            return closed


__all__ = [
    "GRANT_RECHECK_SECONDS",
    "GRANT_RECHECK_STOP_SECONDS",
    "RECHECK_FAILED_EVENT",
    "_ServiceConnectOpsMixin",
]
