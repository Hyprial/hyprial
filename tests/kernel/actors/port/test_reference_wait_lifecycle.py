# Decision record (file header; no inline comments by repository rule):
# - White-box reference-engine lifecycle tests: the public port cannot name
#   the actor, worker, courier or timer threads, so these cases drive the
#   packaged reference ABI Engine directly to prove thread reaping. Every
#   wait, join and poll below carries its own deadline; no case may hang to
#   prove a point (2026-12-04, unbounded-waits closure).
# - Pool start rollback: Engine.spawn_pool publishes the record before
#   Pool.start, so a partial thread-start failure must roll the record back,
#   wake and reap only the threads whose start returned, and still let a
#   later shutdown finish. Fault injection fails exactly one named thread's
#   start; every other thread is a real thread on real conditions.
# - Idle actor and timer waits are declared unbounded by design: spurious
#   empty notifications only recheck the predicates, stop/reset/shutdown
#   wake them, and the ask/stop/restart deadlines must survive.
"""Reference engine: start-failure rollback and idle-wait thread lifecycle."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from mobe.core.engine.backends.reference_abi import Engine


class _ExpectedError(Exception):
    pass


def _engine(*, max_restarts: int = 2, backoff: float = 0.0) -> Engine:
    return Engine(
        policies={"default": (max_restarts, 10.0, backoff, backoff, 0.0)},
        jitter_seed=0,
        event_sink=lambda event: None,
        expected_error_type=_ExpectedError,
    )


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition was not satisfied before timeout")


def _reap(threads: list[threading.Thread], timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    assert [thread.name for thread in threads if thread.is_alive()] == []


def _fail_one_pool_thread(monkeypatch: pytest.MonkeyPatch, pool: str, fail_at: str) -> list[threading.Thread]:
    created: list[threading.Thread] = []
    real_start = threading.Thread.start

    def flaky_start(thread: threading.Thread) -> None:
        if thread.name.startswith(f"ref-{pool}-"):
            created.append(thread)
            if thread.name.rsplit("-", 1)[-1] == fail_at:
                raise RuntimeError("injected pool start failure")
        real_start(thread)

    monkeypatch.setattr(threading.Thread, "start", flaky_start)
    return created


@pytest.mark.parametrize("fail_at,started_count", [("1", 1), ("courier", 3)])
def test_pool_start_failure_rolls_back_record_and_reaps_started_threads(
    monkeypatch: pytest.MonkeyPatch, fail_at: str, started_count: int
) -> None:
    engine = _engine()
    created = _fail_one_pool_thread(monkeypatch, "rollback-pool", fail_at)
    with pytest.raises(RuntimeError, match="injected pool start failure"):
        engine.spawn_pool("rollback-pool", lambda: (lambda payload: payload), 3, 4, "default")
    monkeypatch.undo()

    assert engine._records == {}, "failed pool record must be rolled back"
    started = [thread for thread in created if thread.ident is not None]
    assert len(started) == started_count
    _reap(started)

    replacement = engine.spawn_pool(
        "rollback-pool", lambda: (lambda payload: payload), 2, 4, "default"
    )
    assert engine.stop(replacement, "rollback-pool", 1.0) is True
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])


def test_pool_start_failure_preserves_normal_empty_pool_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine()
    healthy = engine.spawn_pool("healthy-pool", lambda: (lambda payload: payload), 2, 2, "default")
    created = _fail_one_pool_thread(monkeypatch, "broken-pool", "courier")
    with pytest.raises(RuntimeError, match="injected pool start failure"):
        engine.spawn_pool("broken-pool", lambda: (lambda payload: payload), 2, 2, "default")
    monkeypatch.undo()

    _reap([thread for thread in created if thread.ident is not None])
    assert set(engine._records) == {healthy}
    assert engine.stop(healthy, "healthy-pool", 1.0) is True
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])


def test_idle_actor_spurious_notify_rechecks_predicates_and_stop_reaps_thread() -> None:
    engine = _engine()
    log: list[object] = []
    actor_id = engine.spawn("idle-actor", lambda: (lambda c: log.append(c)), 4, "default")
    cell = engine._records[actor_id]
    thread = cell.thread
    assert thread is not None
    time.sleep(0.05)

    with engine._lock:
        cell.cv.notify_all()
    time.sleep(0.05)
    assert cell.state == "running"
    assert engine.tell(actor_id, "idle-actor", "ping") == 0
    _wait_until(lambda: log == ["ping"])

    assert engine.stop(actor_id, "idle-actor", 1.0) is True
    _reap([thread])
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])


def test_quarantined_actor_reset_then_idle_stop_reaps_thread() -> None:
    engine = _engine(max_restarts=0)

    def factory() -> Callable[[object], object]:
        def handler(command: object) -> object:
            raise RuntimeError("boom")

        return handler

    actor_id = engine.spawn("resettable", factory, 4, "default")
    cell = engine._records[actor_id]
    thread = cell.thread
    assert thread is not None
    assert engine.tell(actor_id, "resettable", "crash") == 0
    _wait_until(lambda: cell.state == "quarantined")

    assert engine.reset(actor_id, "resettable") is True
    _wait_until(lambda: cell.state == "running" and cell.generation == 2)
    assert engine.stop(actor_id, "resettable", 1.0) is True
    _reap([thread])
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])


def test_restart_delay_wait_is_woken_by_stop_without_waiting_out_the_delay() -> None:
    engine = _engine(max_restarts=3, backoff=30.0)

    def factory() -> Callable[[object], object]:
        def handler(command: object) -> object:
            raise RuntimeError("boom")

        return handler

    actor_id = engine.spawn("delayed", factory, 4, "default")
    cell = engine._records[actor_id]
    thread = cell.thread
    assert thread is not None
    assert engine.tell(actor_id, "delayed", "crash") == 0
    _wait_until(lambda: cell.state == "restart_pending")
    time.sleep(0.05)

    started = time.monotonic()
    assert engine.stop(actor_id, "delayed", 2.0) is True
    assert time.monotonic() - started < 10.0, "stop must wake the restart-delay wait"
    _reap([thread])
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])


def test_empty_engine_and_empty_timer_shutdown_reaps_timer_thread() -> None:
    engine = _engine()
    timer = engine._timer_thread
    time.sleep(0.05)
    assert engine.shutdown(1.0) is True
    _reap([timer])


def test_latched_handler_keeps_ask_and_stop_deadlines_then_completes() -> None:
    engine = _engine()
    release = threading.Event()
    entered = threading.Event()

    def handler(command: object) -> object:
        entered.set()
        assert release.wait(2.0)
        return command

    actor_id = engine.spawn("latched", lambda: handler, 4, "default")
    thread = engine._records[actor_id].thread
    assert thread is not None
    assert engine.tell(actor_id, "latched", "work") == 0
    assert entered.wait(1.0)
    try:
        with pytest.raises(TimeoutError):
            engine.ask(actor_id, "latched", "late", 0.05)
        assert engine.stop(actor_id, "latched", 0.05) is False
    finally:
        release.set()
    assert engine.stop(actor_id, "latched", 2.0) is True
    _reap([thread])
    assert engine.shutdown(1.0) is True
    _reap([engine._timer_thread])
