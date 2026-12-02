import json
import threading
import time

import pytest

from hyprial.kernel.impl.actor_runtime import ActorState
from hyprial.kernel.impl.actor_runtime.scheduler import GenerationScheduler
from hyprial.daemon.impl.configuration.home_lease_actor import HomeLeaseAuthority, LeaseExpired
from hyprial.daemon.impl.configuration.home_guard import ActiveDaemonHeartbeat, HYPRIALHomeInUse
from hyprial.daemon.impl.mcp.channel.ownership import _OwnerProcessStatus


class _ManualTimer:
    def __init__(self, delay, callback, args):
        self.delay, self.callback, self.args = delay, callback, args
        self.daemon = False

    def start(self):
        pass

    def cancel(self):
        pass

    def fire(self):
        # A cancelled callback may already have been queued.
        self.callback(*self.args)


@pytest.fixture
def manual_schedulers():
    made = []

    def make():
        scheduler = GenerationScheduler(timer_factory=_ManualTimer)
        made.append(scheduler)
        return scheduler

    yield make
    for scheduler in made:
        assert scheduler.shutdown(5.0)


def _wait_for(predicate):
    deadline = time.monotonic() + 1
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.005)


@pytest.mark.parametrize("field", ["generation", "pid", "processIdentity"])
def test_release_never_removes_a_replacement_generation(
    tmp_path, field, actor_host, manual_schedulers
):
    lost = threading.Event()
    scheduler = manual_schedulers()
    actor = HomeLeaseAuthority(
        tmp_path,
        keepalive_duration=0.03,
        identity_reader=lambda pid: "synthetic-identity",
        ownership_lost=lost.set,
        actor_host=actor_host,
        scheduler=scheduler,
    )
    try:
        actor.claim()
        replacement = json.loads(actor.path.read_bytes())
        replacement[field] = actor._core.pid + 1 if field == "pid" else "replacement"
        raw = json.dumps(replacement).encode("utf-8")
        actor.path.write_bytes(raw)
        scheduler._entries["renew"][1].fire()
        assert lost.wait(1), actor.status()
        assert actor.status()["fenceReason"] == "ownership-record-lost:record-mismatch"
    finally:
        assert actor.close()
    assert actor.path.read_bytes() == raw


def test_lease_claim_renew_release_keep_physical_generation_fence(
    tmp_path, actor_host, generation_scheduler
):
    actor = HomeLeaseAuthority(
        tmp_path,
        keepalive_duration=0.03,
        identity_reader=lambda pid: "synthetic-identity",
        duplicate_observe_window=0.05,
        actor_host=actor_host,
        scheduler=generation_scheduler,
    )
    try:
        actor.claim()
        original = json.loads(actor.path.read_text())
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            renewed = json.loads(actor.path.read_text())
            if renewed["heartbeatMonotonic"] > original["heartbeatMonotonic"]:
                break
            time.sleep(0.005)
        assert renewed["generation"] == actor.generation
        assert renewed["heartbeatMonotonic"] > original["heartbeatMonotonic"]
    finally:
        assert actor.close()
    assert not actor.path.exists()


