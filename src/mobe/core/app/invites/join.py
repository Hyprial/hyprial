"""Shared daemon request budget for explicit invitation joins."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mobe.kernel import MEMBERSHIP_BUDGETS


def request_join(
    runtime,
    method: str,
    params: Any,
    *,
    announce: Callable[[float], None],
) -> Any:
    announce(MEMBERSHIP_BUDGETS["join"].seconds)
    return runtime.request(method, params, timeout=MEMBERSHIP_BUDGETS["join-cli"].seconds)
