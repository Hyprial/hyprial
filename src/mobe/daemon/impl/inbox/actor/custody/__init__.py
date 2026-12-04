"""DeliveryCustody mixins."""
from mobe.daemon.impl.inbox.actor.custody.lifecycle import DeliveryCustodyLifecycleMixin
from mobe.daemon.impl.inbox.actor.custody.submit import DeliveryCustodySubmitMixin
from mobe.daemon.impl.inbox.actor.custody.outcomes import DeliveryCustodyOutcomesMixin
from mobe.daemon.impl.inbox.actor.custody.retry import DeliveryCustodyRetryMixin
from mobe.daemon.impl.inbox.actor.custody.notices import DeliveryCustodyNoticesMixin
from mobe.daemon.impl.inbox.actor.custody.progress import DeliveryCustodyProgressMixin


class DeliveryCustody(
    DeliveryCustodyLifecycleMixin,
    DeliveryCustodySubmitMixin,
    DeliveryCustodyOutcomesMixin,
    DeliveryCustodyRetryMixin,
    DeliveryCustodyNoticesMixin,
    DeliveryCustodyProgressMixin,
):
    """One actor generation owning every durable delivery mutation it accepts."""
