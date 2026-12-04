"""Lark event conversion, routing, acknowledgement, and receipt correlation.

Decision block — 0.5.5.3 bounded inline backfill (#2213 review 1344 Q1,
rule revised per R&D lead addendum after e2e-verifier 1344 follow-up):
- The live-message-triggered backfill used to call ``_reconcile_recent_ordered``
  directly on the serial inbound effect lane; one hanging history call stalled
  live injection for every chat (waiter gives up at 30s, lane stays blocked).
- ``_run_inline_backfill`` pulls history on a detached thread and waits at
  most ``DEFAULT_INLINE_BACKFILL_SECONDS`` (same order as the scheduled path's
  30s ``ordered`` wait); the SDK client pins an explicit per-request HTTP
  timeout (see outbound/sdk.py). Within the bound the sweep replays on the
  lane exactly as before (ordering preserved).
- On expiry the chat PAUSES -- the live message is never injected ahead of
  the unsettled history (that would break ``test_live_event_cannot_overtake_cold_start_backfill``).
  The triggering message is held: the caller persists it as a
  ``backfill-unavailable`` dead letter and refuses the ack (platform
  redelivery custody), and neither the observation watermark nor the
  ``backfilled_chats`` epoch mark advances. A detached finisher replays the
  eventually-returned batch on the lane via ``ordered`` and then injects the
  held messages in arrival order, tidying their hold dead letters; the chat
  resumes in order. If the fetch never returns, the finisher logs
  ``lark.backfill.async-deferred``, releases the pause, and redelivery plus
  the scheduled sweep (anchored to the reconciled point) recover the held
  bodies.
- The pause is strictly per chat: other chats keep flowing on the serial
  lane, and messages for the paused chat arriving while the fetch is
  outstanding join the same held queue instead of piling up fetch threads.
- A per-chat active set prevents thread pile-up while a fetch is outstanding.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mobe.daemon import AlarmEmitter
from mobe.core.edge.adapters.platform.lark.contracts.reply_bridge import lark_reply_adapter
from mobe.kernel import Logger
from mobe.kernel import configured_mobe_home

from mobe.core.edge.adapters.platform.lark.contracts.messages import (
    canonical_lark_message_type,
    normalize_lark_message_content,
)
from mobe.core.edge.adapters.platform.lark.contracts.wire import (
    HarnessPort,
    InboundOutcome,
    LarkApiPort,
    LarkInboundMessage,
    ReconcileReport,
    RouteDirectory,
)
from mobe.core.edge.adapters.platform.lark.inbound.inbound_runtime import LarkInboundRuntime
from mobe.core.edge.adapters.platform.lark.outbound.reactions import (
    ReactionEffectsRuntime,
)
from mobe.core.edge.adapters.platform.lark.state.store import LarkStateStore
from mobe.core.edge.adapters.platform.lark.inbound.commands import _CommandResponseMixin
from mobe.core.edge.adapters.platform.lark.inbound.delivery import _DeliveryAckMixin
from mobe.core.edge.adapters.platform.lark.inbound.pipeline import (
    DEFAULT_TRANSIENT_RETRY_BACKOFF_INITIAL_SECONDS,
    DEFAULT_TRANSIENT_RETRY_BACKOFF_MAX_SECONDS,
    DEFAULT_TRANSIENT_RETRY_BUDGET_SECONDS,
    _InboundPipelineMixin,
)
from mobe.core.edge.adapters.platform.lark.inbound.reconcile import (
    DEFAULT_DEAD_LETTER_ALERT_THRESHOLD,
    _ReconcileDeadLetterMixin,
)
from mobe.core.edge.adapters.platform.lark.runtime.health import (
    DEFAULT_RECONCILE_LOOKBACK_SECONDS,
)
OperatorNotifier = Callable[[str, str], bool]
DEFAULT_INLINE_BACKFILL_SECONDS = 25.0


@dataclass
class _InlineBackfill:
    """One chat's outstanding inline-backfill fetch and its held messages."""

    chat_id: str
    fetcher: threading.Thread | None = None
    outcome: dict[str, Any] | None = None
    now_ms: int = 0
    held: list[LarkInboundMessage] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


