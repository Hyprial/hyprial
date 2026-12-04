"""Carrier-provided worker session binding; never proof of daemon identity."""

from __future__ import annotations

from dataclasses import dataclass

from mobe.kernel import read_worker_session_claim

from .pac_errors import PAC_PRINCIPAL_UNVERIFIED, PacError


@dataclass(frozen=True)
class WorkerSessionBinding:
    """The carrier-supplied actor/session pair; the daemon still validates it."""

    actor: str
    session_ref: str


def worker_session_binding() -> WorkerSessionBinding | None:
    """Resolve a carrier binding for the PAC worker API."""

    return read_worker_session_claim(
        WorkerSessionBinding,
        lambda message: PacError(PAC_PRINCIPAL_UNVERIFIED, message),
    )
