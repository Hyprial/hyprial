"""Organization membership declarations beside the shared public org surface."""

from .context import CONTEXT_BINDINGS

MEMBERSHIP_BINDINGS = (
    *CONTEXT_BINDINGS,
)

__all__ = ["MEMBERSHIP_BINDINGS"]
