"""Explicit invite join budget and stderr stage plan.

Decision record
- 2026-10-31 (fa42667d4): every CLI join path waits on the shared
  ``join-cli`` budget and announces the join stages on stderr.
"""
from __future__ import annotations

from mobe.kernel import MEMBERSHIP_BUDGETS
from mobe.cli.output import progress

def _announce(*, json_output: bool) -> None:
    message = (
        "Joining: redeeming invite / fetching roster, then announcing device and bootstrapping "
        f"OrgFS (up to {MEMBERSHIP_BUDGETS['join'].seconds:g}s)."
    )
    progress("org-join", message, json_output=json_output, detail=message)


def request_join(runtime, link: str, *, method: str = "org.join", json_output: bool = False):
    _announce(json_output=json_output)
    return runtime.request(method, {"link": link}, timeout=MEMBERSHIP_BUDGETS["join-cli"].seconds)
