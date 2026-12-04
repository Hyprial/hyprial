"""Cluster package for the status application surface."""

from mobe.core.app.application.messaging.status.views import _StatusViewsMixin
from mobe.core.app.application.messaging.status.snapshots import _WorkerSnapshotMixin

class _StatusViewsComposite(
    _StatusViewsMixin,
    _WorkerSnapshotMixin,
):
    """Composition of the cluster's parts."""

