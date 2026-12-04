"""Member-scoped observations from a complete private core enumeration."""

from mobe.core.runtime.ports import MemberTerminalKey, ObservedTerminal, TerminalEvidence

from ..client import TerminalRecord
from .naming import member_terminal_name, parse_member_terminal_labels


def _evidence(record: TerminalRecord) -> TerminalEvidence:
    if record.state == "live":
        return TerminalEvidence.LIVE
    if record.state == "lost":
        return TerminalEvidence.HOST_LOST
    if record.state == "finished":
        if record.reason in {"holder_lost", "server_stop", "host_shutdown", "stopped_by_restart"}:
            return TerminalEvidence.HOST_LOST
        if record.reason in {"exited", "signaled", "killed"}:
            return TerminalEvidence.PROGRAM_ENDED
    return TerminalEvidence.UNKNOWN


def member_observations(
    records: tuple[TerminalRecord, ...], key: MemberTerminalKey, core_id: str,
) -> tuple[ObservedTerminal, ...] | None:
    name = member_terminal_name(key.agent_id, key.member, key.role)
    result = []
    for record in records:
        labels = parse_member_terminal_labels(record.labels)
        same_identity = labels is not None and (
            labels["agent_id"], labels["member"], labels["role"]
        ) == (key.agent_id, key.member, key.role)
        if record.name != name and not same_identity:
            continue
        if record.name != name or not same_identity:
            return None
        result.append(ObservedTerminal(
            key, record.address, _evidence(record), spec_digest=labels["spec_digest"],
            core_id=core_id, launch_id=record.labels.get("mobe.launch_id"),
            hc_version=record.labels.get("mobe.hc_version"), process_pid=record.pid,
        ))
    return tuple(result)
