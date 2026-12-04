"""Fair wake scheduling with a hard preview/formal-delivery boundary."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from mobe.core.runtime.agent.desired_state import DesiredState, InteractiveSession
from mobe.kernel import Logger


class WakeStatus(StrEnum):
    ACCEPTED = "accepted"
    SIGNALLED = "signalled"
    BUSY = "busy"
    OFFLINE = "offline"
    FAILED = "failed"


class WakeDeliveryState(StrEnum):
    """Daemon delivery lifecycle as observed by the wake edge.

    ``SIGNALLED`` means only that a harness transport accepted the edge.
    ``AWAITING_ACK`` means ``harness_read`` took custody in the model turn.  In
    neither state is the daemon delivery complete.
    """

    QUEUED = "queued"
    SIGNALLED = "signalled"
    AWAITING_ACK = "awaiting_ack"


@dataclass(frozen=True, slots=True)
class WakeAttempt:
    status: WakeStatus
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class WakeCommand:
    kind: Literal["formal"]
    actor: str
    delivery_id: str
    cwd: str
    command: tuple[str, ...]
    prompt: str
    origin: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class WakeOutcome:
    actor: str
    delivery_id: str
    message_id: str
    status: WakeStatus
    detail: str | None = None


@runtime_checkable
class InteractiveSessionStore(Protocol):
    def load(self) -> DesiredState: ...


@runtime_checkable
class WakeDriver(Protocol):
    async def wake(self, command: WakeCommand) -> WakeAttempt: ...


@dataclass(frozen=True, slots=True)
class _BatchCustody:
    """One accepted snapshot's custody at one injection point.

    ``consumed`` is the connector's proof that a real model turn took this
    exact text; ``replay`` is an explicit, bounded re-delivery (a connector
    generation rearm or a restart recovery), never a count-change response.
    """

    cursor: str
    message_ids: tuple[str, ...]
    text: str
    predecessor_cursor: str | None = None
    consumed: bool = False
    replay: bool = False
    generation: str | None = None
    signalled_at: float | None = None


@dataclass(frozen=True, slots=True)
class _QueuedWake:
    actor: str
    delivery_id: str
    message_id: str
    attempt: int = 0
    not_before: float = 0.0
    state: WakeDeliveryState = WakeDeliveryState.QUEUED
    origin: Mapping[str, object] | None = None
    batch: _BatchCustody | None = None


class WakeCoordinator:
    """Schedule formal wakes fairly while leaving preview completely inert.

    One dispatch pass visits every actor with queued work at most once. The
    actor's first eligible due item consumes that scheduling slot. A busy actor
    is put at the tail with backoff, so it cannot hold another actor's formal
    delivery behind repeated harness rejections.

    Renotify policy is state-dependent. ``SIGNALLED`` means the transport
    accepted the edge but nothing proves a model turn saw it, so the edge is
    resignalled on ``resignal_delay`` (default 30s, doubling, 300s cap).
    ``AWAITING_ACK`` means ``harness_read`` took custody — the session has
    demonstrably seen the delivery, so resignalling is suppressed entirely
    except one fallback nudge every ``read_retry_delay`` seconds (default 10
    minutes) in case the session died between read and reply/ack. A delivery
    that reached ``AWAITING_ACK`` never rejoins the aggressive signalled
    cadence; only a durable reply/ack clears its key.
    """

    def __init__(
        self,
        sessions: InteractiveSessionStore,
        driver: WakeDriver,
        *,
        logger: Logger | None = None,
        clock: Callable[[], float] = time.monotonic,
        retry_delay: Callable[[int], float] | None = None,
        resignal_delay: Callable[[int], float] | None = None,
        read_retry_delay: float = 600.0,
    ) -> None:
        if read_retry_delay <= 0:
            raise ValueError("read_retry_delay must be positive")
        self._sessions = sessions
        self._driver = driver
        self._logger = logger
        self._clock = clock
        self._retry_delay = retry_delay or _default_retry_delay
        self._resignal_delay = resignal_delay or _default_resignal_delay
        self._read_retry_delay = read_retry_delay
        self._queues: dict[str, deque[_QueuedWake]] = {}
        self._actors: deque[str] = deque()
        self._keys: set[tuple[str, str]] = set()
        self._pending_count = 0

    @property
    def pending_count(self) -> int:
        return self._pending_count

    def preview(self, actor: str, summaries: Sequence[Mapping[str, object]]) -> str:
        """Render observation-only text; never enqueue or invoke a wake driver."""

        lines = [
            "PREVIEW ONLY — this is not a formal Harness delivery and must not be replied to.",
            f"Actor {actor} may have durable messages. Call harness_read for daemon-authoritative state.",
        ]
        for summary in summaries:
            sender = _one_line(str(summary.get("from", "unknown")), 40)
            text = _one_line(str(summary.get("text", "")), 120)
            lines.append(f"- {sender}: {text}")
        return "\n".join(lines)

    def enqueue(
        self,
        actor: str,
        delivery_id: str,
        *,
        message_id: str | None = None,
        origin: Mapping[str, object] | None = None,
    ) -> bool:
        canonical_message_id = message_id or delivery_id
        if not actor or not delivery_id or not canonical_message_id:
            raise ValueError("formal wake requires actor, delivery_id, and message_id")
        key = (actor, delivery_id)
        if key in self._keys:
            # A transport notification may enqueue the opaque delivery edge
            # before the next daemon poll reveals its stable Harness message
            # identity. Enrich that existing item instead of emitting a
            # trajectory under the epoch-scoped delivery id.
            queue = self._queues.get(actor)
            if queue is not None:
                self._queues[actor] = deque(
                    replace(
                        item,
                        message_id=canonical_message_id,
                        origin=origin or item.origin,
                    )
                    if item.delivery_id == delivery_id
                    else item
                    for item in queue
                )
            return False
        self._keys.add(key)
        queue = self._queues.get(actor)
        if queue is None:
            queue = deque()
            self._queues[actor] = queue
            self._actors.append(actor)
        queue.append(
            _QueuedWake(
                actor=actor,
                delivery_id=delivery_id,
                message_id=canonical_message_id,
                origin=origin,
            )
        )
        self._pending_count += 1
        return True

    def enqueue_batch(
        self,
        actor: str,
        *,
        cursor: str,
        message_ids: Iterable[str],
        text: str,
        predecessor_cursor: str | None = None,
        generation: str | None = None,
    ) -> bool:
        """Queue one accepted-edge candidate without replacing an unconsumed one.

        Enqueuing is not injection.  While an earlier batch at this actor is
        signalled and unconsumed, this record simply waits: the debounce rule
        is enforced in :meth:`dispatch_due`, where the driver -- and therefore
        the only user-visible noise -- lives.
        """

        if not actor or not cursor or not text:
            raise ValueError("a batch wake requires actor, cursor and text")
        members = tuple(message_ids)
        if not members:
            raise ValueError("a batch wake requires at least one message id")
        if self._batch_item(actor, cursor) is not None:
            return False
        key = (actor, cursor)
        if key in self._keys:
            return False
        self._keys.add(key)
        queue = self._queues.get(actor)
        gated = None
        if queue is None:
            queue = deque()
            self._queues[actor] = queue
            self._actors.append(actor)
        else:
            gated = _signalled_batch_unconsumed(queue)
        queue.append(
            _QueuedWake(
                actor=actor,
                delivery_id=cursor,
                message_id=members[0],
                batch=_BatchCustody(
                    cursor=cursor,
                    message_ids=members,
                    text=text,
                    predecessor_cursor=predecessor_cursor,
                    generation=generation,
                ),
            )
        )
        self._pending_count += 1
        if gated is not None:
            self._log_gated(gated, now=self._clock())
        return True

    def _batch_item(self, actor: str, cursor: str) -> _QueuedWake | None:
        for item in self._queues.get(actor, ()):
            if item.batch is not None and item.batch.cursor == cursor:
                return item
        return None

    def _rewrite(self, actor: str, item: _QueuedWake, **changes: object) -> None:
        """Replace one queue entry in place (frozen dataclasses, one deque)."""

        self._queues[actor] = deque(
            replace(queued, **changes) if queued is item else queued  # type: ignore[arg-type]
            for queued in self._queues.get(actor, ())
        )

    def observe_batch_consumed(self, actor: str, *, cursor: str) -> bool:
        """A real model turn took this text: the cursor moves to AWAITING_ACK."""

        item = self._batch_item(actor, cursor)
        if item is None or item.batch is None:
            return False
        changed = item.state is not WakeDeliveryState.AWAITING_ACK
        self._rewrite(
            actor,
            item,
            state=WakeDeliveryState.AWAITING_ACK,
            not_before=(
                self._clock() + self._read_retry_delay
                if changed
                else item.not_before
            ),
            batch=replace(item.batch, consumed=True, replay=False),
        )
        return changed

    def rearm_batch(self, actor: str, *, cursor: str, generation: str) -> bool:
        """A connector generation change replays the retained cursor exactly once."""

        item = self._batch_item(actor, cursor)
        if item is None or item.batch is None:
            return False
        if item.batch.generation == generation:
            return False
        self._rewrite(
            actor,
            item,
            not_before=self._clock(),
            batch=replace(item.batch, replay=True, generation=generation),
        )
        return True

    def recover_batch(
        self,
        actor: str,
        *,
        cursor: str,
        message_ids: Iterable[str],
        text: str,
        generation: str,
    ) -> bool:
        """Restart recovery: queue exactly one record for an accepted cursor."""

        if not self.enqueue_batch(
            actor,
            cursor=cursor,
            message_ids=message_ids,
            text=text,
            generation=generation,
        ):
            return False
        item = self._batch_item(actor, cursor)
        if item is None or item.batch is None:
            return False
        self._rewrite(
            actor,
            item,
            state=WakeDeliveryState.SIGNALLED,
            not_before=self._clock(),
            batch=replace(item.batch, replay=True, generation=generation),
        )
        return True

    def batch_members(self, actor: str, *, cursor: str) -> tuple[str, ...]:
        item = self._batch_item(actor, cursor)
        if item is None or item.batch is None:
            return ()
        return item.batch.message_ids

    def delivery_state(self, actor: str, delivery_id: str) -> WakeDeliveryState | None:
        queue = self._queues.get(actor, ())
        return next(
            (item.state for item in queue if item.delivery_id == delivery_id),
            None,
        )

    def pending_deliveries(self, actor: str) -> tuple[str, ...]:
        """Snapshot the delivery ids currently keyed for one actor."""

        return tuple(item.delivery_id for item in self._queues.get(actor, ()))

    def rearm(self, actor: str, delivery_ids: Iterable[str]) -> int:
        """Make an existing backlog immediately eligible after session recovery.

        Recovery is not completion: every delivery retains its current state and
        still requires a durable reply/ack.  This only bypasses a stale
        ``not_before`` left by a notification sent to the pre-recovery session.
        """

        identifiers = set(delivery_ids)
        queue = self._queues.get(actor)
        if not identifiers or queue is None:
            return 0
        now = self._clock()
        changed = 0
        updated: deque[_QueuedWake] = deque()
        for item in queue:
            if item.delivery_id in identifiers and item.not_before > now:
                item = replace(item, not_before=now)
                changed += 1
            updated.append(item)
        self._queues[actor] = updated
        return changed

    def observe_read(self, actor: str, delivery_ids: Iterable[str]) -> int:
        """Mark daemon-returned deliveries as taken over, without completing them."""

        identifiers = set(delivery_ids)
        queue = self._queues.get(actor)
        if not identifiers or queue is None:
            return 0
        changed = 0
        updated: deque[_QueuedWake] = deque()
        for item in queue:
            if (
                item.delivery_id in identifiers
                and item.state != WakeDeliveryState.AWAITING_ACK
            ):
                item = replace(
                    item,
                    state=WakeDeliveryState.AWAITING_ACK,
                    not_before=self._clock() + self._read_retry_delay,
                )
                changed += 1
            updated.append(item)
        self._queues[actor] = updated
        return changed

    def complete(self, actor: str, delivery_id: str) -> bool:
        """Settle one id: a scalar delivery key, or one batch member.

        Settlement stays per message id.  A batch record is retired only when
        its last member settles; until then the record keeps its exact cursor
        and text, so a recovery replay can only return the live subset.
        """

        queue = self._queues.get(actor)
        if queue is None:
            return False
        key = (actor, delivery_id)
        if key in self._keys:
            remaining = deque(
                item for item in queue if item.delivery_id != delivery_id
            )
            self._keys.remove(key)
            self._pending_count -= 1
            if remaining:
                self._queues[actor] = remaining
            else:
                del self._queues[actor]
                self._actors = deque(item for item in self._actors if item != actor)
            return True
        for item in queue:
            if item.batch is None or delivery_id not in item.batch.message_ids:
                continue
            rest = tuple(
                member for member in item.batch.message_ids if member != delivery_id
            )
            if rest:
                self._queues[actor] = deque(
                    replace(
                        queued,
                        message_id=rest[0],
                        batch=replace(item.batch, message_ids=rest),
                    )
                    if queued is item
                    else queued
                    for queued in queue
                )
                return True
            self._keys.discard((actor, item.delivery_id))
            self._pending_count -= 1
            remaining = deque(queued for queued in queue if queued is not item)
            if remaining:
                self._queues[actor] = remaining
            else:
                del self._queues[actor]
                self._actors = deque(entry for entry in self._actors if entry != actor)
            return True
        return False

    async def dispatch_due(self) -> list[WakeOutcome]:
        now = self._clock()
        sessions = {
            item.actor: item for item in self._sessions.load().interactive_sessions
        }
        outcomes: list[WakeOutcome] = []
        # Visit each actor once. A busy actor therefore consumes one scheduling
        # slot, regardless of how many deliveries it has accumulated.
        visits = len(self._actors)
        for _ in range(visits):
            actor = self._actors.popleft()
            queue = self._queues[actor]
            gated = _signalled_batch_unconsumed(queue)
            if gated is not None and gated.not_before > now:
                self._actors.append(actor)
                continue
            due_index = queue.index(gated) if gated is not None else None
            if due_index is None:
                for index, queued_item in enumerate(queue):
                    if queued_item.not_before <= now:
                        due_index = index
                        break
                    if queued_item.state != WakeDeliveryState.AWAITING_ACK:
                        break
            if due_index is None:
                self._actors.append(actor)
                continue
            unread_batch_size = sum(
                queued_item.state != WakeDeliveryState.AWAITING_ACK
                for queued_item in queue
            )
            item = queue[due_index]
            del queue[due_index]
            session = sessions.get(item.actor)
            if session is None:
                attempt = WakeAttempt(
                    WakeStatus.OFFLINE, "actor has no interactive session registration"
                )
            else:
                attempt = await self._driver.wake(
                    _formal_command(
                        item,
                        session,
                        unread_batch_size=unread_batch_size,
                    )
                )
            outcomes.append(
                WakeOutcome(
                    actor=item.actor,
                    delivery_id=item.delivery_id,
                    message_id=item.message_id,
                    status=attempt.status,
                    detail=attempt.detail,
                )
            )
            next_attempt = item.attempt + 1
            batch = item.batch
            if batch is not None and attempt.status == WakeStatus.ACCEPTED:
                queue.insert(
                    due_index,
                    replace(
                        item,
                        state=(
                            WakeDeliveryState.AWAITING_ACK
                            if item.state == WakeDeliveryState.AWAITING_ACK
                            else WakeDeliveryState.SIGNALLED
                        ),
                        attempt=next_attempt,
                        not_before=now
                        + (
                            self._read_retry_delay
                            if item.state == WakeDeliveryState.AWAITING_ACK
                            else self._resignal_delay(next_attempt)
                        ),
                        batch=replace(
                            batch,
                            replay=False,
                            signalled_at=(
                                batch.signalled_at
                                if batch.signalled_at is not None
                                else now
                            ),
                        ),
                    ),
                )
                outcomes[-1] = replace(outcomes[-1], status=WakeStatus.SIGNALLED)
            elif batch is not None and item.state == WakeDeliveryState.SIGNALLED:
                queue.insert(
                    due_index,
                    replace(
                        item,
                        attempt=next_attempt,
                        not_before=now + self._retry_delay(next_attempt),
                    ),
                )
            elif item.state == WakeDeliveryState.AWAITING_ACK:
                # Read custody is proof the session saw this delivery; this
                # wake was the long-timeout fallback for a session that may
                # have died after read. Whatever the transport said, stay in
                # AWAITING_ACK on the long window — never fall back to the
                # aggressive signalled cadence.
                queue.insert(
                    due_index,
                    replace(
                        item,
                        attempt=next_attempt,
                        not_before=now + self._read_retry_delay,
                    ),
                )
                if attempt.status == WakeStatus.ACCEPTED:
                    outcomes[-1] = replace(outcomes[-1], status=WakeStatus.SIGNALLED)
            elif attempt.status == WakeStatus.ACCEPTED:
                queue.insert(
                    due_index,
                    replace(
                        item,
                        state=WakeDeliveryState.SIGNALLED,
                        attempt=next_attempt,
                        not_before=now + self._resignal_delay(next_attempt),
                    ),
                )
                outcomes[-1] = replace(outcomes[-1], status=WakeStatus.SIGNALLED)
            else:
                queue.insert(
                    due_index,
                    replace(
                        item,
                        state=WakeDeliveryState.QUEUED,
                        attempt=next_attempt,
                        not_before=now + self._retry_delay(next_attempt),
                    ),
                )
            if queue:
                self._actors.append(actor)
            else:
                del self._queues[actor]
            self._log_outcome(outcomes[-1], attempt=next_attempt)
        return outcomes

    def _log_gated(self, item: _QueuedWake, *, now: float) -> None:
        logger = self._logger
        batch = item.batch
        if logger is None or batch is None:
            return
        waited = (
            0.0
            if batch.signalled_at is None
            else max(0.0, now - batch.signalled_at)
        )
        try:
            logger.log(
                "info",
                "wake.gated",
                messageId=item.message_id,
                correlationId=item.message_id,
                node="wake",
                actorId=item.actor,
                deliveryId=item.delivery_id,
                cursor=batch.cursor,
                waitedSeconds=waited,
            )
        except (NameError, ImportError):
            raise
        except OSError:
            return

    def _log_outcome(self, outcome: WakeOutcome, *, attempt: int) -> None:
        logger = self._logger
        if logger is None:
            return
        event = f"wake.{outcome.status.value}"
        level = "info" if outcome.status is WakeStatus.SIGNALLED else "warn"
        try:
            logger.log(
                level,
                event,
                messageId=outcome.message_id,
                correlationId=outcome.message_id,
                node="wake",
                actorId=outcome.actor,
                deliveryId=outcome.delivery_id,
                attempt=attempt,
                **({"detail": outcome.detail} if outcome.detail is not None else {}),
            )
        except (NameError, ImportError):
            raise
        except OSError:
            # Wake custody/retry is authoritative. A local log I/O failure may
            # not change whether the delivery is signalled or retained.
            return


def _signalled_batch_unconsumed(
    queue: Sequence[_QueuedWake],
) -> _QueuedWake | None:
    """Return the accepted batch whose model consumption is still unproven."""

    return next(
        (
            item
            for item in queue
            if item.batch is not None
            and not item.batch.consumed
            and item.state == WakeDeliveryState.SIGNALLED
            and not item.batch.replay
        ),
        None,
    )


def _formal_command(
    item: _QueuedWake,
    session: InteractiveSession,
    *,
    unread_batch_size: int,
) -> WakeCommand:
    if item.batch is not None:
        # The daemon renderer owns every byte of the injected text.
        return WakeCommand(
            kind="formal",
            actor=item.actor,
            delivery_id=item.batch.cursor,
            cwd=session.cwd,
            command=session.command,
            prompt=item.batch.text,
            origin=item.origin,
        )
    if item.state == WakeDeliveryState.AWAITING_ACK:
        prompt = (
            f"Harness delivery_id={item.delivery_id} for actor={item.actor} remains "
            "awaiting a durable reply or ack. Call harness_read for "
            "daemon-authoritative state, then use harness_reply or harness_ack."
        )
    else:
        noun = "delivery" if unread_batch_size == 1 else "deliveries"
        prompt = (
            f"Harness backlog has {unread_batch_size} pending {noun} for "
            f"actor={item.actor} (first due delivery_id={item.delivery_id}). Call "
            "harness_read once and drain the entire FIFO batch; then use "
            "harness_reply or harness_ack for every item."
        )
    return WakeCommand(
        kind="formal",
        actor=item.actor,
        delivery_id=item.delivery_id,
        cwd=session.cwd,
        command=session.command,
        prompt=prompt,
        origin=item.origin,
    )


def _default_retry_delay(attempt: int) -> float:
    """Failure retry (busy/offline/crashed edge): fast, 1s doubling to 60s."""

    return min(60.0, float(2 ** min(attempt - 1, 6)))


def _default_resignal_delay(attempt: int) -> float:
    """Accepted-but-unread renotify cadence: 30s, 60s, 120s, 240s, 300s cap.

    Deliberately much steeper than the failure retry — an accepted edge that
    has not been read yet is probably a session mid-turn, and every resignal
    is user-visible noise (production observed 5 pushes for one message under
    the old shared 1s-start curve).
    """

    return min(300.0, 30.0 * float(2 ** min(attempt - 1, 4)))


def _one_line(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    return compact if len(compact) <= limit else f"{compact[: limit - 1]}…"
