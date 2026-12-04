from __future__ import annotations

import sys
import threading
from dataclasses import replace
from pathlib import Path
import pytest
from mobe.kernel import ActorCell
from mobe.core.engine import AdmissionResult, ActorState
from mobe.kernel.impl.contracts.ports import PortAdmission, PortCommandRejected
from mobe.core.edge.adapters.platform.lark.contracts.reply_bridge import LarkReplyBridgeTransport
from mobe.core.domain.messaging.inbox.actor import DeliveryCustodyCoordinator, DispatchIoCompleted, DispatchIoFailed, DispatchIoRequested, DispatchOutcome, DispatchOutcomeKind, InboxAuthorityTimeout
from mobe.core.domain.messaging.inbox.actor.events import ReassociateIoCompletion, ReconcileIoHandoffs
from mobe.core.domain.messaging.inbox.authority import DeliveryCustodyFacade
from mobe.core.domain.messaging.inbox.contracts.api import InboxMessage
from mobe.core.domain.messaging.inbox.memory import MemoryDeliveryTransport
from mobe.core.domain.messaging.inbox.contracts.ports import (
    CloseInboxCommand,
    InboxClosed,
    ReceiveMessageCommand,
    RetryDueCommand,
    RetryIoCompleted,
    SubmissionCompleted,
    SubmitMessageCommand,
)

from ..support import (
    _BlockingTransport,
    _CompletionAdmissionHost,
    _Events,
    _OnlineTransport,
    _UNBUDGETED_RESTART_WAIT_SECONDS,
    _close,
    _message,
    _actor_host,
    _wait_until,
)


def test_completion_overload_retries_without_repeating_transport(
    tmp_path: Path,
) -> None:
    events = _Events()
    runtime = _CompletionAdmissionHost(overloaded_before_accept=3)
    transport = _OnlineTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3",
        transport,
        events,
        actor_host=runtime,
        completion_deadline=0.5,
        completion_backoff=(0.001,),
    )
    assert coordinator.submit(SubmitMessageCommand("completion-retry", _message())) is (
        PortAdmission.ACCEPTED
    )
    _wait_until(
        lambda: any(
            isinstance(item, SubmissionCompleted)
            and item.correlation_id == "completion-retry"
            for item in events.snapshot()
        )
    )
    completed = [
        item
        for item in events.snapshot()
        if isinstance(item, SubmissionCompleted)
        and item.correlation_id == "completion-retry"
    ]
    assert runtime.completion_attempts == 4
    assert transport.deliveries == ["m1"]
    assert len(completed) == 1
    assert coordinator.read_counts().outbox_count == 0
    _close(coordinator, events)


def test_closed_completion_hands_back_durable_outbox_for_new_generation_retry(
    tmp_path: Path,
) -> None:
    # This tests durable generation takeover, not the wall-clock time taken
    # by the engine to reopen SQLite under CI load.
    events = _Events()
    runtime = _CompletionAdmissionHost(closed=True)
    transport = _OnlineTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3",
        transport,
        events,
        actor_host=runtime,
        completion_deadline=0.05,
        completion_backoff=(0.001,),
    )
    try:
        assert coordinator.submit(
            SubmitMessageCommand("closed-completion", _message(), now_ms=10)
        ) is PortAdmission.ACCEPTED
        _wait_until(
            lambda: any(
                isinstance(item, DispatchIoFailed)
                and item.correlation_id == "closed-completion"
                and item.code == "COMPLETION_DURABLY_HANDED_OFF"
                for item in events.snapshot()
            )
        )
        assert transport.deliveries == ["m1"]
        assert coordinator.read_counts().outbox_count == 1
        assert not any(
            isinstance(item, SubmissionCompleted)
            and item.correlation_id == "closed-completion"
            for item in events.snapshot()
        )

        assert coordinator._cell.tell(object()) is AdmissionResult.ACCEPTED
        # The engine supervises the restart inside the ABI module, so there is
        # no Python timer to fire -- the generation wait below covers it.
        # Record every (state, generation) the wait observes, so a timeout says
        # which of two identical-looking reds it was (#549 unit 11807): a slow
        # restart ends on RESTART_PENDING/2, a failed restart attempt moves past
        # generation 2 and never matches.  Diagnostics only; the budget is unchanged.
        trace: list[tuple[str, int]] = []

        def restarted_as_generation_two() -> bool:
            snapshot = coordinator._cell.snapshot()
            cell = (snapshot.state.name, snapshot.generation)
            if not trace or trace[-1] != cell:
                trace.append(cell)
            return snapshot.state is ActorState.RUNNING and snapshot.generation == 2

        def generation_trace() -> str:
            snapshot = coordinator._cell.snapshot()
            return (
                f"last state={snapshot.state.name} generation={snapshot.generation}; "
                f"observed={trace}"
            )

        _wait_until(
            restarted_as_generation_two,
            timeout=_UNBUDGETED_RESTART_WAIT_SECONDS,
            describe=generation_trace,
        )
        runtime.allow_completions()
        assert coordinator.submit(
            RetryDueCommand(
                correlation_id="retry-after-handoff",
                generation=coordinator.generation,
                version=coordinator.version,
                now_ms=10,
            )
        ) is PortAdmission.ACCEPTED
        _wait_until(
            lambda: any(
                isinstance(item, RetryIoCompleted)
                and item.correlation_id == "retry-after-handoff"
                for item in events.snapshot()
            )
        )
        assert transport.deliveries == ["m1", "m1"]
        assert coordinator.read_counts().outbox_count == 0
    finally:
        runtime.allow_completions()
        assert coordinator.drain(5.0).complete is True


