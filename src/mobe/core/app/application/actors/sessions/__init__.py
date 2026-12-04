"""Cluster package for the sessions application surface."""

from mobe.core.app.application.actors.sessions.routes import _SessionRoutesMixin
from mobe.core.app.application.actors.sessions.registry import _SessionRegistryMixin

class _SessionRoutesComposite(
    _SessionRoutesMixin,
    _SessionRegistryMixin,
):
    """Composition of the cluster's parts."""