_PAUSED_INLINE_BACKFILL_REPORT = ReconcileReport(
    0, 0, 0, 0, 0, retryable_errors=("adapter: backfill-paused",),
)
def _channel_actor_adapter_name(channel_actor_id: str) -> str:
    """The operator-facing adapter name from either adapter URI shape.

    Three-segment ``adapter:lark:<adapter>`` via the reply-bridge parser,
    four-segment ``adapter:<owner>:<machine>:<adapter>`` via the one
    adapter-URI deconstructor; anything else stays verbatim.
    """

    bridged = lark_reply_adapter(channel_actor_id)
    if bridged is not None:
        return bridged
    from mobe.kernel import parse_adapter_uri

    parsed = parse_adapter_uri(channel_actor_id)
    return parsed[2] if parsed is not None else channel_actor_id

def _required(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"Lark event {name} must be a non-empty string")
    return value

def normalize_sdk_event(
    value: Any, *, logger: Logger | None = None
) -> LarkInboundMessage:
    """Normalize the official SDK's ``P2ImMessageReceiveV1`` model."""

    header = value.header
    event = value.event
    message = event.message
    sender = event.sender
    sender_id = sender.sender_id
    message_id = _required(message.message_id, "message.message_id")
    message_type = _required(message.message_type, "message.message_type")
    normalized = normalize_lark_message_content(
        message_type,
        _required(message.content, "message.content"),
        # The carrying message's own id, so image/file stand-ins print the
        # ``ref:<message_id>/<key>`` handle for ``mobe adapter media get``.
        message_id=message_id,
    )
    if logger is not None:
        for shape in normalized.unparsed_post_shapes:
            logger.log(
                "warn",
                "lark.post.attachment_unparsed",
                nativeMessageId=message_id,
                shape={"tags": list(shape.tags), "keys": list(shape.keys)},
            )
    text = normalized.text
    mention_names: list[str] = []
    mention_open_ids: list[str] = []
    for mention in message.mentions or ():
        name = getattr(mention, "name", None)
        key = getattr(mention, "key", None)
        if isinstance(name, str) and name:
            mention_names.append(name)
        if isinstance(key, str) and key:
            text = text.replace(key, "")
        # ``MentionEvent.id`` is a UserId object; its open_id is the identity
        # key bot-mention routing compares against the app's own bot open_id.
        identity = getattr(mention, "id", None)
        open_id = getattr(identity, "open_id", None)
        if isinstance(open_id, str) and open_id:
            mention_open_ids.append(open_id)
    sender_union_id = getattr(sender_id, "union_id", None)
    return LarkInboundMessage(
        event_id=_required(header.event_id, "header.event_id"),
        message_id=message_id,
        chat_id=_required(message.chat_id, "message.chat_id"),
        chat_type=_required(message.chat_type, "message.chat_type"),
        text=text.strip(),
        sender_id=_required(sender_id.open_id, "sender.sender_id.open_id"),
        sender_type=_required(sender.sender_type, "sender.sender_type"),
        root_id=message.root_id,
        thread_id=getattr(message, "thread_id", None),
        reply_to=message.parent_id,
        create_time=message.create_time,
        message_type=normalized.message_type,
        content_status=normalized.status,
        mentions=tuple(mention_names),
        mention_open_ids=tuple(mention_open_ids),
        sender_union_id=(
            sender_union_id
            if isinstance(sender_union_id, str) and sender_union_id
            else None
        ),
    )


