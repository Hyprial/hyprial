from __future__ import annotations
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4
from mobe.daemon import Alarm, AlarmResult
from mobe.kernel import PortAdmission
from mobe.core.domain.messaging.inbox.actor.coordinator  import DeliveryCustodyCoordinator
from mobe.core.domain.messaging.inbox.actor.errors  import InboxAuthorityTimeout
from mobe.core.domain.messaging.inbox.correlation import CorrelatedReply, CorrelatedRequest
from mobe.core.domain.messaging.inbox.contracts.api  import (
    AckResult,
    FailureResult,
    HarnessFailureAttempt,
    HarnessFailureSettlement,
    InboxMessage,
    InboxPruneItem,
    OutboxItem,
    OutboxPruneItem,
    ReceiveResult,
    SubmissionResult,
)
from mobe.core.domain.messaging.inbox.contracts.origin import (
    OriginClaim,
    OriginClaimResult,
    OriginClaimant,
)
from mobe.core.domain.messaging.inbox.contracts.ports  import (
    AcceptCustodyCommand,
    AdmittedDispatchableCommand,
    AdmittedPendingCommand,
    AlarmCompleted,
    BatchSnapshotCommand,
    BatchSnapshotCompleted,
    AcknowledgeCompleted,
    AcknowledgeMessageCommand,
    BoolMutationCompleted,
    ClaimOriginCommand,
    CloseInboxCommand,
    AckMemberTurnCommand,
    CompleteMemberTurnsCommand,
    CompleteReplyReminderCommand,
    MemberTurnsCompleted,
    DismissSystemNoticeCommand,
    DrainSystemNoticesCommand,
    EmitAlarmCommand,
    FailMessageCommand,
    FailureMutationCompleted,
    HarnessFailureSettled,
    FetchPendingCommand,
    GrantBodyReleaseCommand,
    InboxClosed,
    InboxPruneCompleted,
    MessagesMutationCompleted,
    OriginClaimCompleted,
    OutboxPruneCompleted,
    PruneInboxCommand,
    PruneOutboxCommand,
    ReceiveCompleted,
    ReceiveMessageCommand,
    ReceiveProgressCommand,
    ReceiveSystemNoticeCommand,
    RefreshHoldCommand,
    ReleaseOriginClaimsCommand,
    RetireOutboxReceiptCommand,
    RetryCustodyCommand,
    RetryDueCommand,
    RetryIoCompleted,
    SettleHarnessFailureCommand,
    SubmissionBatchCompleted,
    SubmissionCompleted,
    SubmissionProjection,
    SubmitMessageCommand,
    SubmitProgressCommand,
    WakeOutboxRecipientCommand,
)
from mobe.core.domain.messaging.inbox.tracking.progress  import ProgressEvent
from mobe.core.domain.messaging.inbox.links.pull  import DeliveryStatus
from mobe.core.domain.messaging.inbox.service.state  import ConsumptionState
from mobe.core.domain.messaging.inbox.history import (
    ConversationGroup,
    conversation_groups as _conversation_groups,
)
from mobe.core.domain.messaging.inbox.authority.read import (
    InboxReadProjection,
    _REPLY_COMPLETION_HANDOFF_GRACE_SECONDS,
)
from mobe.core.domain.messaging.inbox.authority.status import DeliveryStatusProjection
from mobe.core.domain.messaging.inbox.authority.emitter import ActorAlarmEmitter
from mobe.core.domain.messaging.inbox.authority.errors import InboxSubmissionOutcomeUnknown
from mobe.core.domain.messaging.inbox.envelope.columns import stored_message
from mobe.core.domain.messaging.inbox.envelope.rules import message_class_of
from mobe.core.domain.messaging.delivery import (
    BodyGrant,
    DeliveryBodies,
    InteractionPage,
    InteractionRow,
    grant_subject,
)

