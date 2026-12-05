# Decision record (file header; no inline comments by repository rule):
# - Constructor rollback (2026-12-04): if any worker's start raises, the
#   lane is closed under its condition so already-started workers see
#   closed with no pending tokens and return, then only the started threads
#   are joined under one shared deadline before the original exception
#   propagates. Normal idle parking stays an untimed condition wait; the
#   exact wait/join call surface is pinned by the unbounded-waits gate test.
# mobe-unbounded-wait-allow: wait - idle workers release the lane condition and recheck queue, closed and pending on submit, settle, close or constructor-rollback notification
# - Completion re-send (D2 hazard): an owner keeps its mailbox across a
#   restart and accepts tells while restart_pending, so re-sending every
#   retry interval regardless of the admission result would pile duplicate
#   completions into the kept mailbox (about 200 per completion at a 2 s
#   backoff) until other callers saw OVERLOADED. The lane now re-sends only
#   after a non-ACCEPTED admission, or once the accepted copy has left the
#   owner's mailbox without an acknowledgement (consumed by a handler that
#   did not ack, lost with a generation that crashed, or dead-lettered). The
#   admission trace in contracts.py supplies that probe for owners whose
#   engine records one; an owner whose complete() makes no traced admission
#   keeps the shipped retry-every-interval behaviour.
#   Reading "re-send on a generation change" as "re-send once the copy left
#   the mailbox" is 待 HQ 追认: it covers the generation change and keeps the
#   shipped retry-until-ack liveness for owners that consume without acking.
# - Terminal delivery rows (ABI v1 9.4, EFF-07/08): a complete() callback may
#   return OwnerGone(reason) instead of an AdmissionResult when the owner has
#   reached stopped or quarantined. The lane then hands the completion ONCE
#   to its dead_letter_sink with that reason and settles the token in the
#   same step, so the worker exits once its queue is empty (9.5). The row is
#   opt-in: a callback that only returns AdmissionResult keeps the shipped
#   retry-until-acknowledged behaviour while business owners migrate (B*).
"""Bounded effect execution with actor-acknowledged completion custody.

The handler is a fixed domain dependency. Requests contain immutable domain
values, never caller-provided executable closures. Admission is not settlement;
capacity stays reserved until the owner acknowledges the completion token.
"""

from __future__ import annotations

import collections
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from mobe.core.engine.contracts  import (
    AdmissionResult,
    close_admission_trace,
    open_admission_trace,
)
from mobe.kernel.impl.facts.cost_counters import (
    RuntimeCpuCounters,
    runtime_cpu_counters,
)

RequestT = TypeVar("RequestT")
ResultT = TypeVar("ResultT")

_ERROR_DETAIL_BYTES = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_OWNER_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+"
    r"(?![A-Za-z0-9.-])"
)


def _error_detail(error: BaseException) -> str | None:
    try:
        detail = getattr(error, "safe_detail", None)
    except BaseException:
        return None
    if not isinstance(detail, str) or not detail:
        return None
    detail = _CONTROL.sub(" ", detail)
    detail = _OWNER_EMAIL.sub("[REDACTED_EMAIL]", detail)
    encoded = detail.encode("utf-8")
    if len(encoded) <= _ERROR_DETAIL_BYTES:
        return detail
    return encoded[:_ERROR_DETAIL_BYTES].decode("utf-8", errors="ignore")


@dataclass(frozen=True, slots=True)
class EffectRequest(Generic[RequestT]):
    operation_id: str
    generation: int
    payload: RequestT


@dataclass(frozen=True, slots=True)
class EffectCompleted(Generic[ResultT]):
    operation_id: str
    generation: int
    result: ResultT | None = None
    error: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class OwnerGone:
    """complete() result for an owner in a terminal state (9.4)."""

    reason: str


@dataclass(frozen=True, slots=True)
class EffectLaneSnapshot:
    outstanding: int
    rejected: int
    completion_retries: int
    closed: bool


