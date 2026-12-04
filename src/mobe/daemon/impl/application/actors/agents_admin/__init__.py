"""Cluster package for the agents admin application surface."""

from mobe.daemon.impl.application.actors.agents_admin.registry_ops import _AgentRegistryOpsMixin
from mobe.daemon.impl.application.actors.agents_admin.adapters import _AdapterAdminMixin
from mobe.daemon.impl.application.actors.agents_admin.migration import _AgentMigrationMixin
from mobe.daemon.impl.application.actors.agents_admin.destroys import _AgentDestroyMixin
from mobe.daemon.impl.application.actors.agents_admin.readiness import _AgentReadinessMixin

class _AgentRegistryOpsComposite(
    _AgentRegistryOpsMixin,
    _AdapterAdminMixin,
    _AgentMigrationMixin,
    _AgentDestroyMixin,
    _AgentReadinessMixin,
):
    """Composition of the cluster's parts."""

