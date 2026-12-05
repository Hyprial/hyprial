# Decision notes (service grant exposing side, 2026-11-26):
# - The service admission cadence is closed right after the forwarding
#   reconcile cadence and before the sidecar: it pushes to that sidecar, so
#   it must be drained while the sidecar is still up, and it must not outlive
#   the scheduler it can be offered ticks from.
"""Daemon shutdown authority: budgeted close steps, signal handling, exit backstop and stall traces."""

from __future__ import annotations

from __future__ import annotations
import os
import signal
from types import SimpleNamespace
import sys
import threading
import time
from collections.abc import Callable
from types import FrameType
from typing import Any, TYPE_CHECKING
from mobe.core.edge.adapters.transport.transport import (
    KeySpace,
)
from mobe.core.app.bootstrap.exit_independence  import (
    do_not_exit,
    exit_guards_wanted,
    finish_shutdown,
    process_exit_owned,
)
from mobe.core.app.processes.shutdown_stall  import (
    dump_live_threads,
    live_thread_summary,
    stall_dump_path,
)
from mobe.kernel import (
    DAEMON_CLOSE_BUDGET_SECONDS,
    DAEMON_CLOSE_STEP_BUDGETS,
    DAEMON_EXIT_BACKSTOP_SECONDS,
    TURN_HOOK_CLOSE_TIMEOUT_SECONDS,
)
from mobe.core.app.configuration.identity import (
    classify_target_identity,
)
from mobe.kernel import (
    TARGET_KIND_HOST,
)
if TYPE_CHECKING:
    pass



_CLOSE_BUDGET_SECONDS = DAEMON_CLOSE_BUDGET_SECONDS

_CLOSE_STEP_BUDGETS = DAEMON_CLOSE_STEP_BUDGETS

_EXIT_BACKSTOP_SECONDS = DAEMON_EXIT_BACKSTOP_SECONDS

_TURN_HOOK_CLOSE_TIMEOUT = TURN_HOOK_CLOSE_TIMEOUT_SECONDS

_CLOSE_UNBUDGETED_STEPS = (
    ("ipc-server", "closes a listening socket"),
    ("reserve-fd", "a single os.close"),
    ("ipc-clients", "closes accepted sockets already marked closing"),
    ("socket-file", "one unlink"),
    ("daemon-json", "one unlink"),
    ("recipient-wake-observer", "clears the committed-presence observer under an in-memory lock; no I/O or worker join"),
    (
        "directory",
        "UNBOUNDED as a whole: rebuild-hook removal and native registration "
        "undeclare have no shared end-to-end deadline; the subsequent presence "
        "authority drain has its own separate 1s budget",
    ),
    ("routine-service", "joins a queue the step before it drained"),
    ("workflow-service", "same shape as routine-service"),
    (
        "pac-held-reminder",
        "cancels one scheduler key and flips a closed flag; no I/O, no thread join",
    ),
    ("conversation-recorder", "close_conversation_recorder marks the app closed and joins the "
     "conversation-recorder thread, which may be inside one OrgFS append; "
     "the join has its own 5s deadline, same shape as cell-runtime"),
    ("cell-runtime", "close_cell_runtime marks the app closed (no late composition) and stops the "
     "cell-runtime thread, which may be inside one OrgFS flush/refresh pass; the close has its "
     "own 5s deadline but is not registered in the kernel aggregate, same shape as conversation-recorder"),
    (
        "degraded-workflow-component",
        "retries close() on workflow/remote/PAC-actor handles that already failed "
        "to drain at a degraded startup; same shapes as the steps above, and the "
        "list is empty unless startup degraded",
    ),
    ("remote-workflow-registrations", "Zenoh subscriber undeclare; no Python worker join, native transport has no deadline"),
    ("route-registrations", "in-memory unregister; observed 16ms"),
    ("adapters", "signals workers; observed 24ms"),
    ("adapter-operations", "at most eight bounded owned effects; receipt/config fsync has no filesystem deadline"),
    (
        "agent-activity",
        "drains an in-memory queue, then at most one conditional UPDATE per actor "
        "seen since the last 1s maintenance tick; each write is bounded only by "
        "the registry's 5s sqlite busy_timeout",
    ),
    ("inbox", "flushes a sqlite handle"),
    ("inbox-store", "closes that handle"),
    ("usage-cache", "stops a daemon thread"),
    (
        "org-casdoor-sync",
        "closes the loopback webhook listener (2s join) and drains the membership "
        "actor (2s); one in-flight Casdoor read is bounded by its 15s request timeout",
    ),
    (
        "org-peer-access",
        "closes its OrgFS watches and drains the peer-access actor (2s default); "
        "an in-flight rebuild is one directory read plus one sidecar allow call",
    ),
    (
        "orgfs-runtime",
        "drains only finite blob recoveries; each network query has a 3s timeout, "
        "but total time scales with finite blob size, so there is no honest fixed budget",
    ),
    (
        "teleport-target",
        "closed FIRST, before any domain it uses: undeclares one query handler, "
        "refuses new work, then waits at most the service's own 5s for a receive "
        "already in flight; not registered in the kernel aggregate",
    ),
    ("actor-runtime", "actor engine stop; its actors are daemon threads"),
    # ⚠️ The one that is not fine. No timeout, and 5.437s in the 2026-08-31
    # shutdown -- the largest unbudgeted contributor, and the reason this file
    # no longer claims a guarantee.
    ("zenoh-transport", "UNBOUNDED, observed 5.437s -- see the note above"),
    (
        "forwarding-sidecar",
        "UNBOUNDED after protocol/terminate deadlines: final killed-process wait has no timeout",
    ),
    ("home-lock", "closes the lock stream"),
    ("onboarding-port", "ServingOnboardingGateway.close joins relogin driver threads (5s each) "
     "and recovery (2s) with no kernel aggregate budget; _relogin_lock may wait on OIDC begin"),
)

