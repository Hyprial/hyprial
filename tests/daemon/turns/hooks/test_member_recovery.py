"""Delivery of committed member turn receipts through the registered hooks."""

from contextlib import contextmanager
import json
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from mobe.core.app.application import DaemonApplication
from mobe.core.app.application.wiring.reply_reminder_hooks import (
    wire_reply_reminder_hooks,
)
from mobe.core.app.biz_hooks.recap import RecapHookConsumer
from mobe.core.app.daemon_wiring import daemon_dependencies
from mobe.core.app.hooks import DaemonHookService
from tests.daemon.harnesses.interactive.member_channel.inbox_support import (
    open_member_inbox,
)
from mobe.core.runtime.harness.turn_delivery import InboxTurnHookInvoker
from mobe.kernel import HookBus
from tests.support.runtime._owned_applications import close_application


ACTOR = "agent:owner:node:worker"
HANDLER = "agent:owner:node:handler"
CALLBACK = "agent:owner:node:_turn-hooks"


def row(event_id):
    return dict(
        actor=ACTOR,
        member="author",
        launchId="launch",
        reportId="report-" + event_id,
        eventId=event_id,
        atMs=150,
        startedAtMs=100,
        phase="completed",
        deliveryId="d-1",
    )


class Pending:
    def __init__(self, *ids):
        self.rows = {key: row(key) for key in ids}
        for seq, work in enumerate(self.rows.values(), 1):
            work["seq"] = seq

    def pending_member_turns(self):
        return tuple(self.rows.values())

    def ack_member_turn(self, event_id):
        del self.rows[event_id]
        return True


@contextmanager
def service(tmp_path, actor_host, pending, consumer, notify, remind):
    config = tmp_path / "hooks.json"
    config.write_text(
        json.dumps(
            {
                "schemaVersion": 2,
                "hooks": [
                    {"events": ["turn.completed"], "consumer": "recap"},
                    {"events": ["turn.completed"], "handler": HANDLER},
                ],
            }
        )
    )
    bus = HookBus(actor_host=actor_host)
    try:
        hooks = DaemonHookService(
            bus=bus,
            config_path_for_agent=lambda actor: (
                config if actor == ACTOR else tmp_path / "missing.json"
            ),
            consumers={"recap": consumer},
            handler_notifier=notify,
            member_turn_inbox=pending,
        )
        wire_reply_reminder_hooks(
            inbox=pending,
            node_id="node",
            clock_ms=lambda: 150,
            consumer_factory=lambda _: SimpleNamespace(observe=remind),
            daemon_hooks=hooks,
        )
        yield hooks
    finally:
        assert bus.close()


@pytest.mark.parametrize("crash_before_ack", [False, True])
def test_skip_or_replay_after_effects_reuses_handler_row_and_recap(
    tmp_path, actor_host, crash_before_ack, monkeypatch
):
    reminders = []

    def lose_ack(event_id):
        raise OSError("crash before committing " + event_id)

    for generation in range(2):
        with open_member_inbox(tmp_path, online_handler=HANDLER) as inbox:
            lose = generation == 0 and crash_before_ack
            if generation == 0:
                inbox.complete_member_turns(
                    ACTOR,
                    "author",
                    "launch",
                    ["report"],
                    status="completed",
                    at_ms=150,
                    starts={"report": 100},
                    delivery_id="d-1",
                )
                event_id = inbox.pending_member_turns()[0]["eventId"]
            if lose:
                monkeypatch.setattr(inbox, "ack_member_turn", lose_ack)
            invoker = InboxTurnHookInvoker(inbox, callback_actor=CALLBACK)
            recap = RecapHookConsumer(home_for_actor=lambda _: tmp_path)
            try:
                with service(
                    tmp_path, actor_host, inbox, recap, invoker.notify, reminders.append
                ) as hooks:
                    hooks.drain_member_turns()
                    assert bool(inbox.pending_member_turns()) == lose
                    recaps = recap.recent_recaps(ACTOR, 10)
                    assert [record["deliveryId"] for record in recaps] == ["d-1"]
                    messages = inbox.pending_messages(HANDLER)
                    assert len(messages) == 1
                    document = json.loads(json.loads(messages[0].payload)["message"])
                    assert (
                        document["eventId"]
                        == document["payload"]["eventId"]
                        == event_id
                    )
            finally:
                assert recap.close()
    assert [e.payload["eventId"] for e in reminders] == [event_id] * (
        1 + crash_before_ack
    )


@pytest.mark.parametrize("failed_target", ["recap", "handler", "reminder"])
def test_one_target_failure_retains_only_the_failed_event(
    tmp_path, actor_host, failed_target
):
    pending = Pending("bad", "good")
    failed = True
    calls = []

    def effect(target, event_id):
        calls.append((target, event_id))
        if failed and event_id == "bad" and failed_target == target:
            raise OSError("injected failure")

    recap = SimpleNamespace(observe=lambda e, _: effect("recap", e.payload["eventId"]))
    with service(
        tmp_path,
        actor_host,
        pending,
        recap,
        lambda _, d, **kw: effect("handler", d["eventId"]),
        lambda e: effect("reminder", e.payload["eventId"]),
    ) as hooks:
        hooks.drain_member_turns()
        assert set(pending.rows) == {"bad"}
        assert {target for target, key in calls if key == "bad"} == {
            "recap",
            "handler",
            "reminder",
        }
        failed = False
        hooks.drain_member_turns()
        assert not pending.rows
    assert calls.count((failed_target, "bad")) == 2
    assert [target for target, key in calls if key == "good"].count(failed_target) == 1


