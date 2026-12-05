"""Public model provider and user-delivery contracts for runtime callers and adapters."""

from dataclasses import dataclass
from typing import Protocol

from .member_terminal import MemberTerminalKey, ObservedTerminal, TerminalEvidence
from .user_delivery import (
    HandoffError,
    ReceivingJournal,
    Registration,
    UserDeliveryIngress,
    UserDeliveryPort,
    UserDeliveryReceipts,
    UserDeliveryRequest,
    UserDeliveryResult,
    UserDeliveryTarget,
    is_user_target,
    optional_receipt_text,
)


PI_CONNECTION_KEY_ENV = "MOBE_PI_CONNECTION_KEY"


class ModelProviderError(RuntimeError):
    """A provider failure identified by a neutral reason without upstream payloads."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ModelExecution:
    model_id: str
    gateway_url: str


class ModelProviderPort(Protocol):
    def list_models(self) -> tuple[str, ...]:
        """Read the exact logical IDs at the local gateway without starting it."""
        ...

    def prepare_model(self, model_id: str) -> ModelExecution:
        """Ensure the gateway is serving this logical ID and return launch inputs."""
        ...


__all__ = [
    "MemberTerminalKey",
    "ObservedTerminal",
    "TerminalEvidence",
    "ModelExecution",
    "ModelProviderError",
    "ModelProviderPort",
    "PI_CONNECTION_KEY_ENV",
    "HandoffError",
    "ReceivingJournal",
    "Registration",
    "UserDeliveryIngress",
    "UserDeliveryPort",
    "UserDeliveryReceipts",
    "UserDeliveryRequest",
    "UserDeliveryResult",
    "UserDeliveryTarget",
    "is_user_target",
    "optional_receipt_text",
]
