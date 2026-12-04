"""Atomic file storage for bounded receiver receipts."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from mobe.core.domain.messaging.user_delivery.ports import UserDeliveryResult, optional_receipt_text
from mobe.kernel import harden_private_path, ipc_errors


USER_DELIVERY_LEDGER_RETENTION_DAYS = 30
USER_DELIVERY_LEDGER_MAX_ENTRIES = 10_000
_USER_DELIVERY_LEDGER_RETENTION_MS = (
    USER_DELIVERY_LEDGER_RETENTION_DAYS * 24 * 60 * 60 * 1000
)


_PRE_SEND_REFUSAL_CODES = frozenset({
    ipc_errors.SENDER_UNRESOLVED,
    ipc_errors.AGENT_ADDRESS_RETIRED,
    ipc_errors.INVALID_ARGUMENT,
    ipc_errors.AMBIGUOUS_TARGET,
})


def _refused_before_send(value: dict[str, Any]) -> bool:
    if value.get("definitely_not_sent") is True:
        return True
    return (
        value.get("accepted") is not True
        and value.get("code") in _PRE_SEND_REFUSAL_CODES
    )



class UserDeliveryLedger:
    """Private persistent result ledger for receiver-side idempotency."""

    def __init__(
        self,
        path: Path,
        *,
        max_entries: int = USER_DELIVERY_LEDGER_MAX_ENTRIES,
        retention_ms: int = _USER_DELIVERY_LEDGER_RETENTION_MS,
        clock_ms: Callable[[], int] | None = None,
    ) -> None:
        if max_entries < 1 or retention_ms < 1:
            raise ValueError("user-delivery retention bounds must be positive")
        self.path = Path(path)
        self._lock = threading.RLock()
        self._max_entries = max_entries
        self._retention_ms = retention_ms
        self._clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)

    def get(self, idempotency_key: str) -> UserDeliveryResult | None:
        with self._lock:
            raw = self._retained(self._load()).get(idempotency_key)
            return self._result(raw) if raw is not None else None

    def by_message_id(self, message_id: str) -> UserDeliveryResult | None:
        with self._lock:
            for raw in self._retained(self._load()).values():
                result = self._result(raw)
                if result.message_id == message_id:
                    return result
        return None

    def mark_duplicate(self, idempotency_key: str) -> UserDeliveryResult | None:
        with self._lock:
            loaded = self._load()
            values = self._retained(loaded)
            raw = values.get(idempotency_key)
            if raw is None:
                if values != loaded:
                    self._save(values)
                return None
            result = replace(self._result(raw), duplicate=True)
            values[idempotency_key] = {
                **asdict(result),
                "recordedAtMs": raw["recordedAtMs"],
            }
            self._save(values)
            return result

    def record(
        self, idempotency_key: str, result: UserDeliveryResult
    ) -> UserDeliveryResult:
        with self._lock:
            loaded = self._load()
            values = self._retained(loaded)
            if result.definitely_not_sent:
                if values != loaded:
                    self._save(values)
                return result
            existing = values.get(idempotency_key)
            if existing is not None:
                if values != loaded:
                    self._save(values)
                return self._result(existing)
            values[idempotency_key] = {
                **asdict(result),
                "recordedAtMs": self._clock_ms(),
            }
            values = self._retained(values)
            self._save(values)
            return result

    def _retained(
        self, values: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        now_ms = self._clock_ms()
        cutoff_ms = now_ms - self._retention_ms
        retained: dict[str, dict[str, Any]] = {}
        for key, value in values.items():
            if not isinstance(value, dict):
                raise TypeError("user-delivery ledger item must be an object")
            if _refused_before_send(value):
                continue
            timestamp = value.get("recordedAtMs")
            if not isinstance(timestamp, int) or isinstance(timestamp, bool):
                timestamp = now_ms
            if timestamp >= cutoff_ms:
                retained[key] = {**value, "recordedAtMs": timestamp}
        excess = len(retained) - self._max_entries
        if excess > 0:
            oldest = sorted(
                retained,
                key=lambda key: (retained[key]["recordedAtMs"], key),
            )[:excess]
            for key in oldest:
                retained.pop(key)
        return retained

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("schemaVersion") != 1:
            raise ValueError("unsupported user-delivery ledger schema")
        values = raw.get("deliveries")
        if not isinstance(values, dict):
            raise TypeError("user-delivery ledger deliveries must be an object")
        return values

    def _save(self, values: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{uuid4().hex}.tmp"
        )
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(
                    {"schemaVersion": 1, "deliveries": values},
                    stream,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            harden_private_path(temporary, mode=0o600)
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _result(value: object) -> UserDeliveryResult:
        if not isinstance(value, dict):
            raise TypeError("user-delivery ledger item must be an object")
        return UserDeliveryResult(
            message_id=str(value["message_id"]),
            accepted=value.get("accepted") is True,
            native_message_id=optional_receipt_text(value.get("native_message_id")),
            duplicate=value.get("duplicate") is True,
            code=optional_receipt_text(value.get("code")),
            message=optional_receipt_text(value.get("message")),
            definitely_not_sent=value.get("definitely_not_sent") is True,
        )
