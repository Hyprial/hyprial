"""Inbox-writer receipts: the unacknowledged completion itself is the recovery work."""

import json
import sqlite3
from uuid import NAMESPACE_URL, uuid5

from mobe.core.domain.messaging.inbox.contracts.ports import CompleteMemberTurnsCommand


def _launch_count(db: sqlite3.Connection, scope: tuple[str, str, str]) -> int:
    return db.execute(
        """SELECT COALESCE(MAX(turn_number), 0) FROM member_turn_completions
           WHERE actor = ? AND member = ? AND launch_id = ?""",
        scope,
    ).fetchone()[0]


def _end_time(
    db: sqlite3.Connection, scope: tuple[str, str, str], report: str
) -> int | None:
    row = db.execute(
        """SELECT at_ms FROM member_turn_completions
           WHERE actor = ? AND member = ? AND launch_id = ? AND report_id = ?""",
        (*scope, report),
    ).fetchone()
    return None if row is None else row[0]


def complete(
    db: sqlite3.Connection,
    command: CompleteMemberTurnsCommand,
) -> tuple[int, int, tuple[tuple[str, int], ...]]:
    scope = (command.actor, command.member, command.launch_id)
    first = command.reports[0][0]
    with db:
        db.execute("BEGIN")
        first_ended = _end_time(db, scope, first)
        if first_ended is not None and all(
            _end_time(db, scope, report) is not None
            for report, _ in command.reports[1:]
        ):
            return first_ended, _launch_count(db, scope), ()
    with db:
        db.execute("BEGIN IMMEDIATE")
        count = _launch_count(db, scope)
        recorded = []
        for report, start in command.reports:
            key = (*scope, report)
            event_id = str(
                uuid5(
                    NAMESPACE_URL,
                    "mobe:member-turn:" + json.dumps(key, separators=(",", ":")),
                )
            )
            inserted = db.execute(
                """INSERT INTO member_turn_completions
                   (actor, member, launch_id, report_id, event_id, turn_number,
                    at_ms, started_at_ms, phase, delivery_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(actor, member, launch_id, report_id) DO NOTHING""",
                (
                    *key,
                    event_id,
                    count + 1,
                    command.at_ms,
                    start,
                    command.status,
                    command.delivery_id,
                ),
            ).rowcount
            if inserted:
                count += 1
                recorded.append((report, command.at_ms))
        ended_at = _end_time(db, scope, first)
        assert ended_at is not None
    return ended_at, count, tuple(recorded)


def acknowledge(db: sqlite3.Connection, event_id: str) -> tuple[bool, bool]:
    with db:
        changed = (
            db.execute(
                "UPDATE member_turn_completions SET acknowledged = 1 WHERE event_id = ? AND acknowledged = 0",
                (event_id,),
            ).rowcount
            == 1
        )
        exists = (
            changed
            or db.execute(
                "SELECT 1 FROM member_turn_completions WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            is not None
        )
    return exists, changed