_EXIT_CODE_STUCK = 75

_RESTORE_THREAD_JOIN_TIMEOUT = 2.0

class _StopRequestTrace:
    """One diagnostic observation, with no stop policy or application reference."""

    def __init__(self) -> None:
        self.last: tuple[str, int | None] | None = None

    def request(
        self, event: threading.Event, source: str, signal_number: int | None = None
    ) -> None:
        # One immutable assignment keeps source/signal coherent. This is the
        # most recently observed request, not a cross-thread causality claim.
        self.last = (source, signal_number)
        event.set()

    def bind(self, event: threading.Event, source: str) -> Callable[[], None]:
        # Keep the same Event identity the old bound event.set callback held;
        # retaining this recorder must not keep a whole application alive.
        return lambda: self.request(event, source)


class _ShutdownMixin:
    """Application cluster mixin; the state owner is DaemonApplication."""

    @property
    def stop_policy(self) -> Any:
        from mobe.core.app.application.onboarding.lifecycle.stop_reason import StopFlags

        flags = self.__dict__.get("_stop_flags")
        return flags if flags is not None else self.__dict__.setdefault("_stop_flags", StopFlags())

    @property
    def stop_reason(self) -> str:
        """Why ``run`` returned: ``logout`` only if no other stop was requested."""

        return self.stop_policy.reason

    def _finish_shutdown_and_leave(
        self, previous_handlers: Any, *, failed: bool = False
    ) -> tuple[BaseException, ...]:
        """Discharge the last obligations, record who is still here, then go.

        Allen's ruling, 2026-08-30: **mobe's graceful exit must not be built on
        anyone else's.** Once our own teardown is done, end the process rather
        than returning and letting the interpreter join threads belonging to
        dependencies -- `websockets` refuses daemon threads on purpose so that
        open connections are not "terminated brutally", `anyio`'s selector
        joins without a timeout from an atexit hook, and the HTTP client that
        `mcp` pulls in transitively starts two websocket threads that never set
        `daemon` at all. Only the first is a deliberate tradeoff, but the
        remedy does not depend on which: our departure stops being their
        decision.

        (That third library is named indirectly on purpose. It is retired from
        this codebase's own surface, and the retirement gate scans product
        source for its name as a plain substring -- so naming it here, even to
        explain a shutdown hazard it still creates through `mcp`, would read as
        resurrecting it. `tests/test_exit_independence.py` names it.)

        ⚠️ The exit belongs exactly here and nowhere else. Earlier drops work
        we owe. Later is the region those threads live in, and that region is
        not ours to wait in.

        🔑 `live_thread_summary` is taken **before** leaving, and it is not
        decoration. Once this lands, the backstop stops firing, every visible
        symptom of the leak disappears, and the leak itself is untouched -- we
        merely outrun it. Without this record the next reader would have no way
        to tell "fixed" from "no longer observable", and a fix that deletes the
        observation of whether the problem persists cannot report its own
        relapse. The list getting *shorter* is the success metric; the list
        staying the same means only that we are faster than it now.

        Not exiting is the default, and the steps run either way: an embedded
        daemon owes the same teardown, and only the departure is withheld.
        """

        def record_departure() -> None:
            self._log_trace(
                "info",
                "daemon.exiting",
                nodeId=self.node_id,
                owned=process_exit_owned(self),
                threads=list(live_thread_summary()),
            )

        def flush_records() -> None:
            """Last step, and it has to be last -- `os._exit` drops buffers.

            ⚠️ Added because the dependency was invisible. The departure record
            survives today only because `Logger._append` writes with a raw
            `os.write`, so nothing of ours is sitting in a Python buffer when
            the process ends. That is true, and nothing said it: the steps
            tuple read as though flushing had been considered and found
            unnecessary, when in fact it had been considered *in the docstring*
            and then not expressed here. Whoever adds a buffered writer above
            would be relying on a property this code never claimed.

            So the guarantee becomes explicit rather than inherited. The std
            streams are what a future step is most likely to reach for, and
            flushing them costs nothing on a path that is about to end.
            """

            for stream in (sys.stdout, sys.stderr):
                try:
                    stream.flush()
                except BaseException:  # noqa: BLE001 - never block the exit
                    pass

        return finish_shutdown(
            steps=(
                self._close_home_lease,
                lambda: self._restore_signal_handlers(previous_handlers),
                record_departure,
                flush_records,
            ),
            exit_process=(
                self._exit_process if process_exit_owned(self) else do_not_exit
            ),
            failed=failed,
        )

    def _close_home_lease(self) -> None:
        if not self._home_guard.close(dict(_CLOSE_STEP_BUDGETS)["home-lease"]):
            raise RuntimeError("home lease authority did not release before deadline")

    def _arm_exit_backstop(self, seconds: float | None = None) -> None:
        """Bound close hangs as well as the final interpreter shutdown.

        run() first arms the teardown budget before _close(), then replaces
        it with the shorter exit grace before final cleanup. CPython will not exit
        until it has joined every non-daemon thread, and a thread parked in a
        `queue.get()` with no sentinel is never coming back -- so the process
        stays alive holding nothing, and its connector fleet, still attached to
        its open pipes, stays alive with it.

        That is not a tidy leak. Those orphans outlive the daemon that wanted
        them, keep serving actors nobody is coordinating, and stall the *next*
        daemon's start on resources they still hold -- which is how one hung
        exit turned into a bus that could not come back without killing 134
        processes by hand (2026-08-29).

        A daemon that has released its identity has no business voting on
        whether the process continues, so this stops asking. `os._exit` skips
        interpreter shutdown entirely, which is exactly the part that hangs.

        The thread is itself a daemon thread, so arming this can never be what
        keeps the process alive; and if a clean exit happens first, the timer
        dies with the interpreter and nothing is forced.

        ⚠️ This is a backstop, not the fix. Threads that cannot be joined are
        still a defect and are still worth repairing one by one. The value of
        this is that it holds for the thread nobody has written yet.
        """

        if not exit_guards_wanted(self):
            # Embedded in somebody else's interpreter; their exit is theirs.
            return

        budget = _EXIT_BACKSTOP_SECONDS if seconds is None else max(0.0, seconds)
        lock = getattr(self, "_exit_backstop_lock", None)
        if lock is None:
            lock = self._exit_backstop_lock = threading.Lock()
        with lock:
            previous = getattr(self, "_exit_backstop_cancel", None)
            if previous is not None:
                previous.set()
            cancel = self._exit_backstop_cancel = threading.Event()

        def _force_exit() -> None:
            if cancel.wait(budget):
                return
            # Expiry commits only if this is still the active timer. A later
            # arm replaces a pending deadline, not an already committed exit.
            with lock:
                if self._exit_backstop_cancel is not cancel or cancel.is_set():
                    return
            # Reached when close or interpreter shutdown is still parked --
            # the state nobody has managed to observe, because by the time an
            # operator looks the process is gone or the machine was restarted.
            # So the evidence is taken here, on the way out.  Without it every
            # forced exit produces the same line, saying that the process did
            # not leave and never which thread kept it: a year of those logs
            # would not narrow the search by one thread.
            try:
                threads = list(live_thread_summary())
            except BaseException:  # noqa: BLE001 - a diagnostic must not block the exit
                threads = []
            # Named in the record on purpose. A dump nobody can locate is the
            # same as no dump, and this one used to land in the daemon's
            # per-launch stderr capture -- which the restart that follows the
            # stall replaces within seconds.
            #
            # ⚠️ Resolved defensively for the same reason the inventory above
            # is: everything in this function is diagnostics running on the
            # shutdown path, and a diagnostic that raises here would stop the
            # forced exit -- turning the thing that guarantees departure into
            # one more reason to stay. That is not theoretical; an earlier
            # revision resolved this eagerly and a caller without `state_dir`
            # left the backstop silently never firing.
            try:
                dump_path = stall_dump_path(self.state_dir)
            except BaseException:  # noqa: BLE001 - see above
                dump_path = None
            self._log_trace(
                "warn",
                "daemon.exit.forced",
                afterSeconds=budget,
                threads=threads,
                stackDump=str(dump_path) if dump_path is not None else None,
                detail=(
                    "shutdown deadline expired but the process did not exit; forcing "
                    "so the connector fleet is not orphaned"
                ),
            )
            dump_live_threads(path=dump_path)
            sys.stderr.flush()
            os._exit(_EXIT_CODE_STUCK)

        threading.Thread(
            target=_force_exit,
            name="daemon-exit-backstop",
            daemon=True,
        ).start()

    def _close(self) -> None:
        """Shut down, saying which resource is being closed and what failed.

        The previous version collected exceptions into a list and surfaced
        them once as ``ExceptionGroup("daemon shutdown failed", errors)`` --
        so an operator learned that two things failed and never which two.
        Worse, that shape cannot report the failure that actually matters
        here: a close that HANGS never raises, so it contributes nothing to
        the list and leaves no trace at all. The log went quiet and the
        process stayed alive, which reads as "still starting" when it is in
        fact "never finished stopping" -- and those two need opposite
        remedies.

        So each step announces itself before running and confirms after.
        A hang is then visible as a `begin` with no matching `end`, which is
        the only way a blocking close can be seen from outside.
        """

        errors: list[BaseException] = []

        # Armed before the first step, because the backstop covers *this*
        # function hanging, and anything armed later would sit behind the very
        # hang it exists to explain.  It complements the per-resource trace
        # below rather than duplicating it: a `begin` with no `end` names the
        # door that did not open, the dump names who is standing behind it.
        #
        self._arm_shutdown_stall_dump_if_owned()

        def attempt(operation: Callable[[], Any], resource: str) -> None:
            self._log_trace("info", "daemon.close.begin", resource=resource)
            started = time.monotonic()
            try:
                operation()
            except BaseException as error:
                errors.append(error)
                self._log_trace(
                    "warn",
                    "daemon.close.failed",
                    resource=resource,
                    errorType=type(error).__name__,
                    error=str(error)[:500],
                    elapsedMs=int((time.monotonic() - started) * 1000),
                )
            else:
                self._log_trace(
                    "info",
                    "daemon.close.end",
                    resource=resource,
                    elapsedMs=int((time.monotonic() - started) * 1000),
                )

        # From here on a missing user transport is teardown, not configuration:
        # workflow alerts drained during shutdown retry after restart.
        self._user_delivery_settled = False
        if self._teleport_target is not None:
            teleport_target = self._teleport_target
            self._teleport_target = None
            attempt(teleport_target.close, "teleport-target")
        def close_autoupdate() -> None:
            if not self._autoupdate.stop(
                timeout=dict(_CLOSE_STEP_BUDGETS)["autoupdate"]
            ):
                stage = getattr(self._autoupdate, "stop_incomplete_stage", None)
                raise RuntimeError(
                    f"auto-update authority did not drain: {stage or 'unknown'}"
                )

        attempt(close_autoupdate, "autoupdate")
        # Before any collaborator the restore thread might be inside is torn
        # down.  Bounded on purpose -- see the join method's docstring.
        attempt(self._join_restore_thread, "restore-thread")

        # A new epoch may acquire home immediately after lock release. Drain
        # this epoch's metadata writer before any domain or ownership teardown.
        if self._database_health is not None:
            if not self._database_health.close(timeout=5.0):
                raise RuntimeError("database health watchdog still owns metadata writer")

        if self._server is not None:
            server = self._server
            self._server = None
            attempt(server.close, "ipc-server")
        if self._accept_reserve_fd is not None:
            reserve_fd = self._accept_reserve_fd
            self._accept_reserve_fd = None
            attempt(lambda: os.close(reserve_fd), "reserve-fd")
        onboarding_port = getattr(self, "_onboarding_port", None)
        if onboarding_port is not None:
            close_onboarding = getattr(onboarding_port, "close", None)
            if callable(close_onboarding):
                attempt(close_onboarding, "onboarding-port")
        # A socket close cannot interrupt a handler already inside a domain
        # wait. If any worker remains, keep every domain it may still touch
        # alive and let a later close retry after the worker settles.
        try:
            self._close_ipc_clients()
        except BaseException as error:
            self._log_trace(
                "warn", "daemon.close.failed", resource="ipc-clients",
                errorType=type(error).__name__, error=str(error)[:500],
            )
            raise
        if self._ipc_request_owner is not None:
            request_owner = self._ipc_request_owner
            if not request_owner.close(5.0):
                raise RuntimeError(
                    "IPC requests did not settle before domain teardown"
                )
            self._ipc_request_owner = None
        self._stop_grant_recheck()
        if self._service_manager is not None:
            service_timeout = dict(_CLOSE_STEP_BUDGETS)["service-connect"]
            if not self._close_service_connect(service_timeout):
                raise RuntimeError(
                    "service-connect authority did not drain before shared dependencies"
                )
        # GC may be inside route/routine/Agent destruction. Drain it before
        # any of those dependencies, including a collector retained by startup
        # degradation. Other degraded component close semantics are unchanged.
        if self._pac_gc is not None:
            pac_gc = self._pac_gc
            if not pac_gc.close(5.0):
                raise RuntimeError("PAC GC service did not stop before deadline")
            self._pac_gc = None
        from mobe.core.domain.pac.actors.gc  import PacGc
        for collector in tuple(self._degraded_workflow_handles):
            if isinstance(collector, PacGc):
                if not collector.close(5.0):
                    raise RuntimeError("degraded PAC GC service did not stop before deadline")
                self._degraded_workflow_handles.remove(collector)
        if self._dispatch_diagnostics is not None:
            diagnostics = self._dispatch_diagnostics
            if not diagnostics.close(5.0):
                raise RuntimeError("dispatch diagnostics did not drain")
            self._dispatch_diagnostics = None
        attempt(lambda: self.socket_path.unlink(missing_ok=True), "socket-file")
        attempt(lambda: (self.state_dir / "daemon.json").unlink(missing_ok=True), "daemon-json")
        self._maintenance_generation += 1
        if not self._maintenance_scheduler.shutdown(5.0):
            raise RuntimeError(
                "maintenance callback did not stop; refusing unsafe domain teardown"
            )
        if getattr(self, "_stop_recipient_wake_observer", None) is not None:
            stop_recipient_wake_observer = self._stop_recipient_wake_observer
            self._stop_recipient_wake_observer = None
            attempt(stop_recipient_wake_observer, "recipient-wake-observer")
        if self._member_turn_cadence is not None:
            if not self._member_turn_cadence.close(5.0):
                raise RuntimeError("member turn recovery did not drain before inbox teardown")
            self._member_turn_cadence = None
        if self._dispatch_cadence is not None:
            cadence = self._dispatch_cadence
            if not cadence.close(5.0):
                raise RuntimeError(
                    "dispatch runtime did not drain; refusing unsafe domain teardown"
                )
            self._dispatch_cadence = None
        if self._forwarding_cadence is not None:
            cadence = self._forwarding_cadence
            if not cadence.close(5.0):
                raise RuntimeError(
                    "forwarding effects did not drain; refusing unsafe sidecar teardown"
                )
            self._forwarding_cadence = None
        admission_cadence = getattr(self, "_service_admission_cadence", None)
        if admission_cadence is not None:
            if not admission_cadence.close(5.0):
                raise RuntimeError(
                    "admission effects did not drain; refusing unsafe sidecar teardown"
                )
            self._service_admission_cadence = None
        self._service_admission_enforcer = None
        if self._restore_wake_cadence is not None:
            cadence = self._restore_wake_cadence
            if not cadence.close(5.0):
                raise RuntimeError("restore wake effects did not drain")
            self._restore_wake_cadence = None
        if self._session_route_coordinator is not None:
            coordinator = self._session_route_coordinator
            if not coordinator.close(5.0):
                raise RuntimeError(
                    "session route effects did not drain; refusing unsafe route teardown"
                )
            self._session_route_coordinator = None
        if self._runtime is not None:
            runtime = self._runtime
            try:
                if runtime.stop() is False:
                    raise RuntimeError("dispatch runtime did not drain")
            except BaseException as error:
                raise RuntimeError(
                    "dispatch runtime did not drain; refusing unsafe domain teardown"
                ) from error
            self._runtime = None
        for attribute in ("_quota_watchdog", "_inbox_watchdog"):
            watchdog = getattr(self, attribute)
            if watchdog is not None:
                if not watchdog.close(5.0):
                    raise RuntimeError(
                        f"{attribute[1:]} did not drain before delivery teardown"
                    )
                setattr(self, attribute, None)
        if self._operator_alarm_delivery is not None:
            operator_alarms = self._operator_alarm_delivery
            self._operator_alarm_delivery = None

            def close_operator_alarms() -> None:
                if not operator_alarms.close(
                    dict(_CLOSE_STEP_BUDGETS)["operator-alarms"]
                ):
                    raise RuntimeError("operator alarm delivery did not drain")

            attempt(close_operator_alarms, "operator-alarms")
        attempt(self._flush_agent_activity, "agent-activity")
        if self._routine_service is not None:
            if self._routine_coordinator is not None:
                coordinator = self._routine_coordinator
                if not coordinator.close(5.0):
                    raise RuntimeError("routine coordinator did not drain")
                self._routine_coordinator = None
            routine_service = self._routine_service
            self._routine_service = None
            attempt(routine_service.close, "routine-service")
        if self._remote_workflow is not None:
            remote_workflow = self._remote_workflow
            remote_workflow.close_registrations()
            if not remote_workflow.shutdown(5.0):
                raise RuntimeError("remote workflow handlers did not drain before deadline")
            self._remote_workflow = None
        if self._held_reminder is not None:
            held_reminder = self._held_reminder
            self._held_reminder = None
            attempt(held_reminder.close, "pac-held-reminder")
        if self._workflow_service is not None:
            workflow_service = self._workflow_service
            workflow_service.close()
            self._workflow_service = None
        for handle in self._degraded_workflow_handles:
            attempt(handle.close, "degraded-workflow-component")
        self._degraded_workflow_handles.clear()
        if self._pac_actor_service is not None:
            pac_actor_service = self._pac_actor_service
            if not pac_actor_service.close(5.0):
                raise RuntimeError("PAC actor service did not drain before deadline")
            self._pac_actor_service = None
        if self._pac_graph_authority is not None:
            graph_authority = self._pac_graph_authority
            if not graph_authority.close(5.0):
                raise RuntimeError(
                    "PAC graph authority did not drain before sender teardown"
                )
            self._pac_graph_authority = None
        from mobe.core.app.composition.conversations import close_conversation_recorder
        attempt(lambda: close_conversation_recorder(self), "conversation-recorder")
        from mobe.core.app.composition.cells import close_cell_runtime
        attempt(lambda: close_cell_runtime(self), "cell-runtime")
        if self._lifecycle_manager is not None:
            lifecycle_manager = self._lifecycle_manager
            if not lifecycle_manager.drain(5.0):
                raise RuntimeError("lifecycle manager did not drain before deadline")
            self._lifecycle_manager = None
        for lifecycle_port in self._lifecycle_domain_ports:
            if not lifecycle_port.drain(5.0):
                errors.append(
                    RuntimeError(
                        f"{lifecycle_port.domain} lifecycle port did not drain"
                    )
                )
        self._lifecycle_domain_ports = ()
        if self._route_registration is not None:
            route_registration = self._route_registration
            route_registration.close_registrations()
            if not route_registration.drain(5.0):
                raise RuntimeError("route registration did not drain before deadline")
            self._route_registration = None
            self._routes = None
        if self._lifecycle_router is not None:
            lifecycle_router = self._lifecycle_router
            self._lifecycle_router = None
            lifecycle_router.close()
        if not self._restore_policy.close(5.0):
            raise RuntimeError("restore policy authority did not drain")
        self._restore_policy_finalizer.detach()
        if not self._blocking_failures.close(5.0):
            raise RuntimeError("blocking failure authority did not drain")
        self._blocking_failures_finalizer.detach()
        self._close_harnesses_before_agent_domains()
        with self._registry_management_lock:
            management = self._registry_management
            self._registry_management = None
        if management is not None and not management.close(5.0):
            raise RuntimeError("management authority did not drain")
        if self._delivery_hooks is not None:
            delivery_hooks = self._delivery_hooks
            self._delivery_hooks = None

            def close_delivery_hooks() -> None:
                if not delivery_hooks.close(_TURN_HOOK_CLOSE_TIMEOUT):
                    raise RuntimeError("delivery intercept port did not drain")

            attempt(close_delivery_hooks, "delivery-hooks")
        if self._hook_bus is not None:
            hook_bus = self._hook_bus
            self._hook_bus = None
            self._daemon_hooks = None

            def close_hook_bus() -> None:
                timeout = dict(_CLOSE_STEP_BUDGETS)["hook-bus"]
                if not hook_bus.close(timeout):
                    raise RuntimeError("hook bus did not drain")

            attempt(close_hook_bus, "hook-bus")
        if self._hook_consumers is not None:
            hook_consumers = self._hook_consumers
            self._hook_consumers = None

            def close_hook_consumers() -> None:
                for name in sorted(hook_consumers):
                    consumer = hook_consumers[name]
                    close = getattr(consumer, "close", None)
                    if not callable(close):
                        continue
                    if not close(_TURN_HOOK_CLOSE_TIMEOUT):
                        raise RuntimeError(f"hook consumer {name!r} did not drain")

            attempt(close_hook_consumers, "hooks-consumers")
        attempt(self._close_adapter_operations, "adapter-operations")
        if self._adapters is not None:
            adapters = self._adapters
            self._adapters = None
            attempt(adapters.stop, "adapters")
        self._lark_client = None
        if self._lark_events is not None:
            self._lark_events.close()
            self._lark_events = None
        if getattr(self, "_recipient_wakes", None) is not None:
            recipient_wakes = self._recipient_wakes
            if not recipient_wakes.close(5.0):
                raise RuntimeError(
                    "recipient wakes did not settle before inbox teardown"
                )
            self._recipient_wakes = None
        if self._inbox is not None:
            inbox = self._inbox
            self._inbox = None
            shutdown_inbox = getattr(inbox, "shutdown", None)
            if callable(shutdown_inbox):
                attempt(shutdown_inbox, "inbox")
            else:
                # Isolated legacy test fixtures can still inject the old
                # state engine directly. Production composition never does.
                inbox_type = type(inbox)
                if (
                    inbox_type.__module__ == "mobe.core.domain.messaging.inbox.service"
                    and inbox_type.__name__ == "InboxService"
                ):
                    attempt(lambda: inbox_type.close(inbox), "inbox-store")
        self._inbox_coordinator = None
        if self._usage_cache is not None:
            usage_cache = self._usage_cache
            self._usage_cache = None
            if usage_cache.stop(timeout=2.0) is False:
                errors.append(RuntimeError("usage authority did not drain"))
        if getattr(self, "_casdoor_membership_sync", None) is not None:
            from mobe.core.domain.cells.kinds.org.network import stop_casdoor_membership_sync

            attempt(lambda: stop_casdoor_membership_sync(self), "org-casdoor-sync")
        if self._orgfs_runtime is not None:
            orgfs_runtime = self._orgfs_runtime
            self._orgfs_runtime = None
            self._org_context_bridge = None
            attempt(orgfs_runtime.close, "orgfs-runtime")
        for resource_name in (
            "_actor_token",
            "_duplicate_watch",
            "_org_endpoint",
            "_user_endpoint",
            "_status_endpoint",
            "_endpoint",
            "_directory",
        ):
            resource = getattr(self, resource_name)
            if resource is not None:
                if resource_name == "_directory":
                    attempt(resource.close, "directory")
                else:
                    resource.close()
                setattr(self, resource_name, None)
        if not self._route_gateway_cache.close(5.0):
            raise RuntimeError("outbound route gateways did not drain")
        for gateway_owner in tuple(self._outbound_gateway_owners):
            if not gateway_owner.close(5.0):
                raise RuntimeError("outbound Lark gateway did not drain")
        self._outbound_gateway_owners.clear()
        status_refresh = getattr(self, "_status_refresh", None)
        if status_refresh is not None:
            status_refresh.close(timeout=1.0)
        self._presence = None
        self._user_delivery = None
        if self._fetch_receipt_publisher is not None:
            publisher = self._fetch_receipt_publisher
            if not publisher.close(5.0):
                raise RuntimeError(
                    "fetch receipt hints did not drain before transport teardown"
                )
            self._fetch_receipt_publisher = None
        if self._transport is not None:
            transport = self._transport
            transport.close()
            self._transport = None
        if self._forwarding_supervisor is not None:
            supervisor = self._forwarding_supervisor
            supervisor.close()
            self._forwarding_supervisor = None
        if self._forwarding_discovery is not None:
            forwarding_discovery = self._forwarding_discovery
            self._forwarding_discovery = None
            attempt(forwarding_discovery.close, "forwarding-sidecar")
        if self._lock_stream is not None:
            lock_stream = self._lock_stream
            self._lock_stream = None
            attempt(lock_stream.close, "home-lock")
        if not self._state_persistence.close(5.0):
            errors.append(RuntimeError("state persistence authority did not drain"))
        if not self._maintenance_watchdog.close(timeout=5.0):
            raise RuntimeError("maintenance watchdog still owns reporting work")
        if not self._gateway_logger.close(timeout=5.0):
            errors.append(RuntimeError("gateway log writer did not drain"))
        if not self._logger.close(timeout=5.0):
            errors.append(RuntimeError("daemon log writer did not drain"))
        # The lease releases while its actor host is still alive. Releasing it
        # later (the final exit steps) would find the host already stopped and
        # leave the ownership marker behind. The final step stays as an
        # idempotent confirmation.
        attempt(self._close_home_lease, "home-lease")
        # Actor hosts are the last shared resource: every consumer that borrows
        # one (usage, hooks, log writers and the later B4 owners) has closed by
        # now, so stopping the hosts here cannot pull a lane out from under a
        # close that still needs it.  A partial/synthetic application without a
        # registry owns no hosts, so there is nothing to stop.
        actor_hosts = getattr(self, "_actor_hosts", None)
        if actor_hosts is not None:
            try:
                hosts_stopped = actor_hosts.shutdown(5.0)
            except BaseException as error:
                errors.append(error)
            else:
                if not hosts_stopped:
                    errors.append(RuntimeError("actor hosts did not shut down"))
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise BaseExceptionGroup("daemon shutdown failed", errors)

    def _close_harnesses_before_agent_domains(self) -> None:
        """Retire launch users before their Agent settlement dependency."""

        if self._harnesses is not None:
            harnesses = self._harnesses
            stop_harnesses = getattr(harnesses, "stop", None)
            if callable(stop_harnesses):
                stop_harnesses()
            if getattr(harnesses, "drain_complete", True) is False:
                raise RuntimeError("harness domain did not drain before deadline")
            self._harnesses = None
        supervisor = getattr(self, "_member_terminal_supervisor", None)
        if supervisor is not None:
            supervisor.close_for_daemon_shutdown()
        provider_auth = getattr(self, "_provider_auth", None)
        if provider_auth is not None:
            if not provider_auth.close(5.0):
                raise RuntimeError("provider auth authority did not drain")
            self._provider_auth = None
        if self._agent_session_domains is not None:
            agent_session_domains = self._agent_session_domains
            if not agent_session_domains.close(shutdown_hosts=False):
                raise RuntimeError(
                    "session/agent domains did not drain before deadline"
                )
            self._agent_domains_finalizer.detach()

    def _trace_presence_announcement(self) -> None:
        if not getattr(self, "_trace_presence_enabled", False):
            return
        try:
            self._log(
                "info", "zenoh", "zenoh.presence.announced", nodeId=self.node_id,
                key=KeySpace().actor_liveliness(self.node_id),
            )
        except Exception:
            pass

    def _trace_presence_observation(self, event: Any) -> None:
        if (
            event.kind == "actor"
            and event.admission == "accepted"
            and classify_target_identity(event.identity) == TARGET_KIND_HOST
        ):
            self._status_refresh.record_observation(
                f"host-presence:{event.identity}",
                "unknown" if event.change == "delete" else "online",
                observed_at_ms=event.observed_at_ms,
            )
        if not getattr(self, "_trace_presence_enabled", False):
            return
        # The existing logger admits bytes without waiting for file I/O.
        self._log(
            "info", "zenoh", "zenoh.presence.observed",
            nodeId=self.node_id, key=event.key, kind=event.kind,
            change=event.change, observedAtMs=event.observed_at_ms,
            sampleGeneration=event.sample_generation,
            presenceGeneration=event.presence_generation,
            transportGeneration=event.transport_generation,
            callbackHistoryComplete=event.history_complete,
            admission=event.admission,
        )

    def _trace_presence_snapshot(self, hosts: list[str] | None) -> None:
        if not getattr(self, "_trace_presence_enabled", False):
            return
        try:
            transport = self._transport.projection()
            presence = self._presence.inner.presence_projection()
            presence_hosts = sorted(
                actor for actor in presence.actors
                if classify_target_identity(actor) == TARGET_KIND_HOST
            )
            self._log(
                "info", "zenoh", "zenoh.presence.snapshot", nodeId=self.node_id,
                hosts=[host[:512] for host in hosts[:32]] if hosts is not None else None,
                hostsTruncated=len(hosts) > 32 if hosts is not None else False,
                transportGeneration=transport.generation,
                callbackHistoryComplete=transport.callbacks_complete,
                pending=transport.pending, registrations=transport.registrations,
                rejected=transport.rejected, staleCallbacks=transport.stale_callbacks,
                presenceGeneration=presence.generation,
                presenceComplete=presence.complete,
                presenceRejected=presence.rejected,
                presenceActors=[actor[:512] for actor in sorted(presence.actors)[:32]],
                presenceActorsTruncated=len(presence.actors) > 32,
                presenceHosts=[host[:512] for host in presence_hosts[:32]],
                presenceHostsTruncated=len(presence_hosts) > 32,
            )
        except Exception:
            # Diagnostics are best effort; they must not change hosts output.
            pass

    def _request_stop(self, source: str, signal_number: int | None = None) -> None:
        self.stop_policy.note(source)
        trace = getattr(self, "_stop_request_trace", None)
        if trace is None:
            self.stop_event.set()
        else:
            trace.request(self.stop_event, source, signal_number)

    def _install_signal_handlers(self) -> dict[int, Any]:
        previous: dict[int, Any] = {}

        def stop(_signum: int, _frame: FrameType | None) -> None:
            self._request_stop("signal", _signum)

        if threading.current_thread() is threading.main_thread():
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous[signum] = signal.getsignal(signum)
                signal.signal(signum, stop)
        return previous

    @staticmethod
    def _restore_signal_handlers(previous: dict[int, Any]) -> None:
        for signum, handler in previous.items():
            signal.signal(signum, handler)

    def _agent_blocked_notifier(self, text: str, *, idempotency_key: str) -> Any:
        self._log("warn", "daemon", "agent.blocked.notice", idempotencyKey=idempotency_key, text=text)
        return SimpleNamespace(delivered=True)

    def _provider_auth_notifier(self, text: str, *, idempotency_key: str) -> Any:
        self._log("warn", "daemon", "provider_auth.notice", idempotencyKey=idempotency_key, text=text)
        return SimpleNamespace(delivered=True)

    def _report_legacy_agent_home(self, actor: str, reason: str) -> None:
        """Emit the legacy fallback once for each actor in this daemon epoch."""

        with self._legacy_agent_home_log_lock:
            if actor in self._legacy_agent_home_logged:
                return
            self._legacy_agent_home_logged.add(actor)
        self._log(
            "warn",
            "daemon",
            "agent.home.legacy_path",
            actor=actor,
            reason=reason,
        )

    def _report_agent_runtime_notices(self, context: Any) -> None:
        """Emit each P2 runtime-context notice once per actor/code/path.

        Headless launch, transfer, and admin-create paths otherwise surface
        runtime notices only through the returned context JSON; the daemon
        log line is the durable operator surface (agent-git-identity review,
        2026-11-03).  The migration notice itself is one-shot by
        construction (the legacy directory is renamed aside), so the dedup
        key only guards repeated logging of the same context object.
        """

        for notice in tuple(getattr(context, "notices", ()) or ()):
            key = (notice.actor, notice.code, notice.path)
            lock, logged = self._agent_runtime_notice_log
            with lock:
                if key in logged:
                    continue
                logged.add(key)
            self._log(
                "warn",
                "daemon",
                notice.code,
                actor=notice.actor,
                path=notice.path,
                message=notice.message,
            )
