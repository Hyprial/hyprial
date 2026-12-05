"""Agent runtime capabilities used by lifecycle callers."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .desired_state.documents import (
        HarnessMemberOwnerConflict as HarnessMemberOwnerConflict,
        StoppedHarnessSuperseded as StoppedHarnessSuperseded,
        check_harness_member_owner as check_harness_member_owner,
    )

_EXPORTS = {
    "HarnessMemberOwnerConflict": ("mobe.core.runtime.agent.desired_state.documents", "HarnessMemberOwnerConflict"),
    "StoppedHarnessSuperseded": ("mobe.core.runtime.agent.desired_state.documents", "StoppedHarnessSuperseded"),
    "check_harness_member_owner": ("mobe.core.runtime.agent.desired_state.documents", "check_harness_member_owner"),
}

__all__ = ["HarnessMemberOwnerConflict", "StoppedHarnessSuperseded", "check_harness_member_owner"]


def __getattr__(name: str):
    try:
        _, symbol = _EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module

    value = getattr(import_module("mobe.core.runtime.agent.desired_state.documents"), symbol)
    globals()[name] = value
    return value
