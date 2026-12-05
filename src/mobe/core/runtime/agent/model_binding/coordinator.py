"""Persist preparation and cancellation before Cell effects, then prove the result.

Per-Cell serialization covers only this daemon's coordinators. All other writers
are checked by Cell CAS; the global persistence fence never spans Cell I/O.
Accepted binding mutations use the existing StatePersistenceAuthority port.
"""

from contextlib import contextmanager
from dataclasses import replace
from threading import Lock, RLock
from weakref import WeakValueDictionary
from typing import Protocol

from mobe.error import codes
from mobe.core.runtime.agent.desired_state.bindings.models import (
    Configuration,
    Coordination,
    LogicalConfiguration,
    ModelBindingError,
    MODEL_BINDING_OPERATION_LIMIT,
    request_digest,
)
from mobe.kernel import DaemonRequestError


class CellSnapshot(Protocol):
    @property
    def cell_id(self) -> str: ...

    @property
    def revision(self) -> int: ...


class CellIntentPort(Protocol):
    cell_id: str

    def read(self) -> tuple[CellSnapshot, dict]: ...

    def write(self, current: CellSnapshot, intent: dict) -> None: ...


def refuse(code, reason, phase="bind"):
    raise DaemonRequestError(
        code, f"{code}: {phase}/{reason}", data={"phase": phase, "reason": reason}
    )


_LOCKS = WeakValueDictionary()
_LOCKS_GUARD = Lock()


@contextmanager
def cell_fence(scope, cell_id):
    with _LOCKS_GUARD:
        key = (id(scope), cell_id)
        lock = _LOCKS.setdefault(key, RLock())
    with lock:
        yield


