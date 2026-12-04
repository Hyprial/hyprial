"""Shared verified-identity and selected-home helpers for workflow CLI work."""

from __future__ import annotations

import os
from pathlib import Path


from mobe.identity import PAC_OWNER_UNKNOWN, PAC_PRINCIPAL_UNVERIFIED, PacError
from mobe.kernel import canonical_user_uri


def state_dir() -> Path:
    configured = os.environ.get("HARNESS_STATE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    from mobe.kernel import configured_mobe_home

    home, _source = configured_mobe_home()
    return home / "state"


def actor_owner() -> str:
    from mobe.daemon import resolve_node_owner
    from mobe.kernel import configured_mobe_home

    home, _source = configured_mobe_home()
    try:
        return canonical_user_uri(resolve_node_owner(mobe_home=home))
    except ValueError as error:
        raise PacError(PAC_OWNER_UNKNOWN, str(error)) from error


def check_actor_claim(actor_claim: str | None, verified: str) -> None:
    if actor_claim is not None and actor_claim != verified:
        raise PacError(
            PAC_PRINCIPAL_UNVERIFIED,
            f"--actor {actor_claim!r} disagrees with the verified acting "
            f"principal {verified!r}; the workflow surface trusts the verified identity",
            {"claimed": actor_claim, "verified": verified},
        )
