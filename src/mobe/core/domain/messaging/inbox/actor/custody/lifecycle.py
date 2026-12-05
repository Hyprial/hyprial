from __future__ import annotations
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from mobe.kernel import PortCommandRejected
from mobe.core.domain.messaging.inbox.service.synchronization import _observe_committed_changes
from mobe.core.domain.messaging.inbox.contracts.api  import (
    InboxMessage,
    ReceiveResult,
)
from mobe.core.domain.messaging.inbox.contracts.ports  import (
    AcceptCustodyCommand,
    AckMemberTurnCommand,
    CompleteMemberTurnsCommand,
    CompleteReplyReminderCommand,
    MemberTurnsCompleted,
    AcknowledgeCompleted,
    AcknowledgeMessageCommand,
    AdmittedDispatchableCommand,
    AdmittedPendingCommand,
    BatchSnapshotCommand,
    BatchSnapshotCompleted,
    ClaimOriginCommand,
    CloseInboxCommand,
    DismissSystemNoticeCommand,
    DrainSystemNoticesCommand,
    EmitAlarmCommand,
    FailMessageCommand,
    FailureMutationCompleted,
    HarnessFailureSettled,
    FetchPendingCommand,
    GrantBodyReleaseCommand,
    InboxClosed,
    InboxEventSink,
    InboxPruneCompleted,
    OriginClaimCompleted,
    OutboxPruneCompleted,
    PruneOutboxCommand,
    PruneInboxCommand,
    ReceiveCompleted,
    ReceiveMessageCommand,
    ReceiveProgressCommand,
    ReceiveSystemNoticeCommand,
    RefreshHoldCommand,
    ReleaseOriginClaimsCommand,
    RetireOutboxReceiptCommand,
    RetryCustodyCommand,
    RetryDueCommand,
    SettleHarnessFailureCommand,
    SubmitMessageCommand,
    SubmitProgressCommand,
    WakeOutboxRecipientCommand,
)
from mobe.core.domain.messaging.inbox.tracking.progress  import PROGRESS_INTENT
from mobe.core.domain.messaging.inbox.service.policy  import (
    OFFLINE_RECHECK_INTERVAL_MS,
    RetryPolicy,
    online_retry_next_attempt_ms,
)
from mobe.core.domain.messaging.inbox.service.delivery.notices  import _bare_sender

from ..events import (
    CompletionReceiptState,
    DeliveryCustodyEvent,
    DispatchIoCompleted,
    DispatchIoFailed,
    ReassociateIoCompletion,
    ReconcileIoHandoffs,
)
from ..internal import (
    OriginCustody,
    _ActorOwnedInboxService,
    _CompletionReceipts,
    _DurableCompletionHandoffs,
    _PendingDispatch,
    _ProjectionState,
)
from ..internal import member_turns
from ..worker import DeliveryIoWorker

