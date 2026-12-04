"""Member identity and lifecycle observations exchanged with the terminal host."""

from dataclasses import dataclass
from enum import Enum


class TerminalEvidence(Enum):
    LIVE = "live"
    PROGRAM_ENDED = "program-ended"
    HOST_LOST = "host-lost"
    ABSENT = "absent"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class MemberTerminalKey:
    agent_id: str
    member: str
    role: str


@dataclass(frozen=True, slots=True)
class ObservedTerminal:
    key: MemberTerminalKey
    ref: str
    evidence: TerminalEvidence
    spec_digest: str | None = None
    core_id: str | None = None
    launch_id: str | None = None
    hc_version: str | None = None
    process_pid: int | None = None

    def __post_init__(self) -> None:
        if self.evidence is TerminalEvidence.ABSENT:
            raise ValueError("absence can only be inferred from a complete snapshot")
