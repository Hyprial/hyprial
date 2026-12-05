"""Member completion authority survives process replacement without publishing twice."""

from contextlib import closing, contextmanager
import sqlite3

import pytest

from mobe.core.domain.messaging.inbox import (
    DeliveryCustodyCoordinator,
    DeliveryCustodyFacade,
    MemoryDeliveryTransport,
)
from mobe.core.domain.messaging.inbox.actor.errors import InboxAuthorityUnavailable
from mobe.core.domain.messaging.inbox.actor.internal import member_turns
from tests.daemon.inbox.authority.full_writer.support import (
    _actor_host,
    _Events,
    _message,
)


@contextmanager
def opened(database, events=None):
    coordinator = DeliveryCustodyCoordinator(
        database,
        MemoryDeliveryTransport(),
        events or _Events(),
        actor_host=_actor_host(),
    )
    try:
        yield DeliveryCustodyFacade(coordinator, database)
    finally:
        assert coordinator.drain(5).complete


def complete(facade, ids=("r1",), *, actor="a", member="m", launch="l", at=20):
    return facade.complete_member_turns(
        actor,
        member,
        launch,
        ids,
        status="completed",
        at_ms=at,
        starts={"r1": 10},
        delivery_id="d",
    )


def test_migrates_existing_inbox_keeps_receipts_and_ack_across_reconstruction(tmp_path):
    database = tmp_path / "inbox.sqlite3"
    with opened(database) as first:
        assert first.submit(_message("existing"), defer_direct=True).queued
    with closing(sqlite3.connect(database)) as old:
        old.execute("DROP TABLE IF EXISTS member_turn_completions")
        old.execute("DROP TABLE IF EXISTS reply_reminder_receipts")
    with opened(database) as active:
        assert active.outbox_item("existing").message.message_id == "existing"
        assert active.pending_member_turns() == []
        result = complete(active, ("r1", "r2", "r1"))
        assert result == {"ok": True, "turnCount": 2, "endedAtMs": 20}
        one, two = active.pending_member_turns()
        assert one == {
            "seq": 1,
            "eventId": one["eventId"],
            "actor": "a",
            "member": "m",
            "launchId": "l",
            "reportId": "r1",
            "phase": "completed",
            "atMs": 20,
            "startedAtMs": 10,
            "deliveryId": "d",
        }
        assert two["eventId"] != one["eventId"] and two["startedAtMs"] is None
        version = active.version
        assert complete(active, ("r2", "r2"), at=99) == result
        assert active.version == version and active.pending_member_turns() == [one, two]
        assert active.ack_member_turn(one["eventId"])
    with opened(database) as recovered:
        assert recovered.pending_member_turns() == [two]
        assert recovered.ack_member_turn(one["eventId"])
        assert not recovered.ack_member_turn("unknown")
        wire, added = recovered.complete_member_turns(
            "a",
            "m",
            "l",
            ("r1", "r3"),
            status="failed",
            at_ms=70,
            starts={},
            delivery_id="d2",
            with_recorded=True,
        )
        assert (wire, added) == (
            {"ok": True, "turnCount": 3, "endedAtMs": 20},
            {"r3": 70},
        )
        assert recovered.member_completed_start_times(
            "a", "m", "l", ("r1", "r2", "r3", "r4")
        ) == {
            "r1": 10,
            "r2": 20,
            "r3": 70,
        }
        assert recovered.pending_member_turns()[0] == two
        assert recovered.pending_member_turns()[1]["phase"] == "failed"