@pytest.mark.parametrize("failed_wait", [1, 2], ids=["handoff", "retry"])
def test_closed_completion_assertion_failure_still_releases_storage(
    tmp_path: Path, monkeypatch, failed_wait: int,
) -> None:
    wait = _wait_until
    waits = 0

    def fail_after_event(predicate, timeout=1.0, describe=None):
        nonlocal waits
        wait(predicate, timeout, describe)
        waits += 1
        if waits == failed_wait:
            raise AssertionError("injected custody assertion failure")

    monkeypatch.setattr(sys.modules[__name__], "_wait_until", fail_after_event)
    with pytest.raises(AssertionError, match="injected custody assertion failure"):
        test_closed_completion_hands_back_durable_outbox_for_new_generation_retry(tmp_path)
    assert waits == failed_wait


def test_drain_waits_for_completion_admission_or_durable_handoff(
    tmp_path: Path,
) -> None:
    events = _Events()
    runtime = _CompletionAdmissionHost(hold_overloaded=True)
    transport = _OnlineTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3",
        transport,
        events,
        actor_host=runtime,
        completion_deadline=1.0,
        completion_backoff=(0.01,),
    )
    assert coordinator.submit(SubmitMessageCommand("drain-custody", _message())) is (
        PortAdmission.ACCEPTED
    )
    # NONMONOTONIC-WAIT: a second delivery appends to the same list, making the equality false again -- list equality is not monotone
    _wait_until(lambda: transport.deliveries == ["m1"])
    report = coordinator.drain(0.05)
    assert report.complete is False
    assert report.remaining == (coordinator.handle,)
    assert coordinator.read_counts().outbox_count == 1
    assert not any(
        isinstance(item, SubmissionCompleted)
        and item.correlation_id == "drain-custody"
        for item in events.snapshot()
    )

    runtime.allow_completions()
    _wait_until(
        lambda: any(
            isinstance(item, SubmissionCompleted)
            and item.correlation_id == "drain-custody"
            for item in events.snapshot()
        )
    )
    assert coordinator.drain(1.0).complete is True


def test_completion_deadline_requires_explicit_durable_handoff(
    tmp_path: Path,
) -> None:
    events = _Events()
    runtime = _CompletionAdmissionHost(hold_overloaded=True)
    transport = _OnlineTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3",
        transport,
        events,
        actor_host=runtime,
        completion_deadline=0.02,
        completion_backoff=(0.001,),
    )
    assert coordinator.submit(SubmitMessageCommand("deadline", _message())) is (
        PortAdmission.ACCEPTED
    )
    _wait_until(
        lambda: any(
            isinstance(item, DispatchIoFailed)
            and item.correlation_id == "deadline"
            and item.code == "COMPLETION_DURABLY_HANDED_OFF"
            and item.detail == "completion-admission-deadline"
            for item in events.snapshot()
        )
    )
    assert runtime.completion_attempts > 1
    assert transport.deliveries == ["m1"]
    assert coordinator.read_counts().outbox_count == 1
    assert not any(
        isinstance(item, SubmissionCompleted)
        and item.correlation_id == "deadline"
        for item in events.snapshot()
    )
    runtime.allow_completions()
    _close(coordinator, events)


