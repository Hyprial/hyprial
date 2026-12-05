"""Human rendering for the org membership commands."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from mobe.cli.output import progress


def join_progress(*, json_output: bool) -> Callable[[float], None]:
    return partial(_announce_join, json_output=json_output)


def _announce_join(seconds: float, *, json_output: bool) -> None:
    message = (
        "Joining: redeeming invite / fetching roster, then announcing device and bootstrapping "
        f"OrgFS (up to {seconds:g}s)."
    )
    progress("org-join", message, json_output=json_output, detail=message)
