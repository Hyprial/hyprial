"""UC01 records the existing installation for the manual UC09 cutover rehearsal."""

from __future__ import annotations

import json
import re
from pathlib import Path

from mobe.core.edge.adapters.platform.lark.outbound.sdk_base import LarkSdkError
from mobe.core.edge.adapters.storage.user_delivery_ledger import UserDeliveryLedger
from mobe.core.domain.messaging.user_delivery.ports import UserDeliveryRequest
from mobe.core.domain.messaging.user_delivery.receiver import ReceiverUserDelivery
from mobe.identity import UserStore, read_home_binding
from tests.daemon.acceptance.acceptance_support import send
from tests.daemon.conversations.bypass.bypass_support import settle, stored
from tests.daemon.conversations.user_target.user_target_support import (
    boot_with_user_agent,
)
from tests.support.golden.app import (
    ADAPTER,
    ALPHA,
    OWNER,
    OWNER_USER,
    golden_daemon as golden_daemon,
)
from tests.support.identity.cell_push import bind_user_agent, fail_chats

from .installed_home import installed_grants, installed_identity


SAMPLES = Path(__file__).resolve().parents[3] / "fixtures" / "user_cell" / "uc01"


def check_sample(name: str, actual: dict) -> None:
    assert actual == json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def test_delivered_installation(golden_daemon, monkeypatch) -> None:
    booted = boot_with_user_agent(golden_daemon, monkeypatch)
    app = booted.app
    inventory = installed_identity(app.mobe_home)
    inventory["effectiveGrantIds"] = installed_grants(app.mobe_home)
    normal = app.handle("agent.list", {})["agents"]
    inclusive = app.handle("agent.list", {"includeUserAgent": True})["agents"]
    inventory["registry"] = {
        "visible": sorted(r["actor"] for r in normal),
        "includingHidden": sorted(r["actor"] for r in inclusive),
        "userAgents": [
            {"actor": r["actor"], "userActor": r["userActor"]}
            for r in inclusive
            if r.get("userAgent")
        ],
    }
    bind_user_agent(app, ADAPTER)
    answer = send(app, ALPHA, OWNER_USER, "uc01-delivered")
    [delivery] = answer["deliveries"]
    message_id = answer["messageId"]
    assert delivery["messageId"] == message_id
    assert delivery["conversationId"] == answer["conversationId"]
    rows = stored(app, message_id)
    [push] = booted.logs.named("send.user_push")
    assert push["messageId"] == message_id
    check_sample(
        "delivered",
        {
            "inventory": inventory,
            "request": {
                "from": ALPHA,
                "to": [OWNER_USER],
                "idempotencyKey": "key-uc01-delivered",
            },
            "delivery": {
                key: delivery[key]
                for key in (
                    "target",
                    "messageId",
                    "conversationId",
                    "accepted",
                    "queued",
                    "pushed",
                    "via",
                )
            },
            "queues": {
                name: {"sender": row["sender"], "recipient": row["recipient"]}
                for name, row in rows.items()
            },
            "historySources": settle(booted).sources(message_id),
            "perTarget": push["targets"],
        },
    )


def test_unknown_push_reopens_original_receipt(golden_daemon, monkeypatch) -> None:
    booted = boot_with_user_agent(golden_daemon, monkeypatch)
    app = booted.app
    bind_user_agent(app, ADAPTER)
    fail_chats(
        booted.daemon.gateway,
        monkeypatch,
        {"oc_dm_chat": LarkSdkError("no message id")},
    )
    path = app.mobe_home / "state" / "user-deliveries.json"
    request = UserDeliveryRequest(
        message_id="m-uc01-unknown",
        idempotency_key="uc01-unknown",
        owner=OWNER,
        sender="agent:peer:node-2:helper",
        message="sample",
        conversation_id="conv-uc01-unknown",
    )
    first = ReceiverUserDelivery(
        node_id=app.node_id,
        owns=app._accepts_owner_copy,
        ledger=UserDeliveryLedger(path),
        owner_push=app._push_owner_copy,
    )
    result = first.handle(request)
    reopened = UserDeliveryLedger(path)
    assert (
        reopened.by_message_id(request.message_id)
        == result
        == reopened.get(request.idempotency_key)
    )
    replay = ReceiverUserDelivery(
        node_id=app.node_id,
        owns=app._accepts_owner_copy,
        ledger=reopened,
        owner_push=app._push_owner_copy,
    ).handle(request)
    [push] = booted.logs.named("send.user_push")
    assert (
        push["messageId"]
        == replay.message_id
        == result.message_id
        == request.message_id
    )
    check_sample(
        "unknown",
        {
            "request": {
                "from": request.sender,
                "target": OWNER_USER,
                "conversationId": request.conversation_id,
                "idempotencyKey": request.idempotency_key,
                "messageId": request.message_id,
            },
            "receipt": {
                "accepted": result.accepted,
                "code": result.code,
                "definitelyNotSent": result.definitely_not_sent,
                "nativeMessageId": result.native_message_id,
                "replayDuplicate": replay.duplicate,
            },
            "pushAttempts": len(booted.daemon.gateway.calls),
            "perTarget": push["targets"],
            "queueTables": sorted(stored(app, result.message_id)),
        },
    )


def test_guest_has_no_trusted_home_binding(tmp_path) -> None:
    home = tmp_path / "guest-home"
    home.mkdir(mode=0o700)
    store_path = home / "state" / "users.sqlite3"
    users = UserStore(store_path, mobe_home=home)
    try:
        created = users.add_user(kind="guest", nickname=OWNER, confirmed_by=OWNER)
    finally:
        users.close()
    users = UserStore(store_path, mobe_home=home)
    try:
        guest = users.get_user(created.user_key)
        assert guest is not None and re.fullmatch(r"guest-[0-9a-f]{8}", guest.user_key)
        check_sample(
            "guest",
            {
                "kind": guest.kind,
                "nickname": guest.nickname,
                "owner": guest.owner,
                "keyShape": "guest-<8 hex>",
                "homeBinding": read_home_binding(home),
            },
        )
    finally:
        users.close()
