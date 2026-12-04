"""Durable inbox SQLite state machine."""
from mobe.core.domain.messaging.inbox.service.core import InboxServiceCoreMixin
from mobe.core.domain.messaging.inbox.service.delivery import InboxServiceDeliveryMixin
from mobe.core.domain.messaging.inbox.service.projection import InboxServiceProjectionMixin
from mobe.core.domain.messaging.inbox.service.state import ConsumptionState
from mobe.core.domain.messaging.inbox.service.policy import RetryPolicy
from mobe.core.domain.messaging.inbox.service.delivery.notices import _ExpiredSenderNotice, _bare_sender


class InboxService(
    InboxServiceCoreMixin,
    InboxServiceDeliveryMixin,
    InboxServiceProjectionMixin,
):
    """Durable inbox SQLite state machine."""


__all__ = ["InboxService", "ConsumptionState", "RetryPolicy", "_ExpiredSenderNotice", "_bare_sender"]