class EffectLane(Generic[RequestT, ResultT]):
    def __init__(
        self,
        *,
        name: str,
        execute: Callable[[RequestT], ResultT],
        complete: Callable[[EffectCompleted[ResultT]], AdmissionResult | OwnerGone],
        capacity: int = 32,
        workers: int = 1,
        retry_seconds: float = 0.01,
        cpu_accounting: RuntimeCpuCounters = runtime_cpu_counters,
        dead_letter_sink: Callable[[EffectCompleted[ResultT], str], None] | None = None,
    ) -> None:
        if capacity < 1 or workers < 1 or retry_seconds <= 0:
            raise ValueError(
                "effect capacity, workers and retry interval must be positive"
            )
        self._execute = execute
        self._complete = complete
        self._dead_letter_sink = dead_letter_sink
        self._capacity = capacity
        self._retry = retry_seconds
        self._cpu_accounting = cpu_accounting
        self._cpu_owner = cpu_accounting.owner(name)
        # Reservations bound capacity; the condition owns queue access.
        # Idle workers park until submission or custody settlement wakes them.
        self._requests: collections.deque[EffectRequest[RequestT]] = collections.deque()
        self._condition = threading.Condition()
        self._pending: dict[tuple[str, int], threading.Event] = {}
        self._submitted: set[tuple[str, int]] = set()
        self._closed = False
        self._rejected = self._retries = 0
        self._threads = tuple(
            threading.Thread(target=self._run, name=f"{name}-{i}", daemon=True)
            for i in range(workers)
        )
        started: list[threading.Thread] = []
        try:
            for thread in self._threads:
                thread.start()
                started.append(thread)
        except BaseException:
            with self._condition:
                self._closed = True
                self._condition.notify_all()
            deadline = time.monotonic() + 5.0
            for thread in started:
                thread.join(max(0.0, deadline - time.monotonic()))
            raise

    def submit(self, request: EffectRequest[RequestT]) -> AdmissionResult:
        result = self.reserve(request.operation_id, request.generation)
        if result is not AdmissionResult.ACCEPTED:
            return result
        return self.submit_reserved(request)

    def reserve(self, operation_id: str, generation: int) -> AdmissionResult:
        """Reserve capacity before a durable commit creates its effect intent."""
        token = (operation_id, generation)
        with self._condition:
            if self._closed:
                self._rejected += 1
                return AdmissionResult.CLOSED
            if token in self._pending:
                return AdmissionResult.ACCEPTED
            if len(self._pending) >= self._capacity:
                self._rejected += 1
                return AdmissionResult.OVERLOADED
            self._pending[token] = threading.Event()
            return AdmissionResult.ACCEPTED

    def submit_reserved(self, request: EffectRequest[RequestT]) -> AdmissionResult:
        """Complete admitted custody, even after close stops new reservations.

        This cannot overflow: the reservation already owns a capacity slot.
        Callers cancel a reservation only when their durable commit failed.
        """
        token = (request.operation_id, request.generation)
        with self._condition:
            if token not in self._pending:
                self._rejected += 1
                return AdmissionResult.CLOSED
            if token in self._submitted:
                return AdmissionResult.ACCEPTED
            self._submitted.add(token)
            self._requests.append(request)
            self._condition.notify_all()
            return AdmissionResult.ACCEPTED

    def cancel_reservation(self, operation_id: str, generation: int) -> bool:
        token = (operation_id, generation)
        with self._condition:
            if token in self._submitted:
                return False
            receipt = self._pending.pop(token, None)
            if receipt is None:
                return False
            receipt.set()
            self._condition.notify_all()
            return True

    def acknowledge(self, operation_id: str, generation: int) -> bool:
        """Owner calls only after handling the completion, including rejection
        of stale generations. Never acknowledge merely after mailbox admission.
        """
        with self._condition:
            token = (operation_id, generation)
            if token not in self._submitted:
                return False
            receipt = self._pending.pop(token, None)
            if receipt is None:
                return False
            receipt.set()
            self._submitted.discard(token)
            self._condition.notify_all()
            return True

    def _take_request(self) -> EffectRequest[RequestT] | None:
        with self._condition:
            while not self._requests:
                if self._closed and not self._pending:
                    return None
                self._condition.wait()
            return self._requests.popleft()

    def _run(self) -> None:
        while True:
            request = self._take_request()
            if request is None:
                return
            token = (request.operation_id, request.generation)
            with self._condition:
                receipt = self._pending[token]
            try:
                costs = self._cpu_accounting
                owner = self._cpu_owner
                account = owner is not None and costs.enabled
                started_cpu = (
                    time.thread_time() if account else 0.0
                )
                try:
                    result = self._execute(request.payload)
                finally:
                    if account and owner is not None:
                        try:
                            costs.record_normalized(
                                owner,
                                type(request.payload).__name__,
                                cpu_seconds=time.thread_time() - started_cpu,
                            )
                        except Exception:  # noqa: BLE001 - accounting never changes the outcome
                            pass
                event = EffectCompleted(
                    request.operation_id, request.generation, result
                )
            except BaseException as error:
                # Native adapters may raise SystemExit/KeyboardInterrupt on
                # their own worker. Accepted custody must still reach the owner.
                event = EffectCompleted(
                    request.operation_id,
                    request.generation,
                    error=type(error).__name__,
                    detail=_error_detail(error),
                )
            self._deliver(event, receipt, token)

    def _deliver(
        self,
        event: EffectCompleted[ResultT],
        receipt: threading.Event,
        token: tuple[str, int],
    ) -> None:
        """Hand one completion to its owner until it is acknowledged or the owner is gone."""

        queued: Callable[[], bool] | None = None
        while not receipt.is_set():
            if queued is None or not queued():
                admission, queued = self._offer(event)
                if isinstance(admission, OwnerGone):
                    self._settle_undeliverable(event, token, admission.reason)
                    return
            if receipt.wait(self._retry):
                return
            with self._condition:
                self._retries += 1

    def _offer(
        self, event: EffectCompleted[ResultT]
    ) -> tuple[AdmissionResult | OwnerGone | None, Callable[[], bool] | None]:
        open_admission_trace()
        try:
            admission = self._complete(event)
        except BaseException:
            admission = None
        finally:
            probe = close_admission_trace()
        return admission, probe if admission is AdmissionResult.ACCEPTED else None

    def _settle_undeliverable(
        self, event: EffectCompleted[ResultT], token: tuple[str, int], reason: str
    ) -> None:
        with self._condition:
            receipt = self._pending.pop(token, None)
            if receipt is None:
                return
            self._submitted.discard(token)
            receipt.set()
            self._condition.notify_all()
        if self._dead_letter_sink is not None:
            try:
                self._dead_letter_sink(event, reason)
            except BaseException:
                pass

    def snapshot(self) -> EffectLaneSnapshot:
        with self._condition:
            return EffectLaneSnapshot(
                len(self._pending), self._rejected, self._retries, self._closed
            )

    def close(self, timeout: float = 1.0) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        return not any(thread.is_alive() for thread in self._threads)