class Coordinator:
    def __init__(
        self,
        scope,
        agent_id,
        member,
        *,
        store,
        cell: CellIntentPort,
        authorize,
        configuration_type=Configuration,
    ):
        self.scope, self.agent_id, self.member = scope, agent_id, member
        self.store, self.cell = store, cell
        self.authorize = authorize
        self.configuration_type = configuration_type

    def _call(self, method, *args, **kwargs):
        try:
            return getattr(self.store, method)(*args, **kwargs)
        except ModelBindingError as error:
            refuse(error.code, error.reason, error.phase)
        except Exception:
            refuse(codes.MODEL_CONFIGURATION_INCOMPLETE, "state-unreadable")

    def status(self):
        result = self._call("status", self.agent_id, self.member)
        if (
            result.binding is not None
            and not isinstance(result.binding.configuration, self.configuration_type)
            or any(
                not isinstance(op.candidate, self.configuration_type)
                for op in result.operations
            )
        ):
            refuse(codes.MODEL_CONFIGURATION_INVALID, "binding-format")
        return result

    def active_status(self):
        state = self.status()
        if state.cleanup is not None:
            refuse(codes.MODEL_CONFIGURATION_INCOMPLETE, "destroy-cleanup-pending")
        return state

    def _checkpoint(self, operation, **changes):
        self.active_status()
        return self._call(
            "checkpoint",
            *self._args(operation),
            operation.coordination.to_json(),
            replace(operation.coordination, **changes).to_json(),
        )

    def _args(self, operation):
        return (
            self.agent_id,
            self.member,
            operation.operation_id,
            operation.request_digest,
            operation.expected_revision,
        )

    def configure_selection(
        self,
        operation_id,
        expected_binding,
        expected_cell,
        selection,
        *,
        operation_limit=MODEL_BINDING_OPERATION_LIMIT,
    ):
        from .logical import logical_configuration

        if self.configuration_type is not LogicalConfiguration:
            refuse(codes.MODEL_CONFIGURATION_INVALID, "binding-format")
        try:
            config = logical_configuration(self.member, selection)
        except ModelBindingError:
            refuse(codes.MODEL_CONFIGURATION_INVALID, "invalid-selection", "validate")
        return self.configure(
            operation_id,
            expected_binding,
            expected_cell,
            config,
            operation_limit=operation_limit,
        )

    def configure(
        self,
        operation_id,
        expected_binding,
        expected_cell,
        config,
        *,
        operation_limit=MODEL_BINDING_OPERATION_LIMIT,
    ):
        with cell_fence(self.scope, self.cell.cell_id):
            state = self.active_status()
            if not isinstance(config, self.configuration_type):
                refuse(codes.MODEL_CONFIGURATION_INVALID, "binding-format")
            old = next(
                (
                    item
                    for item in state.operations
                    if item.operation_id == operation_id
                ),
                None,
            )
            if old is not None:
                if (
                    old.coordination is None
                    or old.coordination.expected_revision != expected_cell
                    or old.request_digest
                    != request_digest(
                        self.agent_id,
                        self.member,
                        expected_binding,
                        config,
                        old.coordination,
                    )
                ):
                    refuse(
                        codes.MODEL_CONFIGURATION_CONFLICT, "operation-digest-mismatch"
                    )
                if old.phase != "prepared":
                    return old
                if old.coordination.phase in {"cancelling", "compensated"}:
                    refuse(
                        codes.MODEL_CONFIGURATION_INCOMPLETE, "operation-in-progress"
                    )
            else:
                if state.pending is not None:
                    refuse(
                        codes.MODEL_CONFIGURATION_INCOMPLETE, "operation-in-progress"
                    )
                if (
                    state.binding.binding_revision if state.binding else 0
                ) != expected_binding:
                    refuse(codes.MODEL_CONFIGURATION_CONFLICT, "revision-mismatch")
                cell, previous = self.cell.read()
                if cell.revision != expected_cell:
                    refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-revision-mismatch")
                plan = Coordination(
                    cell.cell_id, expected_cell, tuple(sorted(previous.items()))
                )
                self.authorize(config)
                old = self._call(
                    "prepare",
                    self.agent_id,
                    self.member,
                    operation_id,
                    expected_binding,
                    config.to_json(),
                    operation_limit=operation_limit,
                    coordination=plan.to_json(),
                )
            if state.pending is not None:
                self.authorize(config)
            return self._apply(old)

    def _apply(self, operation):
        plan = operation.coordination
        expected = {
            "kind": operation.candidate.harness,
            "model": operation.candidate.model,
        }
        self.active_status()
        cell, observed = self.cell.read()
        if cell.cell_id != plan.cell_id or cell.revision < plan.expected_revision:
            refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-revision-mismatch")
        if observed != expected:
            if (
                plan.phase != "planned"
                or observed != dict(plan.previous_intent)
                or cell.revision != plan.expected_revision
            ):
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-intent-mismatch")
            self.cell.write(cell, expected)
            cell, observed = self.cell.read()
        if observed != expected:
            refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-intent-mismatch")
        if plan.phase == "planned":
            operation = self._checkpoint(
                operation, phase="applied", observed_revision=cell.revision
            )
        return self._call("finalize", *self._args(operation))

    def cancel(self, operation_id, expected_binding):
        with cell_fence(self.scope, self.cell.cell_id):
            state = self.active_status()
            operation = next(
                (
                    item
                    for item in state.operations
                    if item.operation_id == operation_id
                ),
                None,
            )
            if operation is None or operation.expected_revision != expected_binding:
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "revision-mismatch")
            if operation.phase == "cancelled":
                return operation
            if operation.phase == "finalized":
                refuse(
                    codes.MODEL_CONFIGURATION_CONFLICT, "operation-already-completed"
                )
            if operation.coordination is None:
                refuse(codes.MODEL_CONFIGURATION_INCOMPLETE, "coordination-unavailable")
            if operation.coordination.phase in {"planned", "applied"}:
                operation = self._checkpoint(operation, phase="cancelling")
            plan = operation.coordination
            cell, observed = self.cell.read()
            if cell.cell_id != plan.cell_id or cell.revision < plan.expected_revision:
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-revision-mismatch")
            previous = dict(plan.previous_intent)
            candidate = {
                "kind": operation.candidate.harness,
                "model": operation.candidate.model,
            }
            if observed != previous:
                if observed != candidate or plan.phase == "compensated":
                    refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-intent-mismatch")
                self.active_status()
                self.cell.write(cell, previous)
                cell, observed = self.cell.read()
            if observed != previous:
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-intent-mismatch")
            if plan.phase != "compensated":
                operation = self._checkpoint(
                    operation, phase="compensated", observed_revision=cell.revision
                )
            return self._call("cancel", *self._args(operation))
