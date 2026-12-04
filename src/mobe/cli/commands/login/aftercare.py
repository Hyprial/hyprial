"""Login's best-effort follow-ups: invite pickup."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mobe.cli.commands.common.services import get_services
from mobe.cli.commands.common.support import JsonObject


def _pickup_org_invites_after_login(
    home: Path, *, json_output: bool, services: Any = None
) -> JsonObject:
    """One best-effort per-invite pickup after a verified login (§5.3, A2)."""
    from mobe.cli.commands.login.invites import invite_confirmer
    from mobe.cli.commands.org.member.render import join_progress
    from mobe.core.app.invites import pending as pending_module
    from mobe.core.app.invites.join import invite_request

    active_services = get_services() if services is None else services
    return pending_module.pickup_after_login(
        home,
        request=invite_request(
            active_services.runtime, announce=join_progress(json_output=json_output)
        ),
        confirm=invite_confirmer(active_services, json_output=json_output),
    )