class DeliveryCustodyLifecycleMixin:
    """One actor generation owning every durable delivery mutation it accepts."""
    def __init__(
        self,
        database: Path,
        event_sink: InboxEventSink,
        projection: _ProjectionState,
        io_worker: DeliveryIoWorker,
        handoffs: _DurableCompletionHandoffs,
        receipts: _CompletionReceipts,
        *,
        generation: int,
        retry_policy: RetryPolicy | None = None,
        max_inbox_items: int = 10_000,
        max_custody_bytes: int = 1 << 30,
        node_id: str = "local",
        service_options: dict[str, object] | None = None,
        origin_claims: OriginCustody | None = None,
    ) -> None:
        self._events = event_sink
        self._projection = projection
        self._io_worker = io_worker
        self._handoffs = handoffs
        self._receipts = receipts
        self._origin_claims = (
            origin_claims if origin_claims is not None else OriginCustody()
        )
        self._generation = generation
        self._version = projection.version
        self._pending_io: dict[str, _PendingDispatch] = {}
        self._pending_close: CloseInboxCommand | None = None
        self._refresh_claimed_projection()
        self._service = _ActorOwnedInboxService(
            database,
            failure_sink=self._request_alarm,
            retry_policy=retry_policy,
            max_inbox_items=max_inbox_items,
            max_custody_bytes=max_custody_bytes,
            node_id=node_id,
            service_options=service_options,
        )
        self._create_submission_receipts()
        member_turns.initialize(self._service._db)
        self._refresh_projection()
    def __call__(self, command: object) -> None:
        try:
            self._handle(command)
            if self._pending_close is not None and not self._pending_io:
                command = self._pending_close
                self._pending_close = None
                self._close(command)
        except BaseException:
            # A failed runtime generation is never called again.  Release its
            # SQLite descriptors before guardian supervision constructs the
            # replacement, while preserving any transaction that committed
            # before the external-I/O exception.
            try:
                self._events.publish(
                    PortCommandRejected(
                        correlation_id=command.correlation_id,
                        domain="inbox",
                        generation=self._generation,
                        version=self._version,
                        code="DELIVERY_COMMAND_FAILED",
                        detail="delivery command failed before completion",
                    )
                )
            except Exception:
                pass
            finally:
                self._service.close()
            raise
    def _handle(self, command: object) -> None:
        self._reconcile_handoffs()
        if isinstance(command, SubmitMessageCommand):
            self._stage_submit(command)
            return
        if isinstance(command, ReceiveMessageCommand):
            if command.message.intent == PROGRESS_INTENT:
                accepted = self._service.receive_progress_event(command.message)
                result = ReceiveResult(
                    message_id=command.message.message_id,
                    accepted=accepted,
                    acknowledged=accepted,
                )
            elif _bare_sender(command.message.sender):
                result = ReceiveResult(
                    message_id=command.message.message_id,
                    accepted=False,
                    acknowledged=False,
                    code="SENDER_NOT_CANONICAL",
                )
            else:
                result = self._service.receive(command.message, now_ms=command.now_ms)
                if result.accepted:
                    self._origin_claims.forget_origin(command.message.message_id)
                self._stage_pending_link_notices()
            version = self._committed_version()
            self._publish(
                ReceiveCompleted(
                    correlation_id=command.correlation_id,
                    generation=self._generation,
                    version=version,
                    result=result,
                )
            )
            return
        if isinstance(command, AcknowledgeMessageCommand):
            result = self._service.ack(command.recipient, command.message_id)
            if result.acknowledged:
                self._origin_claims.forget_origin(command.message_id)
            version = self._committed_version()
            self._publish(
                AcknowledgeCompleted(
                    correlation_id=command.correlation_id,
                    generation=self._generation,
                    version=version,
                    result=result,
                )
            )
            return
        if isinstance(command, RetryDueCommand):
            if not self._current_fence(command.generation, command.version):
                self._reject_stale(command.correlation_id)
                return
            self._claim_retry(command)
            return
        if isinstance(command, WakeOutboxRecipientCommand):
            retained = self._retain_inflight_wake(command.recipient, command.now_ms)
            advanced = self._service.wake_outbox_recipient(
                command.recipient, now_ms=command.now_ms,
            )
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "wake_outbox_recipient",
                advanced or retained,
            )
            return
        if isinstance(command, PruneInboxCommand):
            if not self._current_fence(command.generation, command.version):
                self._reject_stale(command.correlation_id)
                return
            with self._publishing_commits():
                items, notices = self._service._prune_inbox_state(command.now_ms)
                for item in items:
                    self._origin_claims.forget_origin(item.message_id)
                self._stage_expired_sender_notices(command.correlation_id, notices)
            self._publish(
                InboxPruneCompleted(
                    correlation_id=command.correlation_id,
                    generation=self._generation,
                    version=self._version,
                    items=items,
                )
            )
            return
        if isinstance(command, RefreshHoldCommand):
            refreshed = self._service.refresh_hold(
                command.message_id, now_ms=command.now_ms,
            )
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "refresh_hold",
                refreshed,
            )
            return
        if isinstance(command, FailMessageCommand):
            try:
                result = self._service.fail(
                    command.recipient,
                    command.message_id,
                    command.detail,
                )
            except KeyError:
                self._publish_missing(command.correlation_id, command.message_id)
                return
            self._origin_claims.forget_origin(command.message_id)
            version = self._committed_version()
            self._publish(
                FailureMutationCompleted(
                    command.correlation_id,
                    self._generation,
                    version,
                    result,
                )
            )
            return
        if isinstance(command, SettleHarnessFailureCommand):
            try:
                result = self._service.settle_harness_failure(
                    command.recipient,
                    command.message_id,
                    command.failure_code,
                    permanent=command.permanent,
                    max_attempts=command.max_attempts,
                    backoff_ms=command.backoff_ms,
                    now_ms=command.now_ms,
                )
            except KeyError:
                self._publish_missing(command.correlation_id, command.message_id)
                return
            if result.terminal:
                self._origin_claims.forget_origin(command.message_id)
            version = self._committed_version()
            self._publish(
                HarnessFailureSettled(
                    command.correlation_id,
                    self._generation,
                    version,
                    result,
                )
            )
            return
        if isinstance(command, AcceptCustodyCommand):
            result = self._service.accept_custody(
                command.message,
                mailbox_node=command.mailbox_node,
                now_ms=command.now_ms,
            )
            version = self._committed_version()
            self._publish(
                AcknowledgeCompleted(
                    command.correlation_id,
                    self._generation,
                    version,
                    result,
                )
            )
            return
        if isinstance(command, RetryCustodyCommand):
            if not self._current_fence(command.generation, command.version):
                self._reject_stale(command.correlation_id)
                return
            self._claim_custody_retry(command)
            return
        if isinstance(command, RetireOutboxReceiptCommand):
            retired = self._service.retire_outbox_receipt(
                command.sender, command.message_id, now_ms=command.now_ms,
            )
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "retire_outbox_receipt",
                retired,
            )
            return
        if isinstance(command, CompleteMemberTurnsCommand):
            ended, count, added = member_turns.complete(self._service._db, command)
            version = self._committed_version() if added else self._version
            self._publish(MemberTurnsCompleted(
                command.correlation_id, self._generation, version, ended, count, added,
            ))
            return
        if isinstance(command, AckMemberTurnCommand):
            exists, changed = member_turns.acknowledge(self._service._db, command.event_id)
            if changed:
                self._committed_version()
            self._publish_bool(command.correlation_id, "ack_member_turn", exists)
            return
        if isinstance(command, CompleteReplyReminderCommand):
            with self._service._db as db:
                inserted = db.execute(
                    "INSERT INTO reply_reminder_receipts(event_id) VALUES (?) ON CONFLICT DO NOTHING",
                    (command.event_id,),
                ).rowcount
                if inserted and command.notice is not None:
                    self._service._persist_system_notice_locked(command.notice, allow_replay=True)
            if inserted:
                self._committed_version()
            self._publish_bool(command.correlation_id, "complete_reply_reminder", True)
            return
        if isinstance(command, ReceiveSystemNoticeCommand):
            received = self._service.receive_system_notice(
                command.notice, allow_replay=command.allow_replay,
            )
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "receive_system_notice",
                received,
            )
            return
        if isinstance(command, DrainSystemNoticesCommand):
            with self._publishing_commits():
                notices = self._service.drain_system_notices(command.recipient)
            self._publish_messages(
                command.correlation_id,
                "drain_system_notices",
                notices,
            )
            return
        if isinstance(command, DismissSystemNoticeCommand):
            dismissed = self._service.dismiss_system_notice(
                command.message_id, recipient=command.recipient,
            )
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "dismiss_system_notice",
                dismissed,
            )
            return
        if isinstance(command, BatchSnapshotCommand):
            captured_seq: list[int | None] = [None]
            claim_filter = None
            if command.origin_claim is not None:
                claimant = command.origin_claim

                def _batch_claim_filter(
                    messages: tuple[InboxMessage, ...],
                ) -> tuple[InboxMessage, ...]:
                    claimed = self._origin_claims.claim_origins(
                        tuple(m.message_id for m in messages),
                        claimant,
                    )
                    captured_seq[0] = claimed.claim_seq
                    allowed = frozenset(claimed.claimed_ids)
                    return tuple(m for m in messages if m.message_id in allowed)

                claim_filter = _batch_claim_filter
            with self._publishing_commits():
                selection = self._service.batch_snapshot(
                    command.recipient,
                    keys=command.keys,
                    now_ms=command.now_ms,
                    cursor=command.cursor,  # type: ignore[arg-type]
                    after=command.after,  # type: ignore[arg-type]
                    after_digest=command.after_digest,
                    include_notices=command.include_notices,
                    only=command.only,
                    mark_fetched=command.mark_fetched,
                    claim_filter=claim_filter,
                )
            if captured_seq[0] is not None:
                selection = replace(selection, origin_claim_seq=captured_seq[0])
            self._publish(
                BatchSnapshotCompleted(
                    command.correlation_id,
                    self._generation,
                    self._version,
                    selection,
                )
            )
            return
        if isinstance(command, SubmitProgressCommand):
            self._submit_progress(command)
            return
        if isinstance(command, ReceiveProgressCommand):
            received = self._service.receive_progress_event(command.message)
            self._committed_version()
            self._publish_bool(
                command.correlation_id,
                "receive_progress_event",
                received,
            )
            return
        if isinstance(command, AdmittedPendingCommand):
            self._publish_messages(
                command.correlation_id,
                "admitted_pending",
                self._service.admitted_pending(
                    command.recipient,
                    now_ms=command.now_ms,
                    exclude=frozenset(command.exclude),
                ),
            )
            return
        if isinstance(command, AdmittedDispatchableCommand):
            dispatch_filter = None
            if command.origin_claim is not None:
                claimant = command.origin_claim

                def _dispatch_claim_filter(
                    messages: tuple[InboxMessage, ...],
                ) -> tuple[InboxMessage, ...]:
                    allowed = frozenset(
                        self._origin_claims.filter_unheld_origins(
                            tuple(m.message_id for m in messages),
                            claimant,
                        )
                    )
                    return tuple(m for m in messages if m.message_id in allowed)

                dispatch_filter = _dispatch_claim_filter
            self._publish_messages(
                command.correlation_id,
                "admitted_dispatchable",
                self._service.admitted_dispatchable(
                    command.recipient,
                    now_ms=command.now_ms,
                    exclude=frozenset(command.exclude),
                    claim_filter=dispatch_filter,
                ),
            )
            return
        if isinstance(command, ClaimOriginCommand):
            now = self._service._now_ms() if command.now_ms is None else command.now_ms
            wanted = frozenset(command.message_ids)
            dispatchable = tuple(
                m
                for m in self._service.dispatchable_messages(
                    command.recipient, now_ms=now
                )
                if m.message_id in wanted
            )
            admitted = self._service._admit_dispatch(dispatchable, now, frozenset())
            claim_result = self._origin_claims.claim_origins(
                tuple(m.message_id for m in admitted),
                command.claimant,
            )
            self._publish(
                OriginClaimCompleted(
                    correlation_id=command.correlation_id,
                    generation=self._generation,
                    version=self._version,
                    result=claim_result,
                )
            )
            return
        if isinstance(command, ReleaseOriginClaimsCommand):
            released = self._origin_claims.release_headless_claims(
                command.message_ids,
                owner_actor=command.owner_actor,
                claim_seq=command.claim_seq,
            )
            self._publish_bool(
                command.correlation_id,
                "release_origin_claims",
                released,
            )
            return
        if isinstance(command, FetchPendingCommand):
            fetch_filter = None
            if command.origin_claim is not None:
                claimant = command.origin_claim

                def _fetch_claim_filter(
                    messages: tuple[InboxMessage, ...],
                ) -> tuple[InboxMessage, ...]:
                    claimed = self._origin_claims.claim_origins(
                        tuple(m.message_id for m in messages),
                        claimant,
                    )
                    allowed = frozenset(claimed.claimed_ids)
                    return tuple(m for m in messages if m.message_id in allowed)

                fetch_filter = _fetch_claim_filter
            with self._publishing_commits():
                messages = self._service.fetch_pending_admitted(
                    command.recipient,
                    now_ms=command.now_ms,
                    only=(
                        frozenset(command.only)
                        if command.only is not None
                        else None
                    ),
                    completed_turn=command.completed_turn,
                    claim_filter=fetch_filter,
                )
            self._publish_messages(
                command.correlation_id,
                "fetch_pending",
                messages,
            )
            return
        if isinstance(command, PruneOutboxCommand):
            if not self._current_fence(command.generation, command.version):
                self._reject_stale(command.correlation_id)
                return
            items = tuple(
                self._service.prune_outbox(
                    undeliverable=lambda recipient: (
                        recipient in command.undeliverable_recipients
                    ),
                    unresolvable=lambda recipient: (
                        recipient in command.unresolvable_recipients
                    ),
                    now_ms=command.now_ms,
                    dry_run=command.dry_run,
                )
            )
            version = self._committed_version()
            self._publish(
                OutboxPruneCompleted(
                    command.correlation_id,
                    self._generation,
                    version,
                    items,
                )
            )
            return
        if isinstance(command, EmitAlarmCommand):
            self._emit_explicit_alarm(command)
            return
        if isinstance(command, ReassociateIoCompletion):
            if self._receipts.is_settled(command.completion.receipt_token):
                return
            settled = self._reassociate_io_completion(command)
            self._acknowledge_completion(
                command.completion,
                CompletionReceiptState.SETTLED
                if settled
                else CompletionReceiptState.RETRY,
            )
            return
        if isinstance(command, DispatchIoCompleted):
            if self._receipts.is_settled(command.receipt_token):
                return
            settled = self._complete_dispatch(command)
            self._acknowledge_completion(
                command,
                CompletionReceiptState.SETTLED
                if settled
                else CompletionReceiptState.RETRY,
            )
            return
        if isinstance(command, DispatchIoFailed):
            if self._receipts.is_settled(command.receipt_token):
                return
            settled = self._fail_dispatch(command)
            self._acknowledge_completion(
                command,
                CompletionReceiptState.SETTLED
                if settled
                else CompletionReceiptState.RETRY,
            )
            return
        if isinstance(command, GrantBodyReleaseCommand):
            granted = self._service.grant_body_release(
                command.grant,
                retention_ms=command.retention_ms,
                now_ms=command.now_ms,
            )
            self._publish_bool(command.correlation_id, "grant_body_release", granted)
            return
        if isinstance(command, CloseInboxCommand):
            self._pending_close = command
            return
        if isinstance(command, ReconcileIoHandoffs):
            return
        raise TypeError(f"unsupported delivery command: {type(command).__name__}")

    def _close(self, command: CloseInboxCommand) -> None:
        self.close_storage()
        self._version += 1
        self._projection.advance_closed(self._version)
        self._publish(
            InboxClosed(
                correlation_id=command.correlation_id,
                generation=self._generation,
                version=self._version,
            )
        )

    @staticmethod
    def _stable_reply_correlation(message: InboxMessage) -> str | None:
        """The durable command identity of a correlated reply submit.

        Mirrors ``DeliveryCustodyFacade.submit``: a public ``message.reply``
        retry reuses the deterministic reply message id, so its receipt row
        is keyed by this correlation regardless of which caller submitted it.
        """

        if (
            message.intent == "reply"
            and isinstance(message.idempotency_key, str)
            and message.idempotency_key.startswith("reply:")
        ):
            return f"inbox:reply-submit:{message.message_id}"
        return None
    def _defer_outbox_locked(
        self,
        message: InboxMessage,
        now_ms: int,
        *,
        count_attempt: bool,
    ) -> None:
        if count_attempt:
            row = self._service._db.execute(
                "SELECT attempts, expires_at_ms FROM outbox WHERE message_id = ?",
                (message.message_id,),
            ).fetchone()
            if row is None:
                return
            attempts = int(row["attempts"]) + 1
            expires_at_ms = int(row["expires_at_ms"])
            next_attempt_ms = online_retry_next_attempt_ms(
                message_id=message.message_id,
                attempts=attempts,
                now_ms=now_ms,
                expires_at_ms=expires_at_ms,
            )
            self._service._db.execute(
                """UPDATE outbox
                      SET attempts = ?, next_attempt_ms = MIN(expires_at_ms, ?),
                          last_error = ?
                    WHERE message_id = ?""",
                (
                    attempts,
                    next_attempt_ms,
                    "ack not received",
                    message.message_id,
                ),
            )
            self._service._alarm._safe_log(
                "warn",
                "outbox.retry_scheduled",
                messageId=message.message_id,
                recipient=message.recipient,
                sender=message.sender,
                attempts=attempts,
                nextAttemptMs=next_attempt_ms,
                reason="ack not received",
            )
            return
        row = self._service._db.execute(
            "SELECT expires_at_ms, last_error FROM outbox WHERE message_id = ?",
            (message.message_id,),
        ).fetchone()
        if row is None:
            return
        next_attempt_ms = min(
            int(row["expires_at_ms"]), now_ms + OFFLINE_RECHECK_INTERVAL_MS
        )
        first_hold = row["last_error"] != "recipient offline"
        self._service._db.execute(
            """UPDATE outbox
                  SET next_attempt_ms = ?,
                      last_error = ?
                WHERE message_id = ?""",
            (next_attempt_ms, "recipient offline", message.message_id),
        )
        if first_hold:
            self._service._alarm._safe_log(
                "info",
                "outbox.offline_hold",
                messageId=message.message_id,
                recipient=message.recipient,
                sender=message.sender,
                recheckMs=OFFLINE_RECHECK_INTERVAL_MS,
                nextAttemptMs=next_attempt_ms,
            )
    def _reject_correlation(self, correlation_id: str) -> None:
        self._publish(
            PortCommandRejected(
                correlation_id=correlation_id,
                domain="inbox",
                generation=self._generation,
                version=self._version,
                code="CORRELATION_IN_FLIGHT",
                detail="correlation already owns an active dispatch claim",
            )
        )
    def _reconcile_handoffs(self) -> None:
        for correlation_id in self._handoffs.consume_all():
            self._pending_io.pop(correlation_id, None)
        self._refresh_claimed_projection()

    def _refresh_claimed_projection(self) -> None:
        self._projection.replace_claimed(
            frozenset(
                item.message.message_id
                for pending in self._pending_io.values()
                for item in pending.request.items
            )
        )
    def _current_fence(self, generation: int, version: int) -> bool:
        return generation == self._generation and version == self._version
    def _reject_stale(self, correlation_id: str) -> None:
        self._publish(
            PortCommandRejected(
                correlation_id=correlation_id,
                domain="inbox",
                generation=self._generation,
                version=self._version,
                code="STALE_COMMAND",
                detail="delivery command generation/version fence is stale",
            )
        )
    @contextmanager
    def _publishing_commits(self) -> Iterator[None]:
        """Publish committed facts even when a later operation phase fails."""

        with _observe_committed_changes(self._service) as changes:
            try:
                yield
            finally:
                if changes.changed:
                    self._committed_version()

    def _committed_version(self) -> int:
        self._version += 1
        self._refresh_projection()
        return self._version
    def _refresh_projection(self) -> None:
        self._projection.replace(
            version=self._version,
            outbox_count=self._service.outbox_count(),
            custody_count=self._service.custody_count(),
            pending=self._service.pending_all(),
            pending_work=self._service.pending_work_recipients(),
        )
    def _publish(self, event: DeliveryCustodyEvent) -> None:
        self._events.publish(event)
    def close_storage(self) -> None:
        """Release this generation's SQLite resources."""

        self._service.close()
