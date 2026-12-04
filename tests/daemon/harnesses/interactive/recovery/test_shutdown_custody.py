"""Daemon shutdown keeps a terminal-hosted program alive for the next daemon."""

import time

import pytest

from mobe.core.app.processes.orphan_processes import OrphanProcessRegistry
from mobe.core.runtime.harness.actor import HarnessRuntimeActor
from mobe.core.runtime.harness.runtime.ports import (
    EnsureHarnessCommand, HarnessLaunchProjection, HarnessesStopped, StopHarnessesCommand,
)
from tests.daemon.harnesses.actors.authority.support import _Launcher, _wait_for


@pytest.mark.parametrize("headless", [True, False])
def test_shutdown_obeys_program_custody(tmp_path, monkeypatch, headless):
    registry = OrphanProcessRegistry(tmp_path / "orphans.json", identity_reader=lambda _: None)
    starts = []
    observe_start = registry.observe_start

    def track_start(key, process, **identity):
        starts.append(key)
        return observe_start(key, process, **identity)

    monkeypatch.setattr(registry, "observe_start", track_start)
    launcher = _Launcher()
    events = []
    actor = HarnessRuntimeActor(launcher, orphan_processes=registry, event_sink=events.append)
    try:
        actor.submit(EnsureHarnessCommand("start", HarnessLaunchProjection("claude", "worker", headless)))
        _wait_for(lambda: bool((member := actor.read_harness("claude:worker")) and member.running))
        assert starts == (["claude:worker"] * 2 if headless else [])
        actor.submit(StopHarnessesCommand("shutdown", int((time.monotonic() + 5) * 1000)))
        _wait_for(lambda: any(isinstance(event, HarnessesStopped) for event in events))
        assert launcher.processes[0].stops == int(headless)
        assert not next(event.remaining for event in events if isinstance(event, HarnessesStopped))
    finally:
        assert actor.close_runtime(5)
