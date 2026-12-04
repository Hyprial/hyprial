"""Cluster package for the wiring application surface."""

from mobe.core.app.application.wiring.transport import _WiringTransportMixin
from mobe.core.app.application.wiring.services import _WiringServicesMixin

class _WiringTransportComposite(
    _WiringTransportMixin,
    _WiringServicesMixin,
):
    """Composition of the cluster's parts."""

