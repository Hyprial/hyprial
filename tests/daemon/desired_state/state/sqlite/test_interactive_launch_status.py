from dataclasses import replace

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore
from mobe.kernel import HarnessLaunchSpec


@pytest.mark.parametrize("legacy_constraint", [False, True])
def test_stopped_interactive_launch_survives_sqlite_reopen(tmp_path, monkeypatch, legacy_constraint):
    from mobe.core.runtime.agent.desired_state import sqlite

    path = tmp_path / "desired-state.json"
    running = HarnessLaunchSpec("claude", "agent", False, member="second", session_ref="retained")
    failed = HarnessLaunchSpec("claude", "agent", True, member="first", status="failed")
    with monkeypatch.context() as patch:
        if legacy_constraint:
            old_schema = sqlite._SCHEMA.replace("'running', 'failed', 'stopped'", "'running', 'failed'")
            patch.setattr(sqlite, "_SCHEMA", old_schema)
        store = DesiredStateStore(path)
        store.upsert_harness(running)
        store.upsert_harness(failed)

    def do_not_reclassify_existing_rows(_db):
        pytest.fail("constraint-only migration must not repeat old ghost cleanup")

    monkeypatch.setattr(sqlite, "_journal_proved_running", do_not_reclassify_existing_rows)
    store = DesiredStateStore(path)
    with store.state_db.read() as db:
        ddl = db.execute("SELECT sql FROM sqlite_master WHERE name = 'harnesses'").fetchone()[0]
    assert "'stopped'" in ddl
    assert not store.mark_harness_stopped("claude", "absent")
    assert store.mark_harness_stopped("claude", "agent", member="second")
    assert store.mark_harness_stopped("claude", "agent", member="second")
    stopped = replace(running, status="stopped")
    assert DesiredStateStore(path).load().harnesses == (failed, stopped)

    new_row = replace(stopped, member="third")
    store.upsert_harness(new_row)
    assert DesiredStateStore(path).load().harnesses == (failed, stopped, new_row)
