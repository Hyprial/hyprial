# Decision record (UUID addressing, integrator ruling D5 and review finding E2,
# docs/design/uuid-addressing-implementation-2026-11-03.md section 4):
# - A routine binding (actor / produces) is compared with another binding
#   through the daemon-injected binding_key, never by string: the name URI
#   minted at routine.add and the agent's a.<id> URI written by the storage
#   migration name the same agent.  Without an injected key (tests, tools)
#   the comparison stays verbatim, exactly as before.  A key that raises
#   compares unequal, so the immutability gate fails closed.
# - routine.set keeps the requested YAML as given; only the gate changes.
# - The last-binding count on remove and reserve-removal compares through
#   the same key, so a routine bound to the other spelling of the same agent
#   counts as its alternative.
"""RoutineRegistry command, timer and recovery handling (mixin).

in_flight 结算的决策与根因见 docs/notes/routine-inflight-settle-2026-11-04.md。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Hashable
from dataclasses import replace
from uuid import uuid4

from mobe.kernel import ipc_errors
from mobe.kernel import Logger

from mobe.core.domain.pac.routine.contracts.ports import (
    AddRoutineCommand,
    CancelRoutineRemovalCommand,
    PauseRoutineCommand,
    RecoverRoutinesCommand,
    RemoveRoutineCommand,
    ReserveRoutineRemovalCommand,
    ResumeRoutineCommand,
    RoutineAddedProjection,
    RoutineMutationCompleted,
    RoutineMutationProjection,
    RoutinePacIoCompleted,
    RoutineSourceQueryCompleted,
    RoutineTimerCompleted,
    RoutineTimerElapsedCommand,
    RoutinesRecovered,
    SetRoutineCommand,
)
from mobe.core.domain.pac.routine.contracts.schema import RoutineSchemaError, RoutineSpec, load_routine_text
from mobe.core.domain.pac.routine.storage.store import RoutineCycleRow, RoutineRow, RoutineStore
from mobe.core.domain.pac.routine.execution.registry.effects import (
    ClaimRoutineStart,
    RegistryOutput,
    RoutinePacEffect,
    RoutineSourceQueryEffect,
    RoutineStartAdmission,
    _ActiveRoutine,
)

_SETTLED_GRAPH_STATES = frozenset({"done", "escalated"})


def same_binding(
    key: Callable[[str], Hashable] | None, left: str | None, right: str | None,
) -> bool:
    """Whether two routine binding values name the same actor."""

    if left == right:
        return True
    if left is None or right is None or key is None:
        return False
    try:
        return key(left) == key(right)
    except Exception:  # noqa: BLE001 - an unresolvable binding compares unequal
        return False


class _RegistryCore:
    """Serial handler for schedule, breaker, in-flight and Store mutation."""

    def __init__(
        self,
        *,
        store: RoutineStore,
        generation: int,
        publish: Callable[[RegistryOutput], None],
        clock_ms: Callable[[], int],
        migrate_address: Callable[[str], str | None] | None = None,
        graph_state: Callable[[str], str] | None = None,
        graph_absent: Callable[[str], bool] | None = None,
        logger: Logger | None = None,
        binding_key: Callable[[str], Hashable] | None = None,
    ) -> None:
        self._store = store
        self._binding_key = binding_key
        self._generation = generation
        self._publish = publish
        self._clock_ms = clock_ms
        self._graph_state = graph_state
        # Optional, and only ever consulted for the *current* persistent run: a
        # port without this capability keeps the durable row, exactly as before.
        self._graph_absent = graph_absent
        # Resolve one bare agent name to its canonical local URI, or None
        # when the name is not uniquely known on this node.  Used ONLY for
        # stored-spec migration; new submissions are rejected at schema load.
        self._migrate_address = migrate_address
        self._logger = logger
        self._epoch = store.max_version()
        self._last_timer_sequence = 0
        self._active: dict[str, _ActiveRoutine] = {}
        for row in store.list_routines():
            spec: RoutineSpec | None = None
            error: RoutineSchemaError | None = None
            try:
                spec = load_routine_text(row.yaml_text, label=f"stored routine {row.name}")
            except RoutineSchemaError as first_error:
                migrated = self._migrate_stored_addresses(row)
                if migrated is not None:
                    try:
                        spec = load_routine_text(migrated, label=f"stored routine {row.name}")
                        row = replace(row, yaml_text=migrated)
                    except RoutineSchemaError as second_error:
                        error = second_error
                else:
                    error = first_error
            if spec is None:
                assert error is not None
                self._quarantine(row, str(error))
                continue
            if row.quarantine_reason is not None:
                # A spec that validates again (post-migration rewrite) leaves
                # quarantine loudly -- never silently.
                self._store.set_quarantine(row.name, None)
                self._log("info", "routine.unquarantined", routine=row.name)
            self._active[row.name] = _ActiveRoutine(spec, row.yaml_text, row.owner)
            if row.enabled and spec.mode == "scheduled" and row.next_due_ms <= self._clock_ms():
                at = self._clock_ms()
                interval_ms = int(spec.interval_seconds * 1000)
                missed = (at - row.next_due_ms) // interval_ms + 1
                self._store.apply(
                    routine=replace(row, next_due_ms=row.next_due_ms + missed * interval_ms),
                    schedule_events=((row.name, row.next_due_ms, "skipped", missed, "daemon-downtime", at),),
                )
        store.rebase_pending_generation(generation)
        for row in store.pending_effects(limit=10_000, now_ms=self._clock_ms()):
            self._publish(self.decode_effect(row.payload))

    def __call__(self, command: object) -> None:
        if isinstance(command, AddRoutineCommand):
            self._add(command)
        elif isinstance(command, SetRoutineCommand):
            self._set(command)
        elif isinstance(command, RemoveRoutineCommand):
            self._remove(command)
        elif isinstance(command, ReserveRoutineRemovalCommand):
            self._reserve_remove(command)
        elif isinstance(command, CancelRoutineRemovalCommand):
            self._cancel_remove(command)
        elif isinstance(command, PauseRoutineCommand):
            self._pause(command)
        elif isinstance(command, ClaimRoutineStart):
            self._claim_start(command)
        elif isinstance(command, ResumeRoutineCommand):
            self._resume(command)
        elif isinstance(command, RecoverRoutinesCommand):
            self._recover(command)
        elif isinstance(command, RoutineTimerElapsedCommand):
            self._timer(command)
        elif isinstance(command, RoutineSourceQueryCompleted):
            self._source_completed(command)
        elif isinstance(command, RoutinePacIoCompleted):
            self._pac_completed(command)
        else:
            raise TypeError(f"unsupported routine command: {type(command).__name__}")

    def _add(self, command: AddRoutineCommand) -> None:
        if command.registration_id is not None and not command.registration_id.strip():
            self._reject(command.correlation_id, "ROUTINE_REGISTRATION_INVALID", "registration ID is blank")
            return
        try:
            spec = load_routine_text(command.yaml_text)
        except RoutineSchemaError as error:
            self._reject(command.correlation_id, ipc_errors.ROUTINE_SCHEMA_ERROR, str(error))
            return
        # Admission is serialized by this actor; never turn add into an upsert.
        if self._store.snapshot(spec.name) is not None:
            self._reject(command.correlation_id, "ROUTINE_EXISTS", f"routine already exists: {spec.name}")
            return
        now = self._clock_ms()
        row = RoutineRow(
            name=spec.name,
            yaml_text=command.yaml_text,
            owner=command.owner,
            enabled=command.enabled,
            next_due_ms=now + int(spec.interval_seconds * 1000),
            source_error_streak=0,
            outcomes="[]",
            created_at_ms=now,
            version=self._next_version(),
            registration_id=command.registration_id or uuid4().hex,
        )
        self._store.apply(routine=row, clear_work_for=spec.name)
        self._active[spec.name] = _ActiveRoutine(spec, command.yaml_text, command.owner)
        self._publish(
            RoutineMutationCompleted(
                command.correlation_id,
                self._generation,
                row.version,
                RoutineAddedProjection(
                    spec.name, command.enabled, spec.interval_seconds, row.next_due_ms
                ),
            )
        )

    def _remove(self, command: RemoveRoutineCommand) -> None:
        row = self._store.get_routine(command.name)
        if row is None:
            self._reject(
                command.correlation_id,
                "ROUTINE_NOT_FOUND",
                f"no such routine: {command.name}",
            )
            return
        current = self._active.get(command.name)
        binding = (
            None if current is None else current.spec.actor or current.spec.produces
        )
        reservation = self._store.removal_reservation(command.name)
        if command.reservation_id is not None:
            if (
                reservation is None
                or reservation.reservation_id != command.reservation_id
                or reservation.registration_id != row.registration_id
            ):
                self._reject(
                    command.correlation_id,
                    "ROUTINE_COORDINATOR_CONFLICT",
                    f"routine {command.name!r} removal reservation changed",
                )
                return
        elif reservation is not None:
            self._reject(
                command.correlation_id,
                "ROUTINE_BUSY",
                f"routine {command.name!r} has a reserved removal",
            )
            return
        if command.enforce_last and binding is not None and reservation is None:
            reserved = self._store.reserved_removals()
            bound = sum(
                1
                for name, item in self._active.items()
                if same_binding(
                    self._binding_key, item.spec.actor or item.spec.produces, binding
                )
                and name not in reserved
            )
            if bound <= 1:
                self._reject(
                    command.correlation_id,
                    ipc_errors.ROUTINE_LAST_BINDING,
                    f"routine {command.name!r} is the last routine bound to "
                    f"{binding}; bind a new one first with `mobe routine add`, "
                    "or modify this one with `mobe routine set`. If `routine "
                    "set` answers ROUTINE_BUSY, add a short-lived placeholder "
                    "routine first: that unbinds \"last\", so this `routine "
                    "remove` goes through (M-hq-adjutant-0012)",
                    data=(("routine", command.name), ("actor", binding)),
                )
                return
        version = self._next_version()
        self._store.apply(remove_routine=command.name)
        self._active.pop(command.name, None)
        self._publish(
            RoutineMutationCompleted(
                command.correlation_id,
                self._generation,
                version,
                RoutineMutationProjection(command.name, removed=True),
            )
        )

    def _reserve_remove(self, command: ReserveRoutineRemovalCommand) -> None:
        row = self._store.get_routine(command.name)
        if row is None:
            self._reject(
                command.correlation_id,
                "ROUTINE_NOT_FOUND",
                f"no such routine: {command.name}",
            )
            return
        existing = self._store.removal_reservation(command.name)
        if (
            existing is not None
            and existing.reservation_id == command.reservation_id
            and existing.registration_id == row.registration_id
        ):
            self._publish_mutation(command.correlation_id, row, enabled=row.enabled)
            return
        if existing is not None:
            self._reject(
                command.correlation_id,
                "ROUTINE_BUSY",
                f"routine {command.name!r} has a reserved removal",
            )
            return
        current = self._active.get(command.name)
        binding = None if current is None else current.spec.actor or current.spec.produces
        if command.enforce_last and binding is not None:
            reserved = self._store.reserved_removals()
            alternatives = sum(
                1
                for name, item in self._active.items()
                if name != command.name
                and name not in reserved
                and same_binding(
                    self._binding_key, item.spec.actor or item.spec.produces, binding
                )
            )
            if alternatives == 0:
                self._reject(
                    command.correlation_id,
                    ipc_errors.ROUTINE_LAST_BINDING,
                    f"routine {command.name!r} is the last unreserved routine "
                    f"bound to {binding}; bind a new one first with "
                    "`mobe routine add`, or modify this one with "
                    "`mobe routine set`. If `routine set` answers "
                    "ROUTINE_BUSY, add a short-lived placeholder routine "
                    "first: that unbinds \"last\", so this `routine remove` "
                    "goes through (M-hq-adjutant-0012)",
                    data=(("routine", command.name), ("actor", binding)),
                )
                return
        self._store.reserve_removal(
            command.name, command.reservation_id, row.registration_id
        )
        self._publish_mutation(command.correlation_id, row, enabled=row.enabled)

    def _cancel_remove(self, command: CancelRoutineRemovalCommand) -> None:
        self._store.cancel_removal_reservation(
            command.name, command.reservation_id
        )
        row = self._store.get_routine(command.name)
        self._publish(
            RoutineMutationCompleted(
                command.correlation_id,
                self._generation,
                self._next_version(),
                RoutineMutationProjection(
                    command.name,
                    enabled=None if row is None else row.enabled,
                ),
            )
        )

    def _set(self, command: SetRoutineCommand) -> None:
        row = self._require(command.correlation_id, command.name)
        if row is None:
            return
        if self._store.removal_reservation(command.name) is not None:
            self._reject(
                command.correlation_id,
                "ROUTINE_BUSY",
                f"routine {command.name!r} has a reserved removal",
            )
            return
        if self._store.cycle_for_routine(command.name) is not None:
            self._reject(
                command.correlation_id,
                "ROUTINE_BUSY",
                f"routine {command.name!r} has an active cycle; replace it after the cycle settles",
            )
            return
        self._record_finished_runs(command.name)
        snapshot = self._store.snapshot(command.name)
        if snapshot is not None and bool(snapshot.in_flight):
            self._reject(
                command.correlation_id,
                "ROUTINE_BUSY",
                f"routine {command.name!r} has an active cycle; replace it after the cycle settles",
            )
            return
        refreshed = self._store.get_routine(command.name)
        row = row if refreshed is None else refreshed
        try:
            spec = load_routine_text(command.yaml_text)
        except RoutineSchemaError as error:
            self._reject(command.correlation_id, ipc_errors.ROUTINE_SCHEMA_ERROR, str(error))
            return
        if spec.name != command.name:
            self._reject(
                command.correlation_id,
                ipc_errors.ROUTINE_NAME_IMMUTABLE,
                f"replacement name must remain {command.name!r}",
            )
            return
        current = self._active[command.name].spec
        if not (
            same_binding(self._binding_key, spec.actor, current.actor)
            and same_binding(self._binding_key, spec.produces, current.produces)
        ):
            self._reject(
                command.correlation_id,
                ipc_errors.ROUTINE_BINDING_IMMUTABLE,
                "routine set keeps the existing actor/produces binding",
            )
            return
        updated = replace(
            row,
            yaml_text=command.yaml_text,
            next_due_ms=self._clock_ms() + int(spec.interval_seconds * 1000),
            version=self._next_version(),
        )
        self._store.apply(routine=updated)
        self._active[command.name] = _ActiveRoutine(
            spec, command.yaml_text, row.owner
        )
        self._publish_mutation(
            command.correlation_id, updated, enabled=updated.enabled
        )

    def _record_finished_runs(self, routine: str) -> None:
        rows = self._store.in_flight(routine=routine)
        row = self._store.get_routine(routine)
        active = self._active.get(routine)
        if not rows or row is None or active is None or self._graph_state is None:
            return
        # Terminal proof and "the graph is provably gone" are different facts and
        # only the first one is a routine outcome.  Both reclaim the durable row,
        # so they share one ``apply``; the outcome list is widened by terminal
        # results alone.
        settled: dict[str, str] = {}
        absent: list[str] = []
        for item in rows:
            state = self._probe_settled(item.run_id)
            if state is not None:
                settled[item.task_uuid] = state
            elif self._probe_absent(item.run_id):
                absent.append(item.task_uuid)
        if not settled and not absent:
            return
        removed = (*settled.keys(), *absent)
        if settled:
            outcomes = list(json.loads(row.outcomes))
            outcomes.extend(settled.values())
            window = active.spec.limits.circuit_breaker.window_runs
            updated = replace(
                row,
                outcomes=json.dumps(outcomes[-window:]),
                version=self._next_version(),
            )
            self._store.apply(
                routine=updated,
                remove_in_flight=tuple((routine, task_uuid) for task_uuid in removed),
            )
            self._log(
                "info",
                "routine.in_flight_settled",
                routine=routine,
                outcomes=tuple(settled.values()),
            )
        else:
            # No outcome is invented here: the run's settlement is unknown, and
            # the durable row is the only thing that was proven obsolete.
            self._store.apply(
                remove_in_flight=tuple((routine, task_uuid) for task_uuid in removed)
            )
        for task_uuid in absent:
            self._log(
                "warn",
                "routine.in_flight_reclaimed",
                routine=routine,
                task_uuid=task_uuid,
                reason="graph-absent",
            )

    def _probe_absent(self, run_id: str) -> bool:
        probe = self._graph_absent
        if probe is None:
            return False
        try:
            return bool(probe(run_id))
        except Exception:  # noqa: BLE001 - a read failure is never "absent"
            return False

    def _probe_settled(self, run_id: str) -> str | None:
        if self._graph_state is None:
            return None
        try:
            state = self._graph_state(run_id)
        except Exception:  # noqa: BLE001
            return None
        return state if state in _SETTLED_GRAPH_STATES else None

    def _claim_start(self, command: ClaimRoutineStart) -> None:
        """Serialize the decision to call PAC with schedule mutations."""
        stored = self._store.effect(command.effect_id)
        admitted = False
        if stored is not None and stored.generation == command.generation == self._generation:
            effect = self.decode_effect(stored.payload)
            if isinstance(effect, RoutinePacEffect) and effect.operation == "pac.start":
                row, _, _ = self._valid_completion(effect, admitted_start=stored.attempts > 0)
                if row is not None:
                    self._store.retry_effect(effect.effect_id, attempts=stored.attempts + 1, available_at_ms=0)
                    admitted = True
        self._publish(RoutineStartAdmission(command.correlation_id, admitted))

    def _update_schedule(self, row: RoutineRow, *, reset_outcomes: bool = False) -> RoutineRow:
        """Discard undispatched work while keeping the original accepted effect and cycle fences."""
        cycle = self._store.cycle_for_routine(row.name)
        if cycle is None:
            self._store.apply(routine=row)
            return row
        pending_start = pending_status = 0
        discard = []
        for stored in self._store.effects_for_cycle(cycle.correlation_id):
            operation = stored.payload["operation"]
            if operation == "pac.status":
                pending_status += 1
            elif operation == "pac.start" and stored.attempts:
                pending_start += 1
            elif operation in {"source.query", "pac.start"}:
                discard.append(stored.effect_id)
        outcomes = "[]" if reset_outcomes else cycle.outcomes_json
        if pending_start or pending_status:
            row = replace(row, version=cycle.version)
            self._store.apply(
                routine=row,
                cycle=replace(cycle, tasks_json="[]", outcomes_json=outcomes,
                              pending_start=pending_start, pending_status=pending_status),
                delete_effects=tuple(discard),
            )
        else:
            active = self._active.get(row.name)
            if active is not None:
                window = active.spec.limits.circuit_breaker.window_runs
                row = replace(row, outcomes=json.dumps(json.loads(outcomes)[-window:]))
            self._store.apply(routine=row, remove_cycle=cycle.correlation_id, delete_effects=tuple(discard))
        return row

    def _pause(self, command: PauseRoutineCommand) -> None:
        row = self._require(command.correlation_id, command.name)
        if row is None:
            return
        updated = self._update_schedule(replace(row, enabled=False, version=self._next_version()))
        self._publish_mutation(command.correlation_id, updated, enabled=False)

    def _resume(self, command: ResumeRoutineCommand) -> None:
        row = self._require(command.correlation_id, command.name)
        if row is None:
            return
        if row.quarantine_reason is not None:
            # Quarantine is not pause: enabling a quarantined routine must
            # fail loud with the schema fault, not return it to scheduling.
            self._reject(
                command.correlation_id,
                "ROUTINE_QUARANTINED",
                f"routine {command.name} is quarantined: {row.quarantine_reason}; "
                "fix the spec and re-add the routine",
            )
            return
        active = self._active[row.name]
        next_due = self._clock_ms() + 1000
        if active.spec.mode == "scheduled" or command.align_schedule:
            interval = int(active.spec.interval_seconds * 1000)
            next_due = row.created_at_ms + ((self._clock_ms() - row.created_at_ms) // interval + 1) * interval
        updated = replace(
            row,
            enabled=True,
            next_due_ms=next_due,
            source_error_streak=0,
            outcomes="[]",
            version=self._next_version(),
            rearm_after_created_at_ms=command.rearm_after_created_at_ms,
            next_status_check_ms=0,
        )
        updated = self._update_schedule(updated, reset_outcomes=True)
        self._log("info", "routine.resumed", routine=row.name)
        self._publish_mutation(command.correlation_id, updated, enabled=True)

    def _recover(self, command: RecoverRoutinesCommand) -> None:
        self._publish(
            RoutinesRecovered(
                command.correlation_id,
                self._generation,
                self._epoch,
                len(self._active),
            )
        )

    def _timer(self, command: RoutineTimerElapsedCommand) -> None:
        # command.version is a timer sequence, not a Store version.
        if (
            command.generation != self._generation
            or command.version <= self._last_timer_sequence
        ):
            self._reject(
                command.correlation_id,
                "ROUTINE_STALE_TIMER",
                f"timer {command.generation}/{command.version} is stale for "
                f"{self._generation}/{self._last_timer_sequence}",
            )
            return
        self._last_timer_sequence = command.version
        checked = 0
        reserved = self._store.reserved_removals()
        for row in self._store.list_routines():
            if (
                row.name in reserved
                or row.quarantine_reason is not None
            ):
                continue
            active = self._active.get(row.name)
            if active is None:
                continue
            if not row.enabled or command.observed_at_ms < row.next_due_ms:
                if row.enabled or command.observed_at_ms >= row.next_status_check_ms:
                    self._poll_in_flight(row, active, command.observed_at_ms)
                continue
            interval_ms = int(active.spec.interval_seconds * 1000)
            slot = row.next_due_ms
            skip_dispatch = False
            schedule_events = []
            next_due = command.observed_at_ms + interval_ms
            if active.spec.mode == "scheduled":
                missed = (command.observed_at_ms - row.next_due_ms) // interval_ms
                if missed:
                    schedule_events.append((row.name, row.next_due_ms, "skipped", missed,
                                            "missed-period", command.observed_at_ms))
                slot = row.next_due_ms + missed * interval_ms
                next_due = slot + interval_ms
                # Status effects settle earlier work before deciding whether this slot is busy.
                skip_dispatch = False
                if self._store.cycle_for_routine(row.name) is not None:
                    skip_dispatch = True
                    schedule_events.append((row.name, slot, "skipped", 1, "cycle-busy", command.observed_at_ms))
                    # Skip the slot without minting a new routine revision: the
                    # version is the in-flight cycle's completion fence
                    # (effect/row/cycle versions must agree), so bumping it
                    # here would drop the running cycle's completion, orphan
                    # the cycle and leave every later slot cycle-busy forever
                    # (field report: version 32461 -> 32469, cycle 32461).
                    self._store.apply(routine=replace(row, next_due_ms=next_due),
                                      schedule_events=tuple(schedule_events))
                    continue
                schedule_events.append((row.name, slot, "admitted", 1, "scheduled", command.observed_at_ms))
            elif self._store.cycle_for_routine(row.name) is not None:
                continue
            checked += 1
            version = self._next_version()
            correlation_id = f"routine-cycle-{uuid4().hex}"
            effect = RoutineSourceQueryEffect(
                effect_id=f"routine-io-{uuid4().hex}",
                parent_correlation_id=correlation_id,
                generation=self._generation,
                version=version,
                routine_name=row.name,
                source_kind=active.spec.source_kind,
                source_filter=active.spec.source_filter,
                source_idle_threshold_seconds=active.spec.source_idle_threshold_seconds,
                coordinator=active.spec.actor or active.spec.produces or active.owner,
                scheduled_slot_ms=slot, skip_dispatch=skip_dispatch,
            )
            updated = replace(
                row,
                next_due_ms=next_due,
                version=version,
            )
            cycle = RoutineCycleRow(
                correlation_id=correlation_id,
                routine_name=row.name,
                generation=self._generation,
                version=version,
                outcomes_json=row.outcomes,
                occurrence_slot_ms=slot,
            )
            self._store.apply(
                routine=updated,
                schedule_events=tuple(schedule_events),
                cycle=cycle,
                add_effects=(self.effect_row(effect),),
            )
            self._publish(effect)
        self._publish(
            RoutineTimerCompleted(
                command.correlation_id,
                self._generation,
                self._epoch,
                checked,
            )
        )
