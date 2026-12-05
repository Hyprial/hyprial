"""A delayed terminal observation cannot shelve a replacement launch."""

from dataclasses import replace

from mobe.core.app.state_persistence import StatePersistenceAuthority
from mobe.core.runtime.agent.desired_state import DesiredStateStore
from mobe.kernel import HarnessLaunchSpec


def test_terminal_stop_requires_current_live_launch_resource(tmp_path, actor_host):
    path = tmp_path / "desired.json"
    authority = StatePersistenceAuthority(DesiredStateStore(path), actor_host=actor_host)
    desired = authority.desired
    row = HarnessLaunchSpec("claude", "writer", False, member="editor", session_ref="original")
    sibling = replace(row, member="reviewer", session_ref="other")
    try:
        first = desired.upsert_harness(row).lifecycle_resources[0].resource_token
        desired.upsert_harness(sibling)
        desired.remove_harness("claude", "writer", "editor")
        assert not desired.shelve_terminal_launch(row, first)
        state = desired.upsert_harness(row)
        second = next(r.resource_token for r in state.lifecycle_resources if r.resource_key == "harness:claude:editor")
        assert first != second
        assert not desired.shelve_terminal_launch(row, first)
        assert not desired.shelve_terminal_launch(replace(row, session_ref="stale"), second)
        assert desired.shelve_terminal_launch(row, second)
        assert set(desired.load().harnesses) == {replace(row, status="stopped"), sibling}
    finally:
        assert authority.close()
    assert DesiredStateStore(path).load().harnesses == (replace(row, status="stopped"), sibling)
