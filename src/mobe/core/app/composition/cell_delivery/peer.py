"""Address one receiving device, retaining the original operation across retries."""

import json
from dataclasses import asdict, replace

from mobe.core.domain.cells.kinds.user.interface import (
    ReceivingDevice,
    operation_identity,
)
from mobe.core.domain.cells.kinds.user.interface import sign_device_proof as sign
from mobe.core.domain.cells.kinds.user.interface import verify_device_proof as verify
from mobe.core.edge.adapters.storage.user_delivery.interface import OutboundAttempts
from mobe.core.runtime.ports.interface import (
    HandoffError,
    UserDeliveryRequest,
    UserDeliveryResult,
)
from mobe.kernel import ipc_errors

_PURPOSE = "mobe-user-delivery-receipt-v1"


def _key(keys, owner, device):
    return f"{keys.prefix}/user-device/{keys.encode_identity(owner)}/{keys.encode_identity(device)}"


def _header(owner, device, fingerprint, reply):
    return {
        "purpose": _PURPOSE,
        "authority": owner,
        "device": device,
        "fingerprint": fingerprint,
        "result": reply,
    }


class SelectedDeviceEndpoint:
    def __init__(self, session, keys, service):
        self.service = service
        owner = service.receiver.registry.identity.authority
        self.key = _key(keys, owner, service.receiver.device)
        self.registration = session.declare_query_handler(self.key, self._answer)

    def _answer(self, selector, payload):
        if not payload:
            return
        try:
            frame = json.loads(payload)
            request = UserDeliveryRequest(**frame["request"])
            action = frame["action"]
            if action == "push":
                cell = self.service._cell()
                policy = ReceivingDevice.from_cell(cell)
                if policy is None or policy.document() != frame["destination"]:
                    return
                result = self.service.receiver.deliver(cell, request)
            elif action == "receipt":
                result = self.service.receipt(request)
            else:
                return
            reply = asdict(result)
            receiver = self.service.receiver
            _, fingerprint = operation_identity(request)
            header = _header(request.owner, receiver.device, fingerprint, reply)
            proof = sign(
                receiver.registry, receiver.device, self.service._key(), header
            )
            yield self.key, json.dumps({"reply": reply, "proof": proof}).encode()
        except (TypeError, ValueError, KeyError):
            return

    def close(self):
        self.registration.close()


class SelectedDeviceSender:
    def __init__(self, session, keys, attempts, *, timeout=3.0):
        self.session = session
        self.keys = keys
        self.attempts = attempts
        self.timeout = timeout

    def deliver(
        self, cell, registry, request: UserDeliveryRequest
    ) -> UserDeliveryResult:
        policy = ReceivingDevice.from_cell(cell)
        if (
            policy is None
            or cell.retired
            or registry.identity.authority != request.owner
            or cell.authority != request.owner
            or not registry.identity.home_bound
            or cell.params["user.issuer"] != registry.identity.issuer
            or registry.state(policy.device) != "active"
        ):
            raise HandoffError("no admitted receiving device for this owner")
        operation, fingerprint = operation_identity(request)
        first, original, stored = self.attempts.reserve(
            operation, fingerprint, policy.document()
        )
        if stored:
            return replace(UserDeliveryResult(**stored), duplicate=True)
        destinations = [("push" if first else "receipt", original)]
        if not first and original["device"] != policy.device:
            destinations.append(("receipt", policy.document()))
        for action, destination in destinations:
            result = self._query(action, destination, registry, request, fingerprint)
            if result is not None and (result.accepted or result.definitely_not_sent):
                return UserDeliveryResult(
                    **self.attempts.settle(operation, fingerprint, asdict(result))
                )
        return UserDeliveryResult(
            request.message_id, False, code=ipc_errors.SUBMIT_OUTCOME_UNKNOWN
        )

    def _query(self, action, destination, registry, request, fingerprint):
        key = _key(self.keys, request.owner, destination["device"])
        body = {
            "action": action,
            "request": asdict(request),
            "destination": destination,
        }
        try:
            samples = self.session.query(
                key, json.dumps(body).encode(), timeout=self.timeout, all_replies=True
            )
        except (ConnectionError, TimeoutError):
            return None
        for sample in samples:
            try:
                frame = json.loads(sample.payload)
                reply = frame["reply"]
                verify(
                    registry,
                    destination["device"],
                    frame["proof"],
                    _header(request.owner, destination["device"], fingerprint, reply),
                )
                result = UserDeliveryResult(**reply)
                if result.message_id == request.message_id:
                    return result
            except (TypeError, KeyError, ValueError):
                continue
        return None


def compose_selected_sender(state_dir, session, keys):
    return SelectedDeviceSender(
        session, keys, OutboundAttempts(state_dir / "user-push-attempts.sqlite3")
    )