@pytest.mark.parametrize("full_mailbox", [False, True], ids=["idle", "overloaded"])
def test_durable_handoff_finishes_pending_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, full_mailbox: bool,
) -> None:
    events = _Events()
    host = _CompletionAdmissionHost(closed=True)
    transport = _BlockingTransport()
    database = tmp_path / "inbox.sqlite3"
    coordinator = DeliveryCustodyCoordinator(
        database, transport, events, actor_host=host, mailbox_capacity=1,
    )
    handler = coordinator._active_handler
    assert handler is not None
    cell = coordinator._cell
    close_started = threading.Event()
    release_close = threading.Event()
    wake_attempted = threading.Event()
    wake_admissions = []
    original_handle = handler._handle

    def hold_close(command: object) -> None:
        original_handle(command)
        if isinstance(command, CloseInboxCommand):
            assert len(handler._pending_io) == 1
            close_started.set()
            assert release_close.wait(2.0)

    def observe_wake(target: ActorCell, command: object) -> AdmissionResult | None:
        if isinstance(command, ReconcileIoHandoffs) and command.correlation_id == "deliver":
            admission = ActorCell.tell(target, command)
            wake_admissions.append(admission)
            wake_attempted.set()
            return admission
        return host._admit(target, command)

    monkeypatch.setattr(handler, "_handle", hold_close)
    host.intercept_tell(observe_wake)
    try:
        assert coordinator.submit(SubmitMessageCommand("deliver", _message(), now_ms=10)) is (
            PortAdmission.ACCEPTED
        )
        assert transport.entered.wait(1.0)
        assert coordinator.submit(CloseInboxCommand("close")) is PortAdmission.ACCEPTED
        assert close_started.wait(1.0)
        if full_mailbox:
            assert cell.tell(ReconcileIoHandoffs("earlier-handoff")) is AdmissionResult.ACCEPTED
        transport.release.set()
        assert wake_attempted.wait(1.0)
        expected = AdmissionResult.OVERLOADED if full_mailbox else AdmissionResult.ACCEPTED
        assert wake_admissions == [expected]
        release_close.set()
        _wait_until(lambda: any(isinstance(event, InboxClosed) for event in events.snapshot()))
        handoff, = (
            event for event in events.snapshot()
            if isinstance(event, DispatchIoFailed) and event.code == "COMPLETION_DURABLY_HANDED_OFF"
        )
        closed, = (event for event in events.snapshot() if isinstance(event, InboxClosed))
        assert handoff.correlation_id == "deliver" and closed.correlation_id == "close"
        assert events.snapshot().index(handoff) < events.snapshot().index(closed)
        assert coordinator.read_counts().outbox_count == 1
        assert transport.deliveries == ["m1"]
    finally:
        transport.release.set()
        release_close.set()
        assert coordinator.drain(2.0).complete


