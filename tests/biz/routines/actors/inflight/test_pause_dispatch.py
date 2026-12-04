from __future__ import annotations

import pytest

from mobe.core.domain.pac.routine.contracts.ports import RoutineTimerCompleted
from mobe.core.domain.pac.routine.execution.service import RoutineService
from mobe.core.domain.pac.routine.execution.source import SourceTask
from tests.biz.routines.actors.test_routine_actor_registry import (
    Alarm, Clock, IdempotentPac, SCHEDULED, VALID, wait_for,
)
from tests.support.pac import load_authored_routine


@pytest.mark.parametrize("resume_before_receipt", [False, True])
def test_pause_keeps_accepted_start_but_discards_queued_dispatch(tmp_path, resume_before_receipt):
    clock, pac = Clock(), IdempotentPac()
    tasks = [SourceTask(key, key, ("route:self",)) for key in ("accepted", "queued")]
    pac.block_after_accept = True
    service = RoutineService(
        pac=pac, alarm=Alarm(), state_dir=tmp_path, clock_ms=lambda: clock.now_ms,
        load_authored=load_authored_routine,
        source_query=lambda _: tasks,
    )
    try:
        service.add(yaml_text=VALID, owner="agent:o:n:duty")
        clock.now_ms = 60_000
        service.submit_timer()
        assert pac.accepted.wait(4)
        graph, = pac.created
        service.pause(name="actor-routine")
        assert service.wait_in_flight_drained(names=["actor-routine"], timeout_seconds=0) == ["actor-routine"]
        if resume_before_receipt:
            service.resume(name="actor-routine")
        pac.release.set()
        wait_for(lambda: service.status(name="actor-routine")["inFlight"])
        assert service.status(name="actor-routine")["inFlight"][0]["runId"] == graph
        assert service.status(name="actor-routine")["inFlight"][0]["taskUuid"] == "accepted"
        assert pac.created == [graph]
        pac.statuses[graph]["state"] = "done"
        service.submit_timer()
        wait_for(lambda: service.status(name="actor-routine")["outcomes"] == ["done"])
        assert not service.status(name="actor-routine")["inFlight"]
        assert service.wait_in_flight_drained(names=["actor-routine"], timeout_seconds=0) == []
        assert pac.created == [graph]
        assert pac.closed == [graph]
    finally:
        pac.release.set()
        service.close()


def test_paused_running_graph_reconciles_at_bounded_intervals_across_restart(tmp_path):
    clock, pac, ticks = Clock(), IdempotentPac(), []
    reads = []
    status = pac.status

    def read_status(*, graph_id):
        reads.append(clock.now_ms)
        return status(graph_id=graph_id)

    pac.status = read_status

    def open_service():
        return RoutineService(
            pac=pac, alarm=Alarm(), state_dir=tmp_path, clock_ms=lambda: clock.now_ms,
            load_authored=load_authored_routine,
            event_sink=lambda event: ticks.append(event) if isinstance(event, RoutineTimerCompleted) else None,
        )

    def tick():
        count = len(ticks)
        service.submit_timer()
        wait_for(lambda: len(ticks) > count)
        wait_for(lambda: service._projection.cycle_for_routine("actor-routine") is None)

    service = open_service()
    try:
        service.add(yaml_text=SCHEDULED, owner="agent:o:n:duty")
        clock.now_ms = 60_000
        service.submit_timer()
        wait_for(lambda: service.status(name="actor-routine")["inFlight"])
        service.pause(name="actor-routine")
        tick()
        assert reads == [60_000]
        for offset in (4_000, 8_000, 12_000):
            clock.now_ms = 60_000 + offset
            tick()
        service.close()
        service = open_service()
        tick()
        assert reads == [60_000]
        graph, = pac.created
        pac.statuses[graph]["state"] = "escalated"
        clock.now_ms = 240_000
        tick()
        assert service.status(name="actor-routine")["outcomes"] == ["escalated"]
        service.resume(name="actor-routine")
        tick()
        assert pac.created == [graph]
        assert pac.closed == [graph]
        assert service.status(name="actor-routine")["nextDueMs"] == 300_000
    finally:
        service.close()
