from mobe.core.domain.messaging.inbox import (
    DeliveryCustodyCoordinator, DeliveryCustodyFacade, LocalFirstDeliveryTransport, MemoryDeliveryTransport,
)
from mobe.core.domain.messaging.inbox.links.io import CorrelatedInboxEventRouter
from tests.support.actor_hosts import new_actor_host


def open_member_inbox(state_dir, *, online_handler=None):
    database = state_dir / "inbox.sqlite3"
    transport = LocalFirstDeliveryTransport(
        MemoryDeliveryTransport(), origin_node="test-node", local_node_id="test-node", local_owner="test-owner",
    )
    coordinator = DeliveryCustodyCoordinator(
        database, transport, CorrelatedInboxEventRouter(), node_id="test-node", actor_host=new_actor_host(),
    )
    inbox = DeliveryCustodyFacade(coordinator, database)
    transport.bind_receiver(inbox.receive)
    if online_handler:
        transport.register_actor(online_handler)
    return inbox