def test_pending_close_reports_timeout_after_an_actor_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _Events()
    transport = _OnlineTransport()
    database = tmp_path / "inbox.sqlite3"
    host = _actor_host()
    coordinator = DeliveryCustodyCoordinator(database, transport, events, actor_host=host)
    facade = DeliveryCustodyFacade(coordinator, database, timeout=0.3)
    handler = coordinator._active_handler
    assert handler is not None
    delivery_started = threading.Event()
    release_delivery = threading.Event()
    original_deliver = transport.deliver
    original_handle = handler._handle
    original_drain = coordinator.drain
    reports = []
    wake_admissions = []

    def refuse_reassociation(target: ActorCell, command: object) -> AdmissionResult | None:
        if isinstance(command, ReassociateIoCompletion):
            return AdmissionResult.CLOSED
        if isinstance(command, ReconcileIoHandoffs):
            admission = ActorCell.tell(target, command)
            wake_admissions.append(admission)
            return admission
        return None

    def deliver(message: InboxMessage) -> bool:
        delivery_started.set()
        assert release_delivery.wait(5.0)
        return original_deliver(message)

    def crash_after_close(command: object) -> None:
        original_handle(command)
        if isinstance(command, CloseInboxCommand):
            assert len(handler._pending_io) == 1
            assert coordinator._cell.tell(object()) is AdmissionResult.ACCEPTED

    def observe_drain(timeout: float):
        report = original_drain(timeout)
        reports.append(report)
        return report

    monkeypatch.setattr(transport, "deliver", deliver)
    monkeypatch.setattr(handler, "_handle", crash_after_close)
    monkeypatch.setattr(coordinator, "drain", observe_drain)
    host.intercept_tell(refuse_reassociation)
    try:
        assert coordinator.submit(SubmitMessageCommand("deliver", _message(), now_ms=10)) is (
            PortAdmission.ACCEPTED
        )
        assert delivery_started.wait(1.0)
        with pytest.raises(InboxAuthorityTimeout, match="inbox command timed out"):
            facade.close()
        [report] = reports
        assert not report.complete and report.remaining == (coordinator.handle,)
        assert coordinator.submit(ReceiveMessageCommand("late", _message("m2"))) is (
            PortAdmission.CLOSING
        )
        _wait_until(
            lambda: coordinator.generation == 2
            and coordinator._cell.snapshot().state is ActorState.RUNNING,
            timeout=_UNBUDGETED_RESTART_WAIT_SECONDS,
        )
    finally:
        release_delivery.set()
        assert original_drain(2.0).complete

    assert wake_admissions == [AdmissionResult.ACCEPTED]
    assert any(
        isinstance(event, DispatchIoFailed)
        and event.correlation_id == "deliver"
        and event.code == "COMPLETION_DURABLY_HANDED_OFF"
        for event in events.snapshot()
    )
    assert not any(isinstance(event, InboxClosed) for event in events.snapshot())
    assert coordinator.read_counts().outbox_count == 1
    assert transport.deliveries == ["m1"]


def test_crash_restart_reassociates_delivery_without_external_io_replay(
    tmp_path: Path,
) -> None:
    events = _Events()
    host = _actor_host()
    transport = _BlockingTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3", transport, events, actor_host=host
    )
    assert coordinator.submit(
        SubmitMessageCommand("crash-submit", _message(), now_ms=10)
    ) is PortAdmission.ACCEPTED
    assert transport.entered.wait(1.0)
    assert coordinator.read_counts().outbox_count == 1
    assert coordinator._cell.tell(object()).value == "accepted"
    # NONMONOTONIC-WAIT: the state can leave RUNNING and the generation can advance to 3 -- a supervision restart, not a monotone record
    _wait_until(
        lambda: (
            coordinator._cell.snapshot().state is ActorState.RUNNING
            and coordinator._cell.snapshot().generation == 2
        ),
        # Supervision restart, not a custody settle -- see the constant.
        timeout=_UNBUDGETED_RESTART_WAIT_SECONDS,
    )
    assert coordinator.read_counts().outbox_count == 1
    transport.release.set()
    _wait_until(
        lambda: any(
            isinstance(item, SubmissionCompleted)
            and item.correlation_id == "crash-submit"
            for item in events.snapshot()
        )
    )
    assert transport.deliveries == ["m1"]
    assert coordinator.read_counts().outbox_count == 0
    assert not any(
        isinstance(item, DispatchIoFailed)
        and item.code == "COMPLETION_DURABLY_HANDED_OFF"
        for item in events.snapshot()
    )
    _close(coordinator, events)