def test_stalled_renewal_fences_lease_at_existing_stale_threshold(
    tmp_path, monkeypatch, actor_host, manual_schedulers
):
    """A settled claim, a renewal stalled in the file effect, then the expiry."""
    keepalive = 0.03
    now = [100.0]
    entered, release, lost = threading.Event(), threading.Event(), threading.Event()
    notified = []
    scheduler = manual_schedulers()

    def ownership_lost():
        notified.append(now[0])
        lost.set()

    actor = HomeLeaseAuthority(
        tmp_path,
        self_fence_on_expiry=True,
        keepalive_duration=keepalive,
        monotonic_clock=lambda: now[0],
        identity_reader=lambda pid: "synthetic-identity",
        ownership_lost=ownership_lost,
        actor_host=actor_host,
        scheduler=scheduler,
    )
    try:
        actor.claim()
        assert actor.status()["claimed"] and not lost.is_set()
        record = json.loads(actor.path.read_text())
        assert record["heartbeatMonotonic"] == now[0]
        delays = {key: scheduler._entries[key][1].delay for key in scheduler._entries}
        assert delays == {"renew": keepalive, "expiry": 2 * keepalive}
        original = ActiveDaemonHeartbeat._renew_record

        def stalled(self):
            entered.set()
            assert release.wait(3)
            return original(self)

        monkeypatch.setattr(ActiveDaemonHeartbeat, "_renew_record", stalled)
        now[0] += keepalive
        scheduler._entries["renew"][1].fire()
        assert entered.wait(1)
        assert actor.status()["renewing"] and not lost.is_set()
        now[0] += keepalive
        scheduler._entries["expiry"][1].fire()
        assert lost.wait(1)
        assert notified == [now[0]]
        assert actor.status()["fenceReason"] == "heartbeat-deadline"
        assert json.loads(actor.path.read_text()) == record
        assert not actor.close(0.01)
    finally:
        release.set()
        assert actor.close(2)
    assert not actor.path.exists()
    assert notified == [now[0]]


@pytest.mark.parametrize("first_timer", ["expiry", "renew"])
def test_one_second_owner_paused_four_seconds_has_one_live_lease(
    tmp_path, first_timer, actor_host, manual_schedulers,
):
    """Both due-timer orders retain one owner; only committed renew rescues it."""
    owner_scheduler = manual_schedulers()
    successor_scheduler = manual_schedulers()
    now = [100.0]
    lost = threading.Event()
    options = dict(
        monotonic_clock=lambda: now[0],
        identity_reader=lambda pid: f"identity-{pid}",
        process_status=lambda _pid, _identity: _OwnerProcessStatus.ALIVE,
        claim_wait_timeout=0,
    )
    owner = HomeLeaseAuthority(tmp_path, pid=111, keepalive_duration=1,
                               self_fence_on_expiry=True,
                               ownership_lost=lost.set, actor_host=actor_host,
                               scheduler=owner_scheduler, **options)
    successor = HomeLeaseAuthority(tmp_path, pid=222, keepalive_duration=5, **options,
                                   actor_host=actor_host, scheduler=successor_scheduler)

    def safety_cut(expected_pid):
        states = [lease.status() for lease in (owner, successor)]
        live = [state["claimed"] and not state["closing"] for state in states]
        assert sum(live) <= 1, states
        if expected_pid is not None:
            assert json.loads(owner.path.read_text())["pid"] == expected_pid

    try:
        owner.claim()
        safety_cut(111)
        renew = owner._scheduler._entries["renew"][1]
        expiry = owner._scheduler._entries["expiry"][1]
        # No scheduled callback can run during the four-second pause.
        now[0] += 4.0
        safety_cut(111)
        if first_timer == "expiry":
            expiry.fire()
            assert lost.wait(1)
            assert owner.status()["fenceReason"] == "heartbeat-deadline"
            safety_cut(111)
            assert owner.close(2)
            assert owner._cell.snapshot().state is ActorState.STOPPED
            successor.claim()
            safety_cut(222)
            renew.fire()
            safety_cut(222)
            assert not owner.status()["claimed"]
        else:
            renew.fire()
            deadline = time.monotonic() + 1
            while owner.status()["version"] == 1:
                assert time.monotonic() < deadline
                time.sleep(0.005)
            assert json.loads(owner.path.read_text())["heartbeatMonotonic"] == now[0]
            safety_cut(111)
            expiry.fire()
            assert not lost.is_set()
            with pytest.raises(HYPRIALHomeInUse):
                successor.claim()
            safety_cut(111)
            assert owner.status()["claimed"]
    finally:
        assert successor.close(2)
        assert owner.close(2)