def test_scope_and_stable_identity_are_unambiguous_across_databases(tmp_path):
    scopes = [
        ("a:m", "x", "l"),
        ("a", "m:x", "l"),
        ("a", "m:x", "l2"),
        ("a2", "m:x", "l"),
        ("a", "m2", "l"),
    ]

    def events(path, order):
        with opened(path) as facade:
            for actor, member, launch in order:
                assert (
                    complete(facade, actor=actor, member=member, launch=launch)[
                        "turnCount"
                    ]
                    == 1
                )
            return {
                (r["actor"], r["member"], r["launchId"]): r["eventId"]
                for r in facade.pending_member_turns()
            }

    first = events(tmp_path / "one.sqlite3", scopes)
    assert len(set(first.values())) == len(scopes)
    assert events(tmp_path / "two.sqlite3", reversed(scopes)) == first


def test_full_replay_works_on_query_only_actor_connection(tmp_path, monkeypatch):
    with opened(tmp_path / "inbox.sqlite3") as facade:
        complete(facade, ("r1",))
        complete(facade, ("r2", "r3"), at=30)
        original = member_turns.complete

        def read_only(db, command):
            db.execute("PRAGMA query_only = ON")
            try:
                return original(db, command)
            finally:
                db.execute("PRAGMA query_only = OFF")

        monkeypatch.setattr(member_turns, "complete", read_only)
        assert complete(facade, ("r2", "r1", "r2"), at=40) == {
            "ok": True,
            "turnCount": 3,
            "endedAtMs": 30,
        }


def test_receipt_and_work_are_committed_before_actor_publication(tmp_path):
    database = tmp_path / "inbox.sqlite3"
    snapshots = []

    class Observe(_Events):
        def publish(self, event):
            if type(event).__name__ == "MemberTurnsCompleted":
                snapshots.append(facade.pending_member_turns())
            super().publish(event)

    with opened(database, Observe()) as facade:
        complete(facade, ("r1", "r2"))
        assert [[r["reportId"] for r in items] for items in snapshots] == [["r1", "r2"]]


def test_failed_batch_leaves_no_partial_completion_or_pending_work(tmp_path):
    database = tmp_path / "inbox.sqlite3"
    with opened(database) as facade:
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TRIGGER reject_second BEFORE INSERT ON member_turn_completions
                       WHEN NEW.report_id = 'r2' BEGIN SELECT RAISE(ABORT, 'forced rollback'); END""")
        with pytest.raises(InboxAuthorityUnavailable):
            complete(facade, ("r1", "r2"))
        assert facade.pending_member_turns() == []
        assert facade.member_completed_start_times("a", "m", "l", ("r1", "r2")) == {}


def test_reminder_write_failure_does_not_pin_the_event(tmp_path):
    database = tmp_path / "inbox.sqlite3"
    notice = _message("group", intent="system")
    with opened(database) as facade:
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TRIGGER reject_notice BEFORE INSERT ON system_notices
                       BEGIN SELECT RAISE(ABORT, 'forced rollback'); END""")
        with pytest.raises(InboxAuthorityUnavailable):
            facade.complete_reply_reminder("event-one", notice)
        assert not facade.system_notices(notice.recipient)
    with closing(sqlite3.connect(database)) as db:
        db.execute("DROP TRIGGER reject_notice")
    with opened(database) as facade:
        assert facade.complete_reply_reminder("event-one", notice)
        assert [n.message_id for n in facade.system_notices(notice.recipient)] == [
            "group"
        ]


def test_reminder_noop_and_drained_notice_remain_settled_after_restart(tmp_path):
    database = tmp_path / "inbox.sqlite3"
    notice = _message("group", intent="system")
    with opened(database) as facade:
        assert facade.complete_reply_reminder("event-one", notice)
        assert facade.complete_reply_reminder("event-noop", None)
        assert [
            n.message_id for n in facade.drain_system_notices(notice.recipient)
        ] == ["group"]
    with opened(database) as facade:
        assert facade.complete_reply_reminder("event-one", notice)
        assert facade.complete_reply_reminder("event-noop", notice)
        assert not facade.system_notices(notice.recipient)
        assert facade.complete_reply_reminder("event-new", notice)
        assert [n.message_id for n in facade.system_notices(notice.recipient)] == [
            "group"
        ]