def test_submit_completion_reassociates_after_restart_and_records_terminal(
    tmp_path: Path,
) -> None:
    """The E2E-009/E2E-013 shape: external delivery finishes after gen2 starts."""

    events = _Events()
    host = _actor_host()
    class ReplyClient:
        def __init__(self) -> None:
            self.entered = threading.Event()
            self.release = threading.Event()
            self.deliveries: list[str] = []

        def reply_online(self, _adapter: str) -> bool:
            return True

        def deliver_reply(self, _adapter: str, delivery: object) -> bool:
            self.entered.set()
            assert self.release.wait(1.0)
            self.deliveries.append(str(getattr(delivery, "delivery_id")))
            return True

    reply_client = ReplyClient()
    transport = LarkReplyBridgeTransport(
        MemoryDeliveryTransport(),
        reply_client,
    )
    database = tmp_path / "inbox.sqlite3"
    coordinator = DeliveryCustodyCoordinator(
        database,
        transport,
        events,
        actor_host=host,
    )
    facade = DeliveryCustodyFacade(coordinator, database, timeout=1.0)
    message = replace(
        _message("lark-reply"),
        recipient="adapter:lark:e2e",
        intent="reply",
        idempotency_key="reply:om-inbound",
    )
    result: list[object] = []
    errors: list[BaseException] = []

    def submit() -> None:
        try:
            result.append(facade.submit(message, now_ms=10))
        except BaseException as error:
            errors.append(error)

    caller = threading.Thread(target=submit)
    caller.start()
    assert reply_client.entered.wait(1.0)
    assert coordinator._cell.tell(object()) is AdmissionResult.ACCEPTED
    # NONMONOTONIC-WAIT: the state can leave RUNNING and the generation can advance to 3 -- a supervision restart, not a monotone record
    _wait_until(
        lambda: (
            coordinator._cell.snapshot().state is ActorState.RUNNING
            and coordinator._cell.snapshot().generation == 2
        ),
        # Supervision restart, not a custody settle -- see the constant.
        timeout=_UNBUDGETED_RESTART_WAIT_SECONDS,
    )
    reply_client.release.set()
    caller.join(2.0)

    assert not caller.is_alive()
    assert errors == []
    assert len(result) == 1
    assert reply_client.deliveries == ["lark-reply"]
    assert coordinator.read_counts().outbox_count == 0
    (terminal,) = facade.delivery_status.for_sender(
        message.sender,
        message_id=message.message_id,
    )
    assert terminal.state.value == "fetched"
    assert terminal.reason == "ACK_RECEIVED"
    assert not any(
        isinstance(item, DispatchIoFailed)
        and item.code == "COMPLETION_DURABLY_HANDED_OFF"
        for item in events.snapshot()
    )
    _close(coordinator, events)


def test_reply_timeout_restart_retry_joins_receipt_without_duplicate_io(
    tmp_path: Path,
) -> None:
    """A caller timeout never permits a second native reply or early ACK."""

    events = _Events()
    host = _actor_host()

    class ReplyClient:
        def __init__(self) -> None:
            self.entered = threading.Event()
            self.release = threading.Event()
            self.deliveries: list[str] = []

        def reply_online(self, _adapter: str) -> bool:
            return True

        def deliver_reply(self, _adapter: str, delivery: object) -> bool:
            self.entered.set()
            assert self.release.wait(2.0)
            self.deliveries.append(str(getattr(delivery, "delivery_id")))
            return True

    client = ReplyClient()
    database = tmp_path / "inbox.sqlite3"
    coordinator = DeliveryCustodyCoordinator(
        database,
        LarkReplyBridgeTransport(MemoryDeliveryTransport(), client),
        events,
        actor_host=host,
    )
    facade = DeliveryCustodyFacade(coordinator, database)
    # The caller timeout under test is induced with a facade that gives up
    # after 50 ms -- and ONLY the induced step uses it.  A single 50 ms
    # facade for the whole test made the recovery `submit`/`ack` below run
    # on the same budget, which scheduler jitter alone exceeds under the
    # 15-minute full suite (CI #1517: InboxAuthorityTimeout on inbox:ack,
    # card 2389ace2).  Two facades over one coordinator and one database
    # observe the same state.
    impatient = DeliveryCustodyFacade(coordinator, database, timeout=0.05)
    actor = "agent:e2e:node:squire"
    original = replace(
        _message("om-inbound"),
        sender="adapter:lark:e2e",
        recipient=actor,
        intent="request",
    )
    assert facade.receive(original, now_ms=10).acknowledged is True
    reply = replace(
        _message("lark-reply"),
        sender=actor,
        recipient="adapter:lark:e2e",
        intent="reply",
        idempotency_key="reply:om-inbound",
    )
    errors: list[BaseException] = []

    def first_submit() -> None:
        try:
            impatient.submit(reply, now_ms=10)
        except BaseException as error:
            errors.append(error)

    caller = threading.Thread(target=first_submit)
    caller.start()
    assert client.entered.wait(1.0)
    assert coordinator._cell.tell(object()) is AdmissionResult.ACCEPTED
    # NONMONOTONIC-WAIT: the state can leave RUNNING and the generation can advance to 3 -- a supervision restart, not a monotone record
    _wait_until(
        lambda: (
            coordinator._cell.snapshot().state is ActorState.RUNNING
            and coordinator._cell.snapshot().generation == 2
        ),
        # Supervision restart, not a custody settle -- see the constant.
        timeout=_UNBUDGETED_RESTART_WAIT_SECONDS,
    )
    caller.join(1.0)
    assert not caller.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], InboxAuthorityTimeout)
    assert [item.message_id for item in facade.pending_messages(actor, now_ms=10)] == [
        original.message_id
    ]

    client.release.set()
    # NONMONOTONIC-WAIT: the delivery-status projection can change as new events arrive; it is not an append-only record
    _wait_until(
        lambda: bool(
            facade.delivery_status.for_sender(
                reply.sender,
                message_id=reply.message_id,
            )
        )
    )
    retried = facade.submit(reply, now_ms=10)
    assert retried.accepted is True and retried.queued is False
    assert client.deliveries == [reply.message_id]
    assert facade.ack(actor, original.message_id).acknowledged is True
    assert facade.pending_messages(actor, now_ms=10) == ()
    _close(coordinator, events)


