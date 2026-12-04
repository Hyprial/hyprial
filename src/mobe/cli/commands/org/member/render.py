"""Human rendering for the org membership commands."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from mobe.cli.output import progress


def join_progress(*, json_output: bool) -> Callable[[float], None]:
    return partial(_announce_join, json_output=json_output)


def _announce_join(seconds: float, *, json_output: bool) -> None:
    message = (
        "Joining: redeeming invite / fetching roster, then announcing device and bootstrapping "
        f"OrgFS (up to {seconds:g}s)."
    )
    progress("org-join", message, json_output=json_output, detail=message)


def render_pending(result: Mapping[str, Any]) -> str:
    lines: list[str] = []
    for item in result.get("joined", []):
        already = " (already a member)" if item.get("alreadyMember") else ""
        lines.append(
            f"joined {item['org']} (invited by {item['inviter']}){already}"
        )
    for item in result.get("declined", []):
        lines.append(
            f"declined {item['org']} (invited by {item['inviter']}); "
            "the invite stays on the account"
        )
    for item in result.get("failed", []):
        lines.append(f"FAILED {item['org']}: {item['code']}{_partial(item)}")
    for item in result.get("unusable", []):
        lines.append(
            f"unusable invite for {item['org']}: the account row carries no payload"
        )
    for item in result.get("pending", []):
        lines.append(
            f"pending: {item['org']} (invited by {item['inviter']}, "
            f"accepted {item.get('acceptedAt') or 'unknown'}){_partial(item)}"
        )
    for warning in result.get("warnings", []):
        lines.append(f"warning: {warning}")
    if not lines:
        lines.append("no pending invites")
    return "\n".join(lines)


def _partial(item: Mapping[str, Any]) -> str:
    if item.get("status") != "partial":
        return ""
    return f"; partial (missing step: {item.get('missingStep') or 'unknown'})"
