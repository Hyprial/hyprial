"""Receiver policy for handing an owned message to its configured push target."""

from __future__ import annotations

import threading
from collections.abc import Callable

from hyprial.kernel import ipc_errors
from hyprial.daemon.impl.delivery.user.ports import UserDeliveryReceipts, UserDeliveryRequest, UserDeliveryResult


NO_USER_AGENT_TARGET_MESSAGE = (
    "目标用户接收机上的 user agent cell 没有推送目标；消息未推送。请在其接收机上运行 "
    "hyprial agent cell show hyprial-user，为它加入 adapter 成员后用 hyprial agent cell apply 写回"
)


class ReceiverUserDelivery:
    """Hand an owned person's delivery to this node's owner push (the user agent cell)."""

    def __init__(
        self,
        *,
        node_id: str,
        ledger: UserDeliveryReceipts,
        owns: Callable[[str], bool],
        owner_push: (
            Callable[[UserDeliveryRequest], UserDeliveryResult | None] | None
        ) = None,
        logger: Callable[..., None] | None = None,
    ) -> None:
        self.node_id = node_id
        self._owns = owns
        self.ledger = ledger
        self.owner_push = owner_push
        self.logger = logger
        self._lock = threading.RLock()

    def owns(self, owner: str) -> bool:
        return self._owns(owner)

    def handle(self, request: UserDeliveryRequest) -> UserDeliveryResult:
        with self._lock:
            return self._handle_owned(request)

    def _handle_owned(self, request: UserDeliveryRequest) -> UserDeliveryResult:
        result = self._deliver_unrecorded(request)
        return self.ledger.record(request.idempotency_key, result)

    def _deliver_unrecorded(self, request: UserDeliveryRequest) -> UserDeliveryResult:
        """Stateless flow used after UserDeliveryActor claims the idempotency key."""

        previous = self.ledger.get(request.idempotency_key)
        if previous is not None:
            duplicate = self.ledger.mark_duplicate(request.idempotency_key)
            assert duplicate is not None
            return duplicate
        pushed = (
            self.owner_push(request)
            if self.owner_push is not None and self.owns(request.owner)
            else None
        )
        if pushed is None:
            return self._refusal(
                request, code=ipc_errors.TARGET_UNRESOLVED, message=NO_USER_AGENT_TARGET_MESSAGE
            )
        self._log_path("user-delivery.proxy", request, accepted=pushed.accepted)
        return pushed

    def _log_path(
        self, event: str, request: UserDeliveryRequest, **fields: object
    ) -> None:
        if self.logger is None:
            return
        self.logger(
            "info",
            event,
            messageId=request.message_id,
            conversationId=request.conversation_id,
            sender=request.sender,
            owner=request.owner,
            **fields,
        )

    def _refusal(
        self, request: UserDeliveryRequest, *, code: str, message: str,
        definitely_not_sent: bool = True,
    ) -> UserDeliveryResult:
        return UserDeliveryResult(
            message_id=request.message_id,
            accepted=False,
            code=code,
            message=message,
            definitely_not_sent=definitely_not_sent,
        )
