"""Shared request budget for explicit and pending invite joins.

Login and ``org pending`` accept invites through ``org.invites.accept``,
which runs the same daemon join as ``org.join``. Callers receive the daemon
join budget before the request so they can present progress.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mobe.kernel import MEMBERSHIP_BUDGETS

JOIN_METHODS = frozenset({"org.join", "org.invites.accept"})


def request_join(
    runtime,
    method: str,
    params: Any,
    *,
    announce: Callable[[float], None],
) -> Any:
    announce(MEMBERSHIP_BUDGETS["join"].seconds)
    return runtime.request(method, params, timeout=MEMBERSHIP_BUDGETS["join-cli"].seconds)


def invite_request(runtime, *, announce: Callable[[float], None]) -> Callable[[str, Any], Any]:
    """Daemon request callable for invite pickup; joins wait on the join budget."""

    def request(method: str, params: Any) -> Any:
        if method not in JOIN_METHODS:
            return runtime.request(method, params)
        return request_join(runtime, method, params, announce=announce)

    return request
