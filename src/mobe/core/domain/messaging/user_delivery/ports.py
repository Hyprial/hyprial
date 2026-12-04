"""Transport-independent requests, receipts and ports for user delivery."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from mobe.kernel import AdmissionResult, canonical_user_uri, parse_user_uri


_SENDER_DISPLAY_MAX_CHARS = 80


def display_sender(sender: str) -> str:
    """Render an attribution sender for a human-facing message line.

    ``sender`` arrives in an unauthenticated user-delivery frame, so it must
    not be able to fake message structure: control/format characters and
    line breaks are removed, whitespace collapsed and the length capped.  A
    well-formed identity is shown as is; anything that was changed or holds
    whitespace is quoted, so it cannot pass for the line around it.
    """

    cleaned = "".join(
        " " if unicodedata.category(char) in {"Zl", "Zp"} or char in "\r\n\t"
        else char
        for char in sender
        if unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
        or char in "\r\n\t"
    )
    cleaned = " ".join(cleaned.replace("「", "'").replace("」", "'").split())
    if len(cleaned) > _SENDER_DISPLAY_MAX_CHARS:
        cleaned = cleaned[: _SENDER_DISPLAY_MAX_CHARS - 1] + "…"
    if not cleaned:
        return "「未知发送方」"
    if cleaned != sender or " " in cleaned:
        return f"「{cleaned}」"
    return cleaned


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


@dataclass(frozen=True, slots=True)
class UserDeliveryResult:
    message_id: str
    accepted: bool
    native_message_id: str | None = None
    duplicate: bool = False
    code: str | None = None
    message: str | None = None
    definitely_not_sent: bool = False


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
