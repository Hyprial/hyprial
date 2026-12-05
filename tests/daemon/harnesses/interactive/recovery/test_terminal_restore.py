"""Recovery decisions for one member after the terminal host reconnects."""

import pytest

from mobe.core.runtime.harness.terminal.recovery import TerminalEvidence, restore_action


@pytest.mark.parametrize(("evidence", "action"), [
    (TerminalEvidence.LIVE, "adopt"),
    (TerminalEvidence.PROGRAM_ENDED, "retain-stopped"),
    (TerminalEvidence.HOST_LOST, "relaunch"),
    (TerminalEvidence.ABSENT, "relaunch"),
    (TerminalEvidence.UNKNOWN, "defer"),
])
def test_restore_running_interactive_row(evidence, action):
    assert restore_action("running", evidence) == action


@pytest.mark.parametrize("row", [None, "stopped", "failed"])
@pytest.mark.parametrize("evidence", list(TerminalEvidence))
def test_restore_never_relaunches_an_inactive_or_released_member(row, evidence):
    assert restore_action(row, evidence) == "hold"