def test_stale_dispatch_completion_does_not_mutate_claimed_outbox(
    tmp_path: Path,
) -> None:
    events = _Events()
    host = _actor_host()
    transport = _BlockingTransport()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3", transport, events, actor_host=host
    )
    assert coordinator.submit(
        SubmitMessageCommand("dispatch", _message(), now_ms=10)
    ) is PortAdmission.ACCEPTED
    assert transport.entered.wait(1.0)
    request = next(
        item for item in events.snapshot() if isinstance(item, DispatchIoRequested)
    )
    stale = DispatchIoCompleted(
        correlation_id=request.correlation_id,
        generation=request.generation,
        version=request.version + 1,
        outcomes=(
            DispatchOutcome(
                message_id="m1",
                kind=DispatchOutcomeKind.DELIVERED,
                recipient_online=True,
                direct_attempted=True,
            ),
        ),
        completed_at_ms=20,
    )
    assert coordinator._cell.tell(stale).value == "accepted"
    _wait_until(
        lambda: any(
            isinstance(item, PortCommandRejected)
            and item.code == "STALE_IO_COMPLETION"
            for item in events.snapshot()
        )
    )
    assert coordinator.read_counts().outbox_count == 1
    transport.release.set()
    _wait_until(
        lambda: any(
            isinstance(item, SubmissionCompleted)
            and item.correlation_id == "dispatch"
            for item in events.snapshot()
        )
    )
    assert coordinator.read_counts().outbox_count == 0
    _close(coordinator, events)


def test_restart_window_rejection_does_not_close_the_port(tmp_path: Path) -> None:
    """A one-for-one restart must not permanently close the ingress port.

    ``tell`` answers CLOSED for the moment the guardian is rebuilding the
    handler.  Latching ``_closing`` on that would make every supervised
    restart unrecoverable, which is exactly what D12/D13 promise it is not.
    """

    events = _Events()
    host = _actor_host()
    coordinator = DeliveryCustodyCoordinator(
        tmp_path / "inbox.sqlite3",
        MemoryDeliveryTransport(),
        events,
        actor_host=host,
    )
    attempts = {"count": 0}

    def restarting_once(_cell, _command: object) -> AdmissionResult | None:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return AdmissionResult.CLOSED
        return None

    host.intercept_tell(restarting_once)

    assert coordinator.submit(ReceiveMessageCommand("during", _message())) is (
        PortAdmission.CLOSING
    )
    assert coordinator.submit(ReceiveMessageCommand("after", _message("m2"))) is (
        PortAdmission.ACCEPTED
    )
    _close(coordinator, events)
