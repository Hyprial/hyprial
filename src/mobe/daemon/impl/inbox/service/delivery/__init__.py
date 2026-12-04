"""Inbox service delivery mixins."""
from mobe.daemon.impl.inbox.service.delivery.receive import InboxServiceReceiveMixin
from mobe.daemon.impl.inbox.service.delivery.retry import InboxServiceRetryMixin
from mobe.daemon.impl.inbox.service.delivery.outbox import InboxServiceOutboxMixin
from mobe.daemon.impl.inbox.service.delivery.notices import InboxServiceNoticesMixin
from mobe.daemon.impl.inbox.service.delivery.system_notices import InboxServiceSystemNoticesMixin
from mobe.daemon.impl.inbox.service.delivery.bodies import InboxServiceBodiesMixin


class InboxServiceDeliveryMixin(
    InboxServiceReceiveMixin,
    InboxServiceRetryMixin,
    InboxServiceOutboxMixin,
    InboxServiceNoticesMixin,
    InboxServiceSystemNoticesMixin,
    InboxServiceBodiesMixin,
):
    """Combined delivery behavior for InboxService."""