def test_unreadable_config_does_not_ack_or_suppress_daemon_consumer(
    tmp_path, actor_host, monkeypatch
):
    pending = Pending("event")
    reminders, handlers = [], []
    with service(
        tmp_path,
        actor_host,
        pending,
        SimpleNamespace(observe=lambda *_: None),
        lambda _, d, **kw: handlers.append(d),
        reminders.append,
    ) as hooks:

        def unavailable(_actor):
            raise PermissionError("temporary config read failure")

        with monkeypatch.context() as isolated:
            isolated.setattr(hooks, "_config_path_for_agent", unavailable)
            hooks.drain_member_turns()
        assert set(pending.rows) == {"event"}
        assert len(reminders) == 1 and not handlers
        hooks.drain_member_turns()
        assert not pending.rows
        assert len(reminders) == 2 and len(handlers) == 1


@pytest.mark.parametrize("broken", [
    pytest.param(b'{"hooks":', id="truncated-json"),
    pytest.param(b'\xff', id="invalid-utf8"),
    pytest.param(b'{"schemaVersion":1}', id="invalid-version"),
    pytest.param(b'{"schemaVersion":2,"hooks":{}}', id="invalid-hooks-list"),
])
def test_invalid_config_keeps_receipt_until_repaired(tmp_path, actor_host, broken):
    path = tmp_path / "hooks.json"
    with open_member_inbox(tmp_path, online_handler=HANDLER) as inbox:
        inbox.complete_member_turns(
            ACTOR, "author", "launch", ["report"], status="completed",
            at_ms=150, starts={"report": 100}, delivery_id="d-1",
        )
        event_id = inbox.pending_member_turns()[0]["eventId"]
        invoker = InboxTurnHookInvoker(inbox, callback_actor=CALLBACK)
        with service(
            tmp_path, actor_host, inbox, SimpleNamespace(observe=lambda *_: None),
            invoker.notify, lambda _: None,
        ) as hooks:
            valid = path.read_bytes()
            path.write_bytes(broken)
            for _ in range(2):
                hooks.drain_member_turns()
                assert [row["eventId"] for row in inbox.pending_member_turns()] == [event_id]
                assert not inbox.pending_messages(HANDLER)

            path.write_bytes(valid)
            hooks.drain_member_turns()
            assert not inbox.pending_member_turns()
            hooks.drain_member_turns()
            message, = inbox.pending_messages(HANDLER)
            document = json.loads(json.loads(message.payload)["message"])
            assert document["eventId"] == event_id


@pytest.mark.parametrize("missing", [True, False], ids=["missing", "empty-routes"])
def test_absent_or_valid_empty_config_settles_receipt(tmp_path, actor_host, missing):
    pending = Pending("event")
    handlers, reminders = [], []
    with service(
        tmp_path, actor_host, pending, SimpleNamespace(observe=lambda *_: None),
        lambda _, d, **kw: handlers.append(d), reminders.append,
    ) as hooks:
        path = tmp_path / "hooks.json"
        if missing:
            path.unlink()
        else:
            path.write_text('{"schemaVersion":2,"hooks":[]}', encoding="utf-8")
        hooks.drain_member_turns()
        assert not pending.rows and not handlers
        assert [event.payload["eventId"] for event in reminders] == ["event"]


def test_startup_and_maintenance_retry_committed_work_without_another_report(
    tmp_path, actor_host, monkeypatch
):
    pending = Pending("event")
    attempted, acknowledged = Event(), Event()

    def ack(event_id):
        if not attempted.is_set():
            attempted.set()
            raise OSError("unavailable on startup")
        del pending.rows[event_id]
        acknowledged.set()
        return True

    monkeypatch.setattr(pending, "ack_member_turn", ack)
    app = DaemonApplication(
        mobe_home=tmp_path,
        state_dir=tmp_path / "state",
        socket_path=tmp_path / "ipc",
        owner="owner",
        node_id="node",
        **daemon_dependencies(),
    )
    try:
        with service(
            tmp_path,
            actor_host,
            pending,
            SimpleNamespace(observe=lambda *_: None),
            lambda *_, **kw: None,
            lambda _: None,
        ) as hooks:
            app._daemon_hooks = hooks
            monkeypatch.setattr(app, "_schedule_maintenance", lambda *args, **kw: None)
            monkeypatch.setattr(
                app, "_run_scheduled_domains", lambda _: (None, (), 0, ())
            )
            app._start_maintenance_scheduler()
            assert attempted.wait(2)
            app._scheduled_maintenance(app._maintenance_generation)
            assert acknowledged.wait(2)
            assert not pending.rows
    finally:
        close_application(app)


def test_concurrent_drains_do_not_redeliver_same_pending_snapshot(tmp_path, actor_host):
    pending = Pending("event")
    entered, release = Event(), Event()
    reminders = []

    def remind(event):
        reminders.append(event.payload["eventId"])
        entered.set()
        assert release.wait(3)

    with service(
        tmp_path,
        actor_host,
        pending,
        SimpleNamespace(observe=lambda *_: None),
        lambda *_, **kw: None,
        remind,
    ) as hooks:
        first = Thread(target=hooks.drain_member_turns)
        second = Thread(target=hooks.drain_member_turns)
        first.start()
        try:
            assert entered.wait(2)
            second.start()
            second.join(1)
        finally:
            release.set()
            first.join(2)
            if second.ident is not None:
                second.join(2)
    assert reminders == ["event"]
    assert not pending.rows