@pytest.mark.parametrize("late_claim_receipt", [False, True])
def test_default_expired_owner_renews_without_ttl_exit(
    tmp_path, monkeypatch, late_claim_receipt, actor_host, manual_schedulers,
):
    scheduler = manual_schedulers()
    now = [100.0]
    lost = threading.Event()
    owner = HomeLeaseAuthority(
        tmp_path, keepalive_duration=1,
        monotonic_clock=lambda: now[0],
        identity_reader=lambda _pid: "identity",
        ownership_lost=lost.set,
        actor_host=actor_host,
        scheduler=scheduler,
    )
    claim = owner._core._claim_record

    def delayed_claim_receipt():
        result = claim()
        now[0] += 4
        return result

    if late_claim_receipt:
        monkeypatch.setattr(owner._core, "_claim_record", delayed_claim_receipt)
    try:
        owner.claim()
        assert "expiry" not in owner._scheduler._entries
        assert owner.status()["claimed"] and not owner.status()["closing"]
        if not late_claim_receipt:
            now[0] += 4
        version = owner.status()["version"]
        # Default-off also ignores a stale expiry already delivered to the
        # actor, not merely timers it elects not to schedule.
        owner._cell.tell(LeaseExpired(owner.generation, version))
        owner._scheduler._entries["renew"][1].fire()
        _wait_for(lambda: lost.is_set() or owner.status()["version"] > version)
        assert not lost.is_set()
        assert owner.status()["claimed"] and not owner.status()["closing"]
        assert owner.status()["fenceReason"] is None
        assert json.loads(owner.path.read_text())["heartbeatMonotonic"] == now[0]
        assert "expiry" not in owner._scheduler._entries
    finally:
        assert owner.close(2)


def test_default_renewal_write_failure_still_loses_ownership(
    tmp_path, monkeypatch, actor_host, manual_schedulers,
):
    scheduler = manual_schedulers()
    lost = threading.Event()
    owner = HomeLeaseAuthority(
        tmp_path, keepalive_duration=1,
        identity_reader=lambda _pid: "identity", ownership_lost=lost.set,
        actor_host=actor_host,
        scheduler=scheduler,
    )
    try:
        owner.claim()

        def failed_write():
            raise OSError("renewal write refused")

        monkeypatch.setattr(owner._core, "_write_record", failed_write)
        owner._scheduler._entries["renew"][1].fire()
        assert lost.wait(1)
        assert owner.status()["closing"] and not owner.status()["claimed"]
    finally:
        assert owner.close(2)


def test_expiry_policy_rejects_a_non_boolean_before_starting(tmp_path):
    with pytest.raises(TypeError, match="self_fence_on_expiry must be a bool"):
        HomeLeaseAuthority(tmp_path, self_fence_on_expiry="false")


def test_opt_in_late_claim_still_fences_at_original_deadline(
    tmp_path, monkeypatch, actor_host, manual_schedulers,
):
    scheduler = manual_schedulers()
    now = [100.0]
    lost = threading.Event()
    owner = HomeLeaseAuthority(
        tmp_path, keepalive_duration=1, self_fence_on_expiry=True,
        monotonic_clock=lambda: now[0],
        identity_reader=lambda _pid: "identity", ownership_lost=lost.set,
        actor_host=actor_host,
        scheduler=scheduler,
    )
    claim = owner._core._claim_record

    def delayed_claim_receipt():
        result = claim()
        now[0] += 4
        return result

    monkeypatch.setattr(owner._core, "_claim_record", delayed_claim_receipt)
    try:
        with pytest.raises(TimeoutError, match="expired before claim settled"):
            owner.claim()
        assert lost.is_set()
        assert owner.status()["fenceReason"] == "heartbeat-already-expired"
        assert not owner.status()["claimed"]
    finally:
        assert owner.close(2)


def test_close_after_the_host_stopped_the_actor_still_releases(tmp_path):
    """The final close step is idempotent even when its host shut down first."""

    from hyprial.kernel import create_actor_host

    scheduler = GenerationScheduler(timer_factory=_ManualTimer)
    host = create_actor_host()
    actor = HomeLeaseAuthority(
        tmp_path,
        keepalive_duration=1,
        actor_host=host,
        scheduler=scheduler,
    )
    try:
        actor.claim()
        assert host.shutdown()
        assert actor.close(2.0)
        assert actor.close(2.0)
    finally:
        assert scheduler.shutdown(5.0)
