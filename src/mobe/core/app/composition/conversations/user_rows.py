"""Acknowledge rows addressed to ``user:<owner>`` once they are recorded (UA2).

Decision notes (UA2, 2026-11-18):

- A message to the owner is queued to this node's user agent like any
  other message, and the conversation record is its durable copy: the GUI
  reads the record, nothing reads the queue row.  Once the recorder has
  written and read back a row intact, this observer acknowledges it through
  the sanctioned ``message.ack`` request as the owner, so the row is not
  left to expire into dead-letter with a fail-loud alarm after the hold TTL.
- Only rows recorded intact are acknowledged.  A row the recorder skipped,
  could not record, or recorded as a placeholder (S2: refused or too large,
  body kept in the queue) stays pending, and the normal TTL alarm applies.
- UA2b item 3: except a placeholder (or redacted body) of a message whose
  owner push went out in this process (``local_target.hold_unpushed_placeholder``): the
  owner already has the text from the push, so the row is acknowledged
  and its sender is never told it expired unread.  The placeholder still
  releases no body (S2): acknowledging consumes the queued row, it grants
  nothing.  An unpushed placeholder (a reply, or a push with nothing
  configured) keeps its body queued for the operator until the TTL; one
  whose push goes out later is acknowledged then (``note_user_pushed``).
- The legacy recipient requires this node's user agent. Stable uid rows use
  the serving account's pinned identity and require an intact recorded body.
- An ack that is refused or raises is raised to the recorder, which keeps
  the row and hands it back on later passes while it is still awaited
  (UA2b item 5), so one failed ack is retried instead of being left to the
  TTL.  A daemon still restoring refuses ``message.ack`` the same way.
- UA2b item 6: replay remains open while the owner's legacy agent is restoring.
  Pending uid rows can be acknowledged during that interval.
"""

from __future__ import annotations

from typing import Any

from mobe.core.domain.messaging.delivery.ports import SOURCE_INBOX, InteractionRow
from mobe.core.domain.cells.user_agent.local_target import (
    bind_local_user_target,
    hold_unpushed_placeholder,
)
from mobe.kernel import canonical_user_uri, is_user_id_segment

__all__ = ["UserRowConsumer"]


class UserRowConsumer:
    """Recorder observer that acknowledges recorded rows to ``user:<owner>``."""

    def __init__(self, app: Any) -> None:
        self._app = app

    def _principal(self) -> str | None:
        app = self._app
        owner = getattr(app, "owner", None)
        if not owner or not bind_local_user_target(app):
            return None
        return canonical_user_uri(owner)

    def awaiting(self) -> tuple[frozenset[str], bool]:
        if not self._app.owner:
            return frozenset(), True
        legacy = self._principal()
        uid = self._app._bound_inbox_uid()
        principals = {legacy, canonical_user_uri(uid) if uid else None} - {None}
        return frozenset(
            message.message_id for principal in principals
            for message in self._app._inbox.pending_messages(principal)
        ), legacy is not None

    def recorded(self, row: InteractionRow, *, intact: bool) -> None:
        message = row.message
        principal = message.recipient
        if row.source != SOURCE_INBOX or not principal.startswith("user:"):
            return
        subject = principal.removeprefix("user:")
        if is_user_id_segment(subject):
            if subject != self._app._bound_inbox_uid() or not intact:
                return
        elif principal != self._principal() or (
            not intact and not hold_unpushed_placeholder(self._app, message.message_id)
        ):
            return
        result = self._app.handle(
            "message.ack",
            {"from": principal, "messageId": message.message_id},
            _trusted_message_origin="daemon",
        )
        acknowledged = isinstance(result, dict) and bool(result.get("acknowledged"))
        self._app._log(
            "info" if acknowledged else "warn",
            "conversations",
            "conversation.user_row_acknowledged",
            messageId=message.message_id,
            acknowledged=acknowledged,
        )
        if not acknowledged:
            raise RuntimeError(f"message.ack did not acknowledge {message.message_id}")