class LarkAdapter(
    _InboundPipelineMixin,
    _ReconcileDeadLetterMixin,
    _DeliveryAckMixin,
    _CommandResponseMixin,
):
    def __init__(
        self,
        *,
        state: LarkStateStore,
        lark: LarkApiPort,
        reaction_lark: LarkApiPort | None = None,
        reaction_effects: ReactionEffectsRuntime | None = None,
        harness: HarnessPort,
        routes: RouteDirectory,
        channel_actor_id: str,
        logger: Logger | None = None,
        notify_operator: OperatorNotifier | None = None,
        dead_letter_alert_threshold: int = DEFAULT_DEAD_LETTER_ALERT_THRESHOLD,
        transient_retry_budget: float = DEFAULT_TRANSIENT_RETRY_BUDGET_SECONDS,
        transient_retry_backoff_initial: float = (
            DEFAULT_TRANSIENT_RETRY_BACKOFF_INITIAL_SECONDS
        ),
        transient_retry_backoff_max: float = (
            DEFAULT_TRANSIENT_RETRY_BACKOFF_MAX_SECONDS
        ),
        utcnow: Callable[[], datetime] | None = None,
        org_context_path: Path | None = None,
        inline_backfill_budget: float | None = None,
        actor_host: Any | None = None,
    ) -> None:
        if dead_letter_alert_threshold < 1:
            raise ValueError("dead-letter alert threshold must be positive")
        if transient_retry_budget < 0.0:
            raise ValueError("transient retry budget must not be negative")
        if transient_retry_backoff_initial <= 0.0:
            raise ValueError("transient retry backoff start must be positive")
        self._inline_backfill_budget = (
            DEFAULT_INLINE_BACKFILL_SECONDS
            if inline_backfill_budget is None
            else inline_backfill_budget
        )
        if self._inline_backfill_budget <= 0.0:
            raise ValueError("inline backfill budget must be positive")
        self._inline_backfill_lock = threading.Lock()
        self._inline_backfills: dict[str, _InlineBackfill] = {}
        self._state = state
        self._closing = threading.Event()
        self._backfill_epoch = 0
        self._backfilled_chats: dict[str, int] = {}
        self._lark = lark
        self._reaction_lark = reaction_lark or lark
        self._reaction_lock = threading.Lock()
        self._reaction_effects = reaction_effects
        self._harness = harness
        self._routes = routes
        self._channel_actor_id = channel_actor_id
        # The operator-facing adapter name, for guidance that names the exact
        # CLI command instead of a dead-end "pin an agent" instruction.
        self._adapter_name = _channel_actor_adapter_name(channel_actor_id)
        self._logger = logger.bind(component="adapter") if logger else None
        self._notify_operator = notify_operator
        self._dead_letter_alert_threshold = dead_letter_alert_threshold
        self._transient_retry_budget = transient_retry_budget
        self._transient_retry_backoff_initial = transient_retry_backoff_initial
        self._transient_retry_backoff_max = max(
            transient_retry_backoff_max, transient_retry_backoff_initial
        )
        self._utcnow = utcnow or (lambda: datetime.now(UTC))
        self._org_context_path = org_context_path or (
            configured_mobe_home()[0] / "org-context.md"
        )
        self._alarm = (
            AlarmEmitter(
                self._logger,
                deliver_human=self._deliver_native_alarm,
                claim=self._state.claim_alarm,
                clock_ms=lambda: int(self._utcnow().timestamp() * 1000),
            )
            if self._logger is not None
            else None
        )
        # P7: the worker entry creates one host per process; the inbound
        # runtime borrows it. Standalone/test construction without a host
        # keeps the custody's private-host fallback.
        self._inbound = LarkInboundRuntime(
            self._adapter_name,
            processor=self._process_inbound,
            actor_host=actor_host,
        )

    def _process_inbound(
        self,
        message: LarkInboundMessage,
        suppress_guidance: bool,
        frozen_recovery: bool = False,
        recovery_deadline: float | None = None,
    ) -> InboundOutcome:
        epoch = self._backfill_epoch
        needs_backfill = (
            not frozen_recovery
            and not self._state.seen_message(message.message_id)
            and self._state.pending_command_response(message.message_id) is None
            and self._backfilled_chats.get(message.chat_id) != epoch
        )
        if needs_backfill:
            if (message.chat_id in self._state.recent_chats()
                    or self._state.has_pending_inbound_chat(message.chat_id)):
                report = self._run_inline_backfill(message)
                if report.retryable_errors:
                    self._record_dead_letter(message, reason="backfill-unavailable")
                    return InboundOutcome(status="error", ack_error="backfill-unavailable")
                if not report.blocked_chats:
                    self._backfilled_chats[message.chat_id] = epoch
            else:
                self._backfilled_chats[message.chat_id] = epoch
        outcome = self._handle_inbound(
            message,
            suppress_guidance=suppress_guidance,
            frozen_recovery=frozen_recovery,
            recovery_deadline=recovery_deadline,
        )
        if (outcome.status in {"forwarded", "duplicate", "ignored"}
                and self._backfilled_chats.get(message.chat_id) == epoch):
            try:
                observed_ms = int(message.create_time or "0")
            except ValueError:
                observed_ms = 0
            if observed_ms > 0:
                self._state.observe_chat(
                    message.chat_id, min(observed_ms, int(self._utcnow().timestamp() * 1000)),
                )
        return outcome

    def begin_backfill(self) -> None:
        """Fence live admission before scheduling each reconnect sweep."""
        self._backfill_epoch += 1

    def _run_inline_backfill(self, message: LarkInboundMessage) -> ReconcileReport:
        """Bounded inline backfill for one chat ahead of its live message.

        History is pulled on a detached thread; the lane waits at most the
        inline budget. Within the budget the batch replays on the lane (full
        ordering). Past it the chat pauses instead of injecting: the
        triggering message joins the paused entry's held queue (the caller
        then dead-letters it and refuses the ack, leaving redelivery custody
        while the checkpoint stays put), and a detached finisher replays the
        eventually-returned batch and then the held messages on the lane in
        order. A chat with an outstanding fetch pauses further messages the
        same way instead of piling up fetch threads; every other chat keeps
        flowing.
        """

        chat_id = message.chat_id
        with self._inline_backfill_lock:
            entry = self._inline_backfills.get(chat_id)
            if entry is not None:
                self._hold_for_paused_chat(entry, message)
                return _PAUSED_INLINE_BACKFILL_REPORT
            entry = _InlineBackfill(chat_id=chat_id)
            self._inline_backfills[chat_id] = entry
        budget = self._inline_backfill_budget
        now_ms = int(self._utcnow().timestamp() * 1000)
        _, window_start_ms = self._history_window(
            chat_id, now_ms=now_ms,
            lookback_seconds=DEFAULT_RECONCILE_LOOKBACK_SECONDS,
        )
        entry.now_ms = now_ms
        start_time = str(window_start_ms // 1000)
        outcome: dict[str, Any] = {}
        entry.outcome = outcome

        def _fetch() -> None:
            try:
                outcome["batch"] = self._lark.list_chat_messages(
                    chat_id,
                    start_time=start_time,
                    chat_type=self._state.chat_type(chat_id),
                )
            except Exception as error:  # noqa: BLE001
                outcome["error"] = error

        fetcher = threading.Thread(
            target=_fetch, name=f"lark-inline-backfill-fetch:{chat_id}", daemon=True,
        )
        entry.fetcher = fetcher
        fetcher.start()
        fetcher.join(budget)
        if fetcher.is_alive():
            self._log_backfill(
                "lark.backfill.inline-deadline",
                chatId=chat_id, deadlineSeconds=budget, windowStartMs=window_start_ms,
            )
            self._hold_for_paused_chat(entry, message)
            self._spawn_finisher(entry)
            return _PAUSED_INLINE_BACKFILL_REPORT
        self._discard_inline_backfill(entry)
        return self._reconcile_recent_ordered(
            chat_ids=(chat_id,), now_ms=now_ms,
            fetch=self._inline_fetch_result(outcome),
        )

    def _inline_fetch_result(
        self, outcome: dict[str, Any],
    ) -> Callable[[str, str], Any]:
        def fetch(_chat_id: str, _start_time: str) -> Any:
            if "error" in outcome:
                raise outcome["error"]
            if "batch" not in outcome:
                raise RuntimeError("adapter: inline-backfill-no-result")
            return outcome["batch"]

        return fetch

    def _inline_async_replay_timeout(self) -> float:
        return max(30.0, 10.0 * self._inline_backfill_budget)

    def _hold_for_paused_chat(
        self, entry: _InlineBackfill, message: LarkInboundMessage,
    ) -> None:
        with entry.lock:
            entry.held.append(message)

    def _discard_inline_backfill(self, entry: _InlineBackfill) -> None:
        with self._inline_backfill_lock:
            if self._inline_backfills.get(entry.chat_id) is entry:
                del self._inline_backfills[entry.chat_id]

    def _spawn_finisher(self, entry: _InlineBackfill) -> None:
        threading.Thread(
            target=self._finish_paused_backfill, args=(entry,),
            name=f"lark-inline-backfill-finish:{entry.chat_id}", daemon=True,
        ).start()

    def _defer_paused_backfill(self, entry: _InlineBackfill) -> None:
        self._discard_inline_backfill(entry)
        self._log_backfill("lark.backfill.async-deferred", chatId=entry.chat_id)

    def _finish_paused_backfill(self, entry: _InlineBackfill) -> None:
        fetcher = entry.fetcher
        if fetcher is None:
            self._defer_paused_backfill(entry)
            return
        fetcher.join(self._inline_async_replay_timeout())
        if fetcher.is_alive():
            self._defer_paused_backfill(entry)
            return
        try:
            self._inbound.ordered(
                lambda: self._resume_paused_chat(entry),
                timeout=self._inline_async_replay_timeout(),
            )
        except Exception:  # noqa: BLE001 - redelivery custody covers the held bodies
            self._defer_paused_backfill(entry)

    def _resume_paused_chat(self, entry: _InlineBackfill) -> None:
        try:
            report = self._reconcile_recent_ordered(
                chat_ids=(entry.chat_id,), now_ms=entry.now_ms,
                fetch=self._inline_fetch_result(entry.outcome or {}),
            )
        finally:
            self._discard_inline_backfill(entry)
        if report.retryable_errors or report.blocked_chats:
            self._log_backfill("lark.backfill.async-deferred", chatId=entry.chat_id)
            return
        with entry.lock:
            held, entry.held = entry.held, []
        for message in held:
            outcome = self._handle_inbound(message)
            if outcome.status in {"forwarded", "duplicate", "ignored"}:
                self._state.clear_dead_letter(message.message_id)
            else:
                self._log_backfill(
                    "lark.backfill.resume-deferred",
                    chatId=entry.chat_id, messageId=message.message_id,
                    status=outcome.status,
                )
                break

    def close(self, timeout: float = 5.0) -> None:
        """Boundedly drain actor admission and its ordered effect lane."""

        self._closing.set()
        self._inbound.close(timeout)
        if self._reaction_effects is not None:
            self._reaction_effects.close(timeout)
        self._state.close()

    def __del__(self) -> None:
        # Tests and embedders historically treated LarkAdapter as a plain
        # value.  Keep that seam leak-free while explicit worker shutdown uses
        # close() for a real bounded drain.
        try:
            self.close(0.0)
        except Exception:
            pass

    def handle_sdk_event(self, event: Any) -> InboundOutcome:
        try:
            message = normalize_sdk_event(event, logger=self._logger)
        except (NameError, ImportError):
            raise
        except Exception as error:  # noqa: BLE001 - normalization boundary
            # A message we cannot parse (non-text content, missing fields)
            # would otherwise vanish without a trace; keep what we can.
            self._dead_letter_unparsed(event, error)
            return InboundOutcome(status="normalize-error", ack_error=str(error))
        return self.handle_inbound(message)


    def handle_inbound(
        self, message: LarkInboundMessage, *, suppress_guidance: bool = False
    ) -> InboundOutcome:
        canonical_type = canonical_lark_message_type(message.message_type)
        if canonical_type != message.message_type:
            # Callers of this public seam may bypass the SDK normalizer. Do
            # not permit an attacker-controlled type/body to reach outbound
            # metadata or the durable dead-letter store through that path.
            message = replace(
                message,
                message_type="unknown",
                content_status="unsupported",
                text="[Unsupported Lark message type]",
            )
        # Official SDK callbacks may run concurrently.  The inbound actor owns
        # admission and in-flight event/message deduplication; blocking REST,
        # SQLite and daemon IPC execute on its bounded effect pool.
        return self._inbound.process(
            message,
            suppress_guidance=suppress_guidance,
        )


    #: message sent by an app arrives with the app's *bot* open_id, so it is
    #: recorded as the bot presence, not the app itself.
    _SENDER_IDENTITY_KINDS = {"user": "user", "app": "bot"}

    def _observe_sender_identity(self, message: LarkInboundMessage) -> None:
        """Passively record who was seen sending, without names.

        Identity collection is bookkeeping on the side of the inbound path:
        it must never fail a message, so every error is swallowed.  Events
        carry no sender display name; the name arrives later via
        ``identities sync`` or a member-change event and merges into the
        same row.
        """

        kind = self._SENDER_IDENTITY_KINDS.get(message.sender_type)
        if kind is None or not message.sender_id or message.sender_id == "unknown":
            return
        try:
            self._state.observe_identity(
                kind,
                message.sender_id,
                union_id=message.sender_union_id,
                source=f"event-sender:{message.chat_id}",
            )
        except (NameError, ImportError):
            raise
        except Exception:  # noqa: BLE001 - bookkeeping must never break inbound
            pass

    _CHAT_KINDS = {"p2p": "dm", "group": "group"}

    def _chat_kind(self, message: LarkInboundMessage) -> str | None:
        """The generic chat kind; another Lark chat type is not guessed."""

        return self._CHAT_KINDS.get(message.chat_type)

    def _platform_sender(self, message: LarkInboundMessage) -> dict[str, Any] | None:
        """The platform facts about who sent this, for the agent to read.

        ``from`` on the harness message is this adapter, the address a reply
        goes back through; this block names the platform account behind it.
        The display name is whatever this adapter's own observation table
        holds for that account, possibly nothing: an IM sender is simply the
        person who owns the account, and no lookup judges who that is.
        """

        kind = self._SENDER_IDENTITY_KINDS.get(message.sender_type)
        if kind is None or not message.sender_id or message.sender_id == "unknown":
            return None
        try:
            row = self._state.identity(kind, message.sender_id)
        except (NameError, ImportError):
            raise
        except Exception:  # noqa: BLE001 - a display name must never break inbound
            row = None
        return {
            "kind": kind,
            "platformId": message.sender_id,
            "displayName": row.display_name if row is not None else None,
        }

    def handle_member_change_event(self, event: Any) -> None:
        """Record identities from a chat member added/deleted event.

        These events carry name + open_id pairs bound together by the
        platform, so they are the one passive source that can attach display
        names safely.  A deletion still refreshes the identity (the person
        exists; only the membership changed).  Fires only when the app's
        platform-side event subscription includes the im.chat.member.user.*
        events; registration alone does not subscribe.  Never raises.
        """

        try:
            body = getattr(event, "event", None)
            chat_id = getattr(body, "chat_id", None)
            users = getattr(body, "users", None) or ()
            source = (
                f"member-event:{chat_id}"
                if isinstance(chat_id, str) and chat_id
                else "member-event:unknown"
            )
            for user in users:
                identity = getattr(user, "user_id", None)
                open_id = getattr(identity, "open_id", None)
                if not isinstance(open_id, str) or not open_id:
                    continue
                name = getattr(user, "name", None)
                union_id = getattr(identity, "union_id", None)
                self._state.observe_identity(
                    "user",
                    open_id,
                    display_name=(
                        name if isinstance(name, str) and name else None
                    ),
                    union_id=(
                        union_id
                        if isinstance(union_id, str) and union_id
                        else None
                    ),
                    source=source,
                )
        except (NameError, ImportError):
            raise
        except Exception:  # noqa: BLE001 - bookkeeping must never break the stream
            pass
