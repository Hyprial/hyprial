"""AgentSessionDomains: the agent/session actor domain facade composed at daemon startup."""

from __future__ import annotations

from pathlib import Path

from mobe.core.edge.adapters.provider.magpie.interface import MagpieAccounts, MagpieManagement, MagpieProvider
from mobe.core.runtime.ports import ModelProviderPort

from .events import (  # noqa: F401
    CorrelatedDomainEvents,
    DomainCommandError,
    _AGENT_RECEIPT_NAMESPACE,
    _EventT,
    _check_domain_receipt,
)
from .domains import (  # noqa: F401
    AgentSessionDomains,
    _import_legacy_session_agents,
)
from .ports import (  # noqa: F401
    LarkDesiredStatePort,
    LarkPortClient,
    lark_human_alarm_legs,
)
from .harness_ports import (  # noqa: F401
    HarnessPortClient,
)
from .views import (  # noqa: F401
    AgentDirectoryFacade,
    AgentIdentityProjectionView,
    AgentLivenessProjectionFacade,
    _agent,
    _binding,
    _capability_pairs,
    _harness_pairs,
    harness_launch_projection,
)

def build_model_provider(state_dir: Path) -> ModelProviderPort:
    """Create the runtime port without starting a service or opening credentials."""
    return MagpieProvider(state_dir / "model-provider")


def build_provider_accounts(state_dir: Path) -> MagpieAccounts:
    return MagpieAccounts(MagpieManagement(MagpieProvider(state_dir / "model-provider")))


__all__ = [
    "build_provider_accounts",
    "build_model_provider",
    "AgentSessionDomains", "AgentDirectoryFacade", "AgentIdentityProjectionView",
    "AgentLivenessProjectionFacade", "CorrelatedDomainEvents", "DomainCommandError",
    "HarnessPortClient", "LarkDesiredStatePort", "LarkPortClient", "harness_launch_projection",
    "lark_human_alarm_legs",
]
