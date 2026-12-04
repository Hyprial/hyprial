"""DeliveryCustody mixins."""
from mobe.core.domain.messaging.inbox.actor.custody.lifecycle import DeliveryCustodyLifecycleMixin
from mobe.core.domain.messaging.inbox.actor.custody.submit import DeliveryCustodySubmitMixin
from mobe.core.domain.messaging.inbox.actor.custody.outcomes import DeliveryCustodyOutcomesMixin
from mobe.core.domain.messaging.inbox.actor.custody.retry import DeliveryCustodyRetryMixin
from mobe.core.domain.messaging.inbox.actor.custody.notices import DeliveryCustodyNoticesMixin
from mobe.core.domain.messaging.inbox.actor.custody.progress import DeliveryCustodyProgressMixin


class DeliveryCustody(
    DeliveryCustodyLifecycleMixin,
    DeliveryCustodySubmitMixin,
    DeliveryCustodyOutcomesMixin,
    DeliveryCustodyRetryMixin,
    DeliveryCustodyNoticesMixin,
    DeliveryCustodyProgressMixin,
):
    """One actor generation owning every durable delivery mutation it accepts."""
