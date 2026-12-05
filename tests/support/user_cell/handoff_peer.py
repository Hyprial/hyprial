"""Isolated two-machine UC08 peer. Control uses JSON lines; message delivery uses Zenoh."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from mobe.core.app.application.wiring.transport import _WiringTransportMixin
from mobe.core.app.composition.cells.spaces import CellSpaces
from mobe.core.app.user_key.ipc import signer_for
from mobe.core.domain.cells.codec import decode, encode
from mobe.core.domain.cells.kinds.user.device import DeviceRecord, write_device_record
from mobe.core.domain.cells.kinds.user.interface import (
    DeviceEvent,
    DeviceRegistry,
    ReceivingDevice,
)
from mobe.core.domain.cells.model import CellBinding
from mobe.core.domain.cells.ports import CellIdentity, CellSpec
from mobe.core.domain.cells.runtime import CellCache, CellRuntime
from mobe.core.edge.adapters.storage.replicated_spaces import LocalOrgFs
from mobe.core.edge.adapters.transport.transport import (
    KeySpace,
    ZenohConfig,
    ZenohTransport,
)
from mobe.core.runtime.ports.interface import UserDeliveryRequest, UserDeliveryResult

SUB = "12345678-1234-4321-8123-123456789abc"
IDENTITY = CellIdentity(
    "user:u." + SUB, "https://issuer.example.org", "user:demo", home_bound=True
)
A = "d.11111111111141118111111111111111"
B = "d.22222222222242228222222222222222"


def policy(device, epoch):
    return ReceivingDevice(device, epoch, "work", "inbox")


class FixtureGateway:
    def __init__(self, root):
        self.effects = root / "gateway-effects.jsonl"
        self.lose_native_reply = False

    def send_chat(self, chat, text, *, idempotency_key):
        native = "posted-" + str(self.count() + 1)
        with self.effects.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps([idempotency_key, native]) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        if self.lose_native_reply:
            self.lose_native_reply = False
            raise TimeoutError("fixture disconnected after posting")
        return native

    def count(self):
        return (
            len(self.effects.read_text().splitlines()) if self.effects.exists() else 0
        )


class ObservedTransport:
    def __init__(self, session):
        self.session = session
        self.actions = []
        self.drop_next_reply = False

    def query(self, key, payload, **kwargs):
        self.actions.append(json.loads(payload)["action"])
        result = self.session.query(key, payload, **kwargs)
        if self.drop_next_reply and result:
            self.drop_next_reply = False
            return []
        return result


class Peer:
    def __init__(self, root, device, listen, connect):
        self.root, self.device = root, device
        self.gateway = FixtureGateway(root)
        route = SimpleNamespace(
            name="inbox", type="direct", native_id="fixture-private", nickname=None
        )
        channels = SimpleNamespace(
            gateways=(SimpleNamespace(name="work", routes=(route,)),)
        )
        self.app = SimpleNamespace(
            owner="demo",
            user_id=SUB,
            user_issuer=IDENTITY.issuer,
            state_dir=root,
            mobe_home=root,
            _route_lark_gateway=lambda config: self.gateway,
            load_persistent_configuration=lambda: SimpleNamespace(channels=channels),
        )
        write_device_record(
            root,
            DeviceRecord(
                "uc08-check",
                "demo",
                "nodekey:testserver",
                "nodekey:testclient",
                device_uid=device.removeprefix("d."),
                name="fixture",
            ),
        )
        (root / "settings.json").write_text(
            json.dumps({"userId": SUB, "owner": "demo"})
        )
        store = signer_for(self.app).store
        store.ensure()
        record = store.load_for_signing()
        self.event = DeviceEvent.sign(
            IDENTITY,
            device,
            1,
            "active",
            record.key_id,
            record.public_key,
            record.private_key,
        )
        self.net = ZenohTransport(
            ZenohConfig(listen=tuple(listen), connect=tuple(connect))
        )
        self.probe = self.net.declare_queryable(
            "mobe/fixture/uc08/" + device, lambda _: b"ready"
        )
        self.observed = ObservedTransport(self.net)
        self.keys = KeySpace()
        self.sender = _WiringTransportMixin._selected_user_sender(
            self.app, self.observed, self.keys
        )
        self.listener = None
        self.runtime = None

    def bind(self, events, replica=None):
        if self.listener:
            self.listener.close()
            self.listener = None
        if self.runtime:
            self.runtime.close()
        self.registry = DeviceRegistry(
            IDENTITY, [DeviceEvent.read(IDENTITY, row) for row in events]
        )
        cache = CellCache(self.root / "cells.sqlite3")
        if replica:
            cache.put(decode(replica), dirty=False)
        fs = LocalOrgFs(author=IDENTITY.writer)
        self.runtime = CellRuntime(
            fs=fs, spaces=CellSpaces(fs), cache=cache, identity=IDENTITY
        )
        self.app._cell_runtime = self.runtime
        self.app._cell_runtime_closed = False
        cell = self.runtime.ensure(
            CellSpec(
                kind="user",
                binding=CellBinding.subject("u." + SUB),
                members=self.registry.members(),
                params={"user.issuer": IDENTITY.issuer},
            )
        )
        self.service = _WiringTransportMixin._user_device_delivery(
            self.app, lambda: self.registry
        )
        self.listener = self.service.listen(self.net, self.keys)
        return encode(cell)

    def request(self, key):
        return UserDeliveryRequest(
            "message-" + key,
            key,
            IDENTITY.authority,
            "fixture-sender",
            "hello",
            "conversation",
        )

    def run(self, command):
        action = command["action"]
        if action == "identity":
            return {"hostname": socket.gethostname(), "event": self.event.wire()}
        if action == "connected":
            return any(
                sample.payload == b"ready"
                for sample in self.net.get("mobe/fixture/uc08/" + A, timeout=0.3)
            )
        if action == "bind":
            return self.bind(command["events"], command.get("replica"))
        if action == "approve":
            return self.service.approve_initial(policy(A, 1), expect_revision=1)
        if action == "select":
            return encode(
                self.service.select_initial(
                    policy(A, 1), command["approvals"], expect_revision=1
                )
            )
        if action == "send":
            self.observed.drop_next_reply = command.get("drop", False)
            result = self.sender.deliver(
                self.service._cell(), self.registry, self.request(command["key"])
            )
            return {"result": asdict(result), "actions": self.observed.actions[:]}
        if action == "lose-native":
            self.gateway.lose_native_reply = True
        elif action == "recover":
            request = self.request(command["key"])
            index = dict(
                json.loads(row) for row in self.gateway.effects.read_text().splitlines()
            )

            def query(original):
                native = index.get(original.operation_key)
                return (
                    UserDeliveryResult(
                        original.message_id, True, native_message_id=native
                    )
                    if native
                    else None
                )

            return asdict(self.service.receiver.reconcile(request, query))
        elif action == "offer":
            return self.service.offer(policy(B, 2), expect_revision=2)
        elif action == "release":
            return self.service.release(
                policy(B, 2), command["ready"], expect_revision=2
            )
        elif action == "accept":
            return encode(self.service.accept(command["transfer"]))
        elif action == "count":
            return self.gateway.count()
        elif action == "close":
            if self.listener:
                self.listener.close()
            if self.runtime:
                self.runtime.close()
            self.probe.close()
            self.net.close()
        else:
            raise ValueError("unknown fixture command")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--device", choices=(A, B), required=True)
    parser.add_argument("--listen", action="append", default=[])
    parser.add_argument("--connect", action="append", default=[])
    args = parser.parse_args()
    if (
        os.environ.get("MOBE_HOME") != str(args.state)
        or os.environ.get("MOBE_PEER_DISCOVERY") != "0"
    ):
        parser.error("set an isolated MOBE_HOME and disable discovery")
    peer = Peer(args.state, args.device, args.listen, args.connect)
    for line in sys.stdin:
        command = json.loads(line)
        try:
            result = {"ok": True, "value": peer.run(command)}
        except Exception as exc:
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(result), flush=True)
        if command["action"] == "close":
            return


if __name__ == "__main__":
    main()