"""Full inbox mutation authority facade and read-only projection seam."""
DELIVERY_CUSTODY_CALL_TIMEOUT_SECONDS = 2.0
class DeliveryCustodyFacade:
    """Compatibility/system-edge API; every mutation is an actor command."""

    def __init__(
        self,
        coordinator: DeliveryCustodyCoordinator,
        database: Path,
        *,
        timeout: float = DELIVERY_CUSTODY_CALL_TIMEOUT_SECONDS,
    ) -> None:
        self._coordinator = coordinator
        self._database = Path(database)
        self._reads = InboxReadProjection(database)
        self._timeout = timeout
        self.delivery_status = DeliveryStatusProjection(self._reads)
        self.alarm_emitter = ActorAlarmEmitter(self)
        self.bodies = DeliveryBodies(decode=stored_message, class_of=message_class_of)

    @property
    def generation(self) -> int:
        return self._coordinator.generation

    @property
    def version(self) -> int:
        return self._coordinator.version

    def wait_for_version(self, version: int, timeout: float) -> int:
        """Block until any committed inbox change, or ``timeout``; no I/O."""

        return self._coordinator.wait_for_version(version, timeout)

    def _correlation(self, operation: str) -> str:
        return f"inbox:{operation}:{uuid4().hex}"

    def _call(self, command: object, expected: type[object]) -> object:
        return self._coordinator.call(  # type: ignore[arg-type]
            command,  # type: ignore[arg-type]
            expected,
            timeout=self._timeout,
        )

    def complete_member_turns(
        self, actor: str, member: str, launch_id: str, report_ids, *, status: str,
        at_ms: int, starts: dict[str, int], delivery_id: str, with_recorded: bool = False,
    ):
        reports = tuple((report, starts.get(report)) for report in dict.fromkeys(report_ids))
        if not reports or status not in {"completed", "failed"}:
            raise ValueError("member completion requires reports and a terminal status")
        event = self._call(CompleteMemberTurnsCommand(
            self._correlation("member-turns"), actor, member, launch_id, reports, status, at_ms, delivery_id,
        ), MemberTurnsCompleted)
        assert isinstance(event, MemberTurnsCompleted)
        wire = {"ok": True, "endedAtMs": event.ended_at_ms, "turnCount": event.turn_count}
        return (wire, dict(event.recorded)) if with_recorded else wire

    def pending_member_turns(self) -> list[dict[str, object]]:
        return self._reads.pending_member_turns()

    def member_completed_start_times(self, actor, member, launch_id, report_ids) -> dict[str, int]:
        return self._reads.member_completed_start_times(actor, member, launch_id, tuple(report_ids))

    def ack_member_turn(self, event_id: str) -> bool:
        return self._bool(AckMemberTurnCommand(self._correlation("ack-member-turn"), event_id))

    def complete_reply_reminder(self, event_id: str, notice: InboxMessage | None) -> bool:
        return self._bool(CompleteReplyReminderCommand(self._correlation("reply-reminder"), event_id, notice))

    @staticmethod
    def _submission(value: SubmissionProjection) -> SubmissionResult:
        return SubmissionResult(
            value.message_id,
            value.accepted,
            queued=value.queued,
            code=value.code,
            custody_mailbox=value.custody_mailbox,
        )

    def submit(
        self,
        message: InboxMessage,
        *,
        now_ms: int | None = None,
        defer_direct: bool = False,
        correlation_id: str | None = None,
    ) -> SubmissionResult:
        # Correlated reply messages retain the same message id across public
        # message.reply retries.  Use it as the durable command identity so a
        # caller timeout or actor-generation change rejoins the existing
        # receipt rather than launching the native reply again.
        correlation = correlation_id
        if (
            correlation is None
            and message.intent == "reply"
            and isinstance(message.idempotency_key, str)
            and message.idempotency_key.startswith("reply:")
        ):
            correlation = f"inbox:reply-submit:{message.message_id}"
        correlation = correlation or self._correlation("submit")
        try:
            event = self._call(
                SubmitMessageCommand(
                    correlation,
                    message,
                    now_ms,
                    defer_direct,
                ),
                SubmissionCompleted,
            )
        except InboxAuthorityTimeout as error:
            if not correlation.startswith("inbox:reply-submit:"):
                # call() raises this only after successful mailbox admission.
                # Receipt publication can lag a committed result; use that
                # exact durable receipt before classifying the result unknown.
                try:
                    settled = self._reads.submission_result(
                        correlation, message.message_id
                    )
                except (sqlite3.Error, OSError):
                    settled = None
                if settled is not None:
                    return settled
                raise InboxSubmissionOutcomeUnknown(message, correlation) from error
            # The transport timeout is unchanged.  A reply may already have
            # succeeded while its actor completion is crossing the mailbox;
            # join only that same durable receipt for a small handoff grace.
            # Never resubmit the command or repeat external I/O.
            deadline = (
                time.monotonic() + _REPLY_COMPLETION_HANDOFF_GRACE_SECONDS
            )
            while True:
                settled = self._reads.submission_result(
                    correlation,
                    message.message_id,
                )
                if settled is not None:
                    return settled
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.01, remaining))
        assert isinstance(event, SubmissionCompleted)
        return self._submission(event.result)

    def receive(
        self,
        message: InboxMessage,
        *,
        now_ms: int | None = None,
    ) -> ReceiveResult:
        event = self._call(
            ReceiveMessageCommand(self._correlation("receive"), message, now_ms),
            ReceiveCompleted,
        )
        assert isinstance(event, ReceiveCompleted)
        return event.result

    def admit_ingress(
        self,
        command: ReceiveMessageCommand | AcceptCustodyCommand
        | ReceiveSystemNoticeCommand | ReceiveProgressCommand
        | RetireOutboxReceiptCommand,
    ) -> PortAdmission:
        """Admit immutable RX input without waiting for commit on the RX lane.

        Admission never signs a receipt. The sender retains durable custody
        until the existing receipt query observes the writer's committed row.
        Overload/closing is returned explicitly so the adapter can report it.
        """
        if not isinstance(command, (
            ReceiveMessageCommand, AcceptCustodyCommand, ReceiveSystemNoticeCommand,
            ReceiveProgressCommand, RetireOutboxReceiptCommand,
        )):
            raise TypeError("unsupported inbox ingress command")
        return self._coordinator.submit(command)

    def ack(self, recipient: str, message_id: str) -> AckResult:
        event = self._call(
            AcknowledgeMessageCommand(
                self._correlation("ack"), recipient, message_id
            ),
            AcknowledgeCompleted,
        )
        assert isinstance(event, AcknowledgeCompleted)
        return event.result

    def refresh_hold(self, message_id: str, *, now_ms: int | None = None) -> bool:
        return self._bool(
            RefreshHoldCommand(
                self._correlation("refresh-hold"), message_id, now_ms
            )
        )

    def fail(self, recipient: str, message_id: str, detail: str) -> FailureResult:
        event = self._call(
            FailMessageCommand(
                self._correlation("fail"), recipient, message_id, detail
            ),
            FailureMutationCompleted,
        )
        assert isinstance(event, FailureMutationCompleted)
        return event.result

    def settle_harness_failure(
        self,
        recipient: str,
        message_id: str,
        failure_code: str,
        *,
        permanent: bool,
        max_attempts: int,
        backoff_ms: tuple[int, ...],
        now_ms: int | None = None,
    ) -> HarnessFailureSettlement:
        event = self._call(
            SettleHarnessFailureCommand(
                self._correlation("settle-harness-failure"),
                recipient,
                message_id,
                failure_code,
                permanent,
                max_attempts,
                backoff_ms,
                now_ms,
            ),
            HarnessFailureSettled,
        )
        assert isinstance(event, HarnessFailureSettled)
        return event.result

    def harness_failure_settlement(
        self, message_id: str
    ) -> HarnessFailureSettlement | None:
        return self._reads.harness_failure_settlement(message_id)

    def harness_failure_attempts(
        self, message_id: str
    ) -> tuple[HarnessFailureAttempt, ...]:
        return self._reads.harness_failure_attempts(message_id)

    def harness_failure_original(self, message_id: str) -> InboxMessage | None:
        return self._reads.harness_failure_original(message_id)

    def harness_failure_route(self, message_id: str) -> InboxMessage | None:
        return self._reads.harness_failure_route(message_id)

    def terminal_failure_settlements(
        self, *, since_ms: int
    ) -> tuple[HarnessFailureSettlement, ...]:
        return self._reads.terminal_failure_settlements(since_ms=since_ms)

    def accept_custody(
        self,
        message: InboxMessage,
        *,
        mailbox_node: str,
        now_ms: int | None = None,
    ) -> AckResult:
        event = self._call(
            AcceptCustodyCommand(
                self._correlation("accept-custody"),
                message,
                mailbox_node,
                now_ms,
            ),
            AcknowledgeCompleted,
        )
        assert isinstance(event, AcknowledgeCompleted)
        return event.result

    def retry_due(self, *, now_ms: int | None = None) -> list[SubmissionResult]:
        now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        event = self._call(
            RetryDueCommand(
                self._correlation("retry"), self.generation, self.version, now
            ),
            RetryIoCompleted,
        )
        assert isinstance(event, RetryIoCompleted)
        results = [self._submission(item) for item in event.results]
        results.extend(self.retry_custody_due(now_ms=now))
        return results

    def wake_outbox_recipient(
        self, recipient: str, *, now_ms: int | None = None
    ) -> bool:
        now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        return self._bool(
            WakeOutboxRecipientCommand(
                self._correlation("wake-outbox-recipient"), recipient, now
            )
        )

    def retry_custody_due(
        self, *, now_ms: int | None = None
    ) -> list[SubmissionResult]:
        now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        event = self._call(
            RetryCustodyCommand(
                self._correlation("retry-custody"),
                self.generation,
                self.version,
                now,
            ),
            SubmissionBatchCompleted,
        )
        assert isinstance(event, SubmissionBatchCompleted)
        return [self._submission(item) for item in event.results]


    def retire_outbox_receipt(
        self,
        sender: str,
        message_id: str,
        *,
        now_ms: int | None = None,
    ) -> bool:
        return self._bool(
            RetireOutboxReceiptCommand(
                self._correlation("retire-receipt"), sender, message_id, now_ms
            )
        )

    def receive_system_notice(
        self, notice: InboxMessage, *, allow_replay: bool = False
    ) -> bool:
        return self._bool(
            ReceiveSystemNoticeCommand(
                self._correlation("receive-notice"), notice, allow_replay
            )
        )

    def drain_system_notices(self, recipient: str) -> tuple[InboxMessage, ...]:
        return self._messages(
            DrainSystemNoticesCommand(
                self._correlation("drain-notices"), recipient
            )
        )

    def dismiss_system_notice(
        self, message_id: str, *, recipient: str | None = None
    ) -> bool:
        return self._bool(
            DismissSystemNoticeCommand(
                self._correlation("dismiss-notice"), message_id, recipient
            )
        )

    def batch_snapshot(
        self,
        recipient: str,
        *,
        keys: tuple[str, ...],
        now_ms: int | None = None,
        cursor: object | None = None,
        after: object | None = None,
        after_digest: str | None = None,
        include_notices: bool = True,
        only: tuple[str, ...] | None = None,
        mark_fetched: bool = True,
        origin_claim: OriginClaimant | None = None,
    ) -> object:
        """One frozen batch selection, admitted on the inbox actor thread."""

        event = self._call(
            BatchSnapshotCommand(
                self._correlation("batch-snapshot"),
                recipient,
                tuple(keys),
                now_ms,
                cursor,
                after,
                after_digest,
                include_notices,
                only,
                mark_fetched,
                origin_claim,
            ),
            BatchSnapshotCompleted,
        )
        assert isinstance(event, BatchSnapshotCompleted)
        return event.selection

    def batch_cursor_key(self) -> bytes:
        """The persistent cursor-MAC key for this installation's inbox."""

        from mobe.core.domain.messaging.inbox.batch.cursor import cursor_key

        return cursor_key(self._database, "")

    def submit_progress_event(self, event: ProgressEvent, *, recipient: str) -> bool:
        return self._bool(
            SubmitProgressCommand(
                self._correlation("submit-progress"), event, recipient
            )
        )

    def receive_progress_event(self, message: InboxMessage) -> bool:
        return self._bool(
            ReceiveProgressCommand(
                self._correlation("receive-progress"), message
            )
        )

    def emit_alarm(
        self,
        alarm: Alarm,
        *,
        terminal: bool = True,
        throttle: bool = True,
    ) -> AlarmResult:
        event = self._call(
            EmitAlarmCommand(
                self._correlation("emit-alarm"),
                alarm,
                terminal,
                throttle,
            ),
            AlarmCompleted,
        )
        assert isinstance(event, AlarmCompleted)
        return event.result

    def fetch_pending(
        self,
        recipient: str,
        *,
        now_ms: int | None = None,
        only: frozenset[str] | None = None,
        completed_turn: bool = False,
        origin_claim: OriginClaimant | None = None,
    ) -> tuple[InboxMessage, ...]:
        return self._messages(
            FetchPendingCommand(
                self._correlation("fetch"),
                recipient,
                now_ms,
                tuple(sorted(only)) if only is not None else None,
                completed_turn,
                origin_claim,
            )
        )

    def admitted_pending(
        self,
        recipient: str,
        *,
        now_ms: int | None = None,
        exclude: frozenset[str] = frozenset(),
    ) -> tuple[InboxMessage, ...]:
        return self._messages(
            AdmittedPendingCommand(
                self._correlation("admitted-pending"),
                recipient,
                now_ms,
                tuple(sorted(exclude)),
            )
        )

    def admitted_dispatchable(
        self,
        recipient: str,
        *,
        now_ms: int | None = None,
        exclude: frozenset[str] = frozenset(),
        origin_claim: OriginClaimant | None = None,
    ) -> tuple[InboxMessage, ...]:
        return self._messages(
            AdmittedDispatchableCommand(
                self._correlation("admitted-dispatchable"),
                recipient,
                now_ms,
                tuple(sorted(exclude)),
                origin_claim,
            )
        )

    def claim_origin(
        self,
        recipient: str,
        message_ids: tuple[str, ...],
        claimant: OriginClaimant,
        *,
        now_ms: int | None = None,
    ) -> OriginClaimResult:
        """Atomically admit and claim scalar origin rows on the inbox actor."""

        event = self._call(
            ClaimOriginCommand(
                self._correlation("claim-origin"),
                recipient,
                tuple(message_ids),
                claimant,
                now_ms,
            ),
            OriginClaimCompleted,
        )
        assert isinstance(event, OriginClaimCompleted)
        return event.result

    def release_origin_claims(
        self,
        message_ids: tuple[str, ...],
        *,
        owner_actor: str,
        claim_seq: int,
    ) -> bool:
        """CAS-release headless origin claims matching ``(owner_actor, claim_seq)``."""

        return self._bool(
            ReleaseOriginClaimsCommand(
                self._correlation("release-origin-claims"),
                tuple(message_ids),
                owner_actor,
                claim_seq,
            )
        )

    def read_origin_claims(self) -> dict[str, OriginClaim]:
        """Inspect active in-memory origin claims held by the coordinator."""

        return self._coordinator.read_origin_claims()

    def prune_inbox(
        self, *, now_ms: int | None = None
    ) -> tuple[InboxPruneItem, ...]:
        now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        event = self._call(
            PruneInboxCommand(
                self._correlation("prune-inbox"),
                self.generation,
                self.version,
                now,
            ),
            InboxPruneCompleted,
        )
        assert isinstance(event, InboxPruneCompleted)
        return event.items

    def prune_outbox(
        self,
        *,
        undeliverable: Callable[[str], bool],
        unresolvable: Callable[[str], bool] | None = None,
        now_ms: int | None = None,
        dry_run: bool = False,
    ) -> tuple[OutboxPruneItem, ...]:
        now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        recipients = {item.message.recipient for item in self._reads.outbox_items()}
        dead = tuple(sorted(recipient for recipient in recipients if undeliverable(recipient)))
        missing = tuple(
            sorted(
                recipient
                for recipient in recipients
                if unresolvable is not None and unresolvable(recipient)
            )
        )
        event = self._call(
            PruneOutboxCommand(
                self._correlation("prune-outbox"),
                self.generation,
                self.version,
                now,
                dead,
                missing,
                dry_run,
            ),
            OutboxPruneCompleted,
        )
        assert isinstance(event, OutboxPruneCompleted)
        return event.items

    def shutdown(self) -> None:
        """Wait for the close reply, then give custody its own bounded drain."""

        try:
            event = self._call(
                CloseInboxCommand(self._correlation("close")),
                InboxClosed,
            )
        except InboxAuthorityTimeout:
            self._coordinator.drain(self._timeout)
            raise
        assert isinstance(event, InboxClosed)
        report = self._coordinator.drain(self._timeout)
        if not report.complete:
            raise RuntimeError("inbox custody did not drain before its deadline")

    def close(self) -> None:
        """Context-manager compatibility; production composition uses shutdown."""

        self.shutdown()

    def __enter__(self) -> DeliveryCustodyFacade:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _bool(self, command: object) -> bool:
        event = self._call(command, BoolMutationCompleted)
        assert isinstance(event, BoolMutationCompleted)
        return event.result

    def _messages(self, command: object) -> tuple[InboxMessage, ...]:
        event = self._call(command, MessagesMutationCompleted)
        assert isinstance(event, MessagesMutationCompleted)
        return event.messages

    def consumption_state(self, message_id: str) -> ConsumptionState:
        return self._reads.consumption_state(message_id)

    def pending_all(self) -> tuple[InboxMessage, ...]:
        return self._reads.pending_all()

    def next(self, recipient: str) -> InboxMessage | None:
        return self._reads.next(recipient)

    def pending_messages(
        self,
        recipient: str,
        *,
        now_ms: int | None = None,
    ) -> tuple[InboxMessage, ...]:
        return self._reads.pending_messages(recipient, now_ms=now_ms)

    def dispatchable_messages(
        self, recipient: str, *, now_ms: int | None = None
    ) -> tuple[InboxMessage, ...]:
        return self._reads.dispatchable_messages(recipient, now_ms=now_ms)

    def fetched_between(
        self,
        recipient: str,
        *,
        since_ms: int,
        until_ms: int,
        since_inclusive: bool,
    ) -> tuple[str, ...]:
        """Read-only injection window; same semantics as the inbox service."""

        return self._reads.fetched_between(
            recipient,
            since_ms=since_ms,
            until_ms=until_ms,
            since_inclusive=since_inclusive,
        )

    def system_notice_counts(self, node_id: str) -> dict[str, int]:
        return self._reads.system_notice_counts(node_id)

    def system_notices(self, recipient: str) -> tuple[InboxMessage, ...]:
        return self._reads.system_notices(recipient)

    def list_progress_events(
        self, recipient: str, *, delivery_id: str | None = None
    ) -> tuple[InboxMessage, ...]:
        return self._reads.list_progress_events(recipient, delivery_id=delivery_id)

    def workflow_replies(self, recipient: str, conversation_id: str) -> tuple[InboxMessage, ...]:
        return self._reads.workflow_replies(recipient, conversation_id)

    def correlated_request(self, **selectors: str) -> CorrelatedRequest | None:
        return self._reads.correlated_request(**selectors)

    def correlated_reply(self, **selectors: str) -> CorrelatedReply | None:
        return self._reads.correlated_reply(**selectors)

    def conversation_messages(
        self,
        participant: str,
        conversation_id: str,
        *,
        after: tuple[int, str] | None = None,
        before: tuple[int, str] | None = None,
        limit: int = 50,
        newest_first: bool = False,
    ) -> tuple[InboxMessage, ...]:
        return self._reads.conversation_messages(
            participant,
            conversation_id,
            after=after,
            before=before,
            limit=limit,
            newest_first=newest_first,
            hydrate=self.bodies.history_hydrator(),
        )

    def conversation_groups(self, participant: str) -> tuple[ConversationGroup, ...]:
        """The participant's conversational groups (``inbox.history``)."""

        return self._reads.read(
            lambda connection: _conversation_groups(connection, participant=participant)
        )

    def bind_body_retention(self, **binding: object) -> None:
        """Bind ``resolver=`` (a ``BodyResolver``) and/or ``retention_ms=``."""

        self.bodies.bind_body_retention(**binding)  # type: ignore[arg-type]

    def grant_body_release(self, grant: BodyGrant, *, now_ms: int | None = None) -> bool:
        """Release one recorded body for the retention sweep (actor command)."""

        subject = (
            grant_subject(self.interaction_row_at(grant.source, grant.position))
            if self.bodies.needs_subject(grant)
            else None
        )
        event = self._call(
            GrantBodyReleaseCommand(
                self._correlation("grant-body-release"),
                grant,
                self.bodies.retention_ms(grant, subject),
                now_ms,
            ),
            BoolMutationCompleted,
        )
        assert isinstance(event, BoolMutationCompleted)
        return event.result

    def interaction_rows_after(
        self, source: str, after: int, *, limit: int = 64
    ) -> InteractionPage:
        return self._reads.read(
            lambda connection: self.bodies.interaction_rows_after(
                connection, source, after, limit=limit
            )
        )

    def interaction_row_at(self, source: str, position: int) -> InteractionRow | None:
        return self._reads.read(
            lambda connection: self.bodies.interaction_row_at(
                connection, source, position
            )
        )

    def retained_body(self, message_id: str) -> InboxMessage | None:
        """The retained inbox row with its original body, or None."""

        return self._reads.read(  # type: ignore[return-value]
            lambda connection: self.bodies.retained_body(connection, message_id)
        )

    def outbox_item(self, message_id: str) -> OutboxItem:
        return self._reads.outbox_item(message_id)

    def outbox_items(self) -> tuple[OutboxItem, ...]:
        return self._reads.outbox_items()

    def outbox_recipient_page(
        self, *, after: str | None = None, limit: int = 64
    ) -> tuple[str, ...]:
        return self._reads.outbox_recipient_page(after=after, limit=limit)

    def outbox_count(self) -> int:
        return self._reads.outbox_count()

    def next_retry_due_ms(self) -> int | None:
        return self._reads.next_retry_due_ms(
            exclude_message_ids=self._coordinator.read_claimed_message_ids()
        )

    def reply_submission_result(self, message_id: str) -> SubmissionResult | None:
        """Read the durable receipt for one deterministic reply message."""

        return self._reads.submission_result(
            f"inbox:reply-submit:{message_id}",
            message_id,
        )

    def custody_count(self) -> int:
        return self._reads.custody_count()

    def outbox_item_for_message(self, message_id: str) -> OutboxItem | None:
        return self._reads.outbox_item_for_message(message_id)

    def submission_result_for_message(self, message_id: str) -> SubmissionResult | None:
        """The latest durable submit receipt for one message id, or None."""

        return self._reads.submission_result_by_message(message_id)

    def lookup_send(self, **selectors: str) -> dict[str, str]:
        return self._reads.lookup_send(**selectors)

    def key_lookup_send(self, **selectors: str) -> dict[str, str]:
        return self._reads.key_lookup_send(**selectors)

    def dlq_count(self) -> int:
        return self._reads.dlq_count()

    def pending_count(self, recipient: str) -> int:
        return self._reads.pending_count(recipient)

    def inbound_awaiting_injection(
        self, recipient: str, candidate_ids: frozenset[str]
    ) -> int:
        """Read-only: alive inbox rows still held out of the context (B6)."""

        return self._reads.held_unfetched_count(recipient, candidate_ids)

    def has_pending_work(self, recipient: str) -> bool:
        """Cache-only actor projection; never opens SQLite on its caller."""

        return self._coordinator.has_pending_work(recipient)

    def pending_recipient_counts(self) -> tuple[tuple[str, int], ...]:
        return self._reads.pending_recipient_counts()

    def pending_recipient_stats(self) -> tuple[tuple[str, int, int], ...]:
        return self._reads.pending_recipient_stats()

    def unfetched_recipient_stats(self) -> tuple[tuple[str, int, int], ...]:
        return self._reads.unfetched_recipient_stats()

    def has_fetched(self, message_id: str) -> bool:
        return self._reads.has_fetched(message_id)

    def is_acknowledged(self, message_id: str) -> bool:
        return self._reads.is_acknowledged(message_id)

    def has_received(self, message_id: str) -> bool:
        return self._reads.has_received(message_id)

    def has_custody(self, message_id: str) -> bool:
        return self._reads.has_custody(message_id)

    def held_expiry_ms(self, message_id: str) -> int | None:
        return self._reads.held_expiry_ms(message_id)

    def delivery_status_records(
        self, sender: str, *, message_id: str | None = None, limit: int = 500
    ) -> tuple[DeliveryStatus, ...]:
        return self._reads.delivery_status_records(
            sender, message_id=message_id, limit=limit
        )

    def delivery_status_for_recipient(
        self, recipient: str, message_id: str
    ) -> DeliveryStatus | None:
        return self._reads.delivery_status_for_recipient(recipient, message_id)
