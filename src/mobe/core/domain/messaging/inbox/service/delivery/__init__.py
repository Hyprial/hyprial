"""Inbox service delivery mixins."""
from mobe.core.domain.messaging.inbox.service.delivery.receive import InboxServiceReceiveMixin
from mobe.core.domain.messaging.inbox.service.delivery.retry import InboxServiceRetryMixin
from mobe.core.domain.messaging.inbox.service.delivery.outbox import InboxServiceOutboxMixin
from mobe.core.domain.messaging.inbox.service.delivery.notices import InboxServiceNoticesMixin
from mobe.core.domain.messaging.inbox.service.delivery.system_notices import InboxServiceSystemNoticesMixin
from mobe.core.domain.messaging.inbox.service.delivery.bodies import InboxServiceBodiesMixin


class InboxServiceDeliveryMixin(
    InboxServiceReceiveMixin,
    InboxServiceRetryMixin,
    InboxServiceOutboxMixin,
    InboxServiceNoticesMixin,
    InboxServiceSystemNoticesMixin,
    InboxServiceBodiesMixin,
):
    """Combined delivery behavior for InboxService."""
