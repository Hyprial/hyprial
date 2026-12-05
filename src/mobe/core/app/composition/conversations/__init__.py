"""Composition of the conversation recorder and body resolver (S6)."""

from mobe.core.app.composition.conversations.placement import OwnerHomePlacement
from mobe.core.app.composition.conversations.wiring import (
    RECORDER_CLOSE_TIMEOUT_S,
    RECORDER_ENV,
    close_conversation_recorder,
    compose_conversation_recorder,
    default_retention,
)

__all__ = [
    "RECORDER_CLOSE_TIMEOUT_S",
    "RECORDER_ENV",
    "OwnerHomePlacement",
    "close_conversation_recorder",
    "compose_conversation_recorder",
    "default_retention",
]
