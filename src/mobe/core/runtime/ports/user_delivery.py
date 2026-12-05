"""Transport-independent requests, receipts and ports for user delivery."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from mobe.kernel import AdmissionResult, canonical_user_uri, parse_user_uri


@dataclass(frozen=True, slots=True)
class UserDeliveryTarget:
    owner: str

    @property
    def uri(self) -> str:
        return canonical_user_uri(self.owner)

    @classmethod
    def parse(cls, value: str) -> UserDeliveryTarget:
        owner = parse_user_uri(value)
        if owner is None:
            if not value.startswith("user:"):
                raise ValueError("user target must start with user:")
            raise ValueError("user target must contain a non-empty owner")
        return cls(owner)


def is_user_target(value: str) -> bool:
    return value.startswith("user:")


@dataclass(frozen=True, slots=True)
class UserDeliveryRequest:
    message_id: str
    idempotency_key: str
    owner: str
    sender: str
    message: str
    conversation_id: str
    attempt_id: str | None = None

    @property
    def operation_key(self) -> str:
        wire = json.dumps([self.owner, self.sender, self.idempotency_key], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(wire.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class UserDeliveryResult:
    message_id: str
    accepted: bool
    native_message_id: str | None = None
    duplicate: bool = False
    code: str | None = None
    message: str | None = None
    definitely_not_sent: bool = False


class HandoffError(ValueError):
    """A selection, operation or local journal cannot be used as requested."""


class ReceivingJournal(Protocol):
    def vote(self, proposal: str) -> None: ...
    def initialize(self, policy: dict) -> None: ...
    def admit(self, policy: dict, operation: str, fingerprint: str) -> bool: ...
    def receipt(self, operation: str, fingerprint: str) -> dict | None: ...
    def settle(self, operation: str, fingerprint: str, reply: dict) -> None: ...
    def release(self, policy: dict, successor: dict) -> list[list[str]]: ...
    def install(self, policy: dict, rows: list[list[str]]) -> None: ...


@runtime_checkable
class Registration(Protocol):
    def close(self) -> None: ...


@runtime_checkable
class UserDeliveryPort(Protocol):
    def deliver(self, request: UserDeliveryRequest) -> UserDeliveryResult: ...


class UserDeliveryReceipts(Protocol):
    def by_message_id(self, message_id: str) -> UserDeliveryResult | None: ...
    def get(self, idempotency_key: str) -> UserDeliveryResult | None: ...
    def mark_duplicate(self, idempotency_key: str) -> UserDeliveryResult | None: ...
    def record(self, idempotency_key: str, result: UserDeliveryResult) -> UserDeliveryResult: ...


class UserDeliveryIngress(Protocol):
    def admit(self, request: UserDeliveryRequest) -> AdmissionResult: ...
    def receipt(self, attempt: str) -> UserDeliveryResult | None: ...
    def close(self) -> bool: ...


def optional_receipt_text(value: object) -> str | None:
    if value is not None and (not isinstance(value, str) or not value):
        raise ValueError("optional value must be a non-empty string")
    return value

__all__ = [
    "HandoffError", "ReceivingJournal", "Registration", "UserDeliveryIngress", "UserDeliveryPort", "UserDeliveryReceipts", "UserDeliveryRequest",
    "UserDeliveryResult", "UserDeliveryTarget", "is_user_target", "optional_receipt_text",
]
