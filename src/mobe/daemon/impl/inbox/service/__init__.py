"""Durable inbox SQLite state machine."""
from mobe.daemon.impl.inbox.service.core import InboxServiceCoreMixin
from mobe.daemon.impl.inbox.service.delivery import InboxServiceDeliveryMixin
from mobe.daemon.impl.inbox.service.projection import InboxServiceProjectionMixin
from mobe.daemon.impl.inbox.service.state import ConsumptionState
from mobe.daemon.impl.inbox.service.policy import RetryPolicy
from mobe.daemon.impl.inbox.service.delivery.notices import _ExpiredSenderNotice, _bare_sender


class InboxService(
    InboxServiceCoreMixin,
    InboxServiceDeliveryMixin,
    InboxServiceProjectionMixin,
):
    """Durable inbox SQLite state machine."""


__all__ = ["InboxService", "ConsumptionState", "RetryPolicy", "_ExpiredSenderNotice", "_bare_sender"]
