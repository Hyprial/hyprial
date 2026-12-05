"""Interactive restore policy (terminal backend decisions R7 and R23)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from mobe.core.runtime.ports import MemberTerminalKey, ObservedTerminal, TerminalEvidence


RestoreAction = Literal["adopt", "retain-stopped", "relaunch", "defer", "hold"]


def restore_action(
    row_status: Literal["running", "stopped", "failed"] | None,
    evidence: TerminalEvidence,
) -> RestoreAction:
    """Decide what to do with the launch row, not how to clean host records."""
    if row_status != "running":
        return "hold"
    if evidence is TerminalEvidence.LIVE:
        return "adopt"
    if evidence is TerminalEvidence.PROGRAM_ENDED:
        return "retain-stopped"
    if evidence in (TerminalEvidence.HOST_LOST, TerminalEvidence.ABSENT):
        return "relaunch"
    return "defer"


@dataclass(frozen=True, slots=True)
class RestoreDecision:
    action: RestoreAction
    observed_ref: str | None = None


def reconcile_snapshot(
    key: MemberTerminalKey,
    row_status: Literal["running", "stopped", "failed"] | None,
    snapshot: Sequence[ObservedTerminal] | None,
) -> RestoreDecision:
    """None denotes an unavailable/incomplete snapshot, not an empty host."""
    evidence = TerminalEvidence.UNKNOWN
    selected = None
    if row_status == "running" and snapshot is not None:
        matches = [record for record in snapshot if record.key == key]
        pending = [record for record in matches if record.evidence not in (
            TerminalEvidence.PROGRAM_ENDED, TerminalEvidence.HOST_LOST,
        )]
        if not matches:
            evidence = TerminalEvidence.ABSENT
        elif len(matches) == 1:
            selected = matches[0]
        elif len(pending) == 1 and pending[0].evidence is TerminalEvidence.LIVE:
            selected = pending[0]
        if selected is not None:
            evidence = selected.evidence
    action = restore_action(row_status, evidence)
    ref = selected.ref if selected is not None and action not in ("defer", "hold") else None
    return RestoreDecision(action, ref)
