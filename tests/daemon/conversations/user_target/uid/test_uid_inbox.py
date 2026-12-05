"""UC07 exercises the internal recipient selection and durable Messaging path."""

import json

import pytest

from mobe.core.app.identity.impl.alias_resolver import (
    AliasResolver, PeopleDirectoryAliasSource, StaticAliasSource, VerifiedPeopleBinding,
)
from mobe.kernel import DaemonRequestError, ipc_errors
from tests.daemon.conversations.bypass.bypass_support import boot, settle, stored
from tests.support.golden.app import ADAPTER, ALPHA, OWNER, OWNER_UID, golden_daemon as golden_daemon

ISSUER = "https://issuer.test"
TARGET = "user:u." + OWNER_UID


def _pin(app, monkeypatch, owner=OWNER):
    monkeypatch.setattr(app, "owner", owner)
    monkeypatch.setattr(app, "user_issuer", ISSUER)
    settings = app.mobe_home / "settings.json"
    data = json.loads(settings.read_text()) if settings.exists() else {}
    data.update(owner=owner, userId=OWNER_UID, identityMode="casdoor", identityIssuer=ISSUER,
                homeAccount={"issuer": ISSUER, "owner": owner, "userId": OWNER_UID})
    settings.write_text(json.dumps(data))
    return settings


def _params(key):
    return {"from": ALPHA, "message": "hello", "summary": "hello", "idempotencyKey": key}


def test_durable_local_receipt_and_history_survive_owner_rename(golden_daemon, monkeypatch):
    booted = boot(golden_daemon, monkeypatch)
    app = booted.app
    _pin(app, monkeypatch)

    def send(selection, key):
        return app._send_local_user_message(selection, {**_params(key), "from": f"adapter:lark:{ADAPTER}"})

    first = send(OWNER, "same-operation")
    entry, = first["deliveries"]
    assert entry["target"] == TARGET and entry["accepted"] and not entry["queued"]
    assert "pushed" not in entry
    assert stored(app, entry["messageId"])["inbox"]["recipient"] == TARGET
    assert settle(booted).sources(entry["messageId"]) == ["inbox", "sender_copies"]
    assert not app._inbox.pending_messages(TARGET)

    _pin(app, monkeypatch, "renamed")
    for choice in ("renamed", TARGET):
        replay = send(choice, "same-operation")
        assert replay["deliveries"] == first["deliveries"]
    second = send("renamed", "another-operation")
    assert second["conversationId"] == first["conversationId"]
    assert second["messageId"] != first["messageId"]
    with pytest.raises(DaemonRequestError) as error:
        app._send_local_user_message(OWNER, _params("old-name"))
    assert error.value.code == ipc_errors.TARGET_UNRESOLVED
    assert not booted.daemon.user_delivery.requests


@pytest.mark.parametrize("choice", ["guest-12345678", "user:u.invalid", "user:u.ou_" + "a" * 32, "user:op"])
def test_unresolved_selection_has_no_delivery(golden_daemon, monkeypatch, choice):
    booted = boot(golden_daemon, monkeypatch)
    _pin(booted.app, monkeypatch)
    peer = PeopleDirectoryAliasSource(
        lambda: [{"user": choice}], verify=lambda row: VerifiedPeopleBinding(choice, OWNER_UID),
    )
    monkeypatch.setattr(booted.app, "_alias_resolver", AliasResolver(StaticAliasSource(), sources=[peer]))
    with pytest.raises(DaemonRequestError) as error:
        booted.app._send_local_user_message(choice, _params("refused"))
    assert error.value.code == ipc_errors.TARGET_UNRESOLVED
    assert not booted.daemon.user_delivery.requests
    assert not booted.app._inbox.pending_messages(TARGET)


def test_two_verified_subjects_with_same_name_are_ambiguous(golden_daemon, monkeypatch):
    booted = boot(golden_daemon, monkeypatch)
    app = booted.app
    _pin(app, monkeypatch)
    peer = PeopleDirectoryAliasSource(lambda: [{"user": OWNER}],
                                     verify=lambda row: VerifiedPeopleBinding(OWNER, "ou_" + "d" * 32))
    monkeypatch.setattr(app, "_alias_resolver", AliasResolver(StaticAliasSource(), sources=[peer]))
    with pytest.raises(DaemonRequestError) as error:
        app._send_local_user_message(OWNER, _params("ambiguous"))
    assert error.value.code == ipc_errors.AMBIGUOUS_TARGET
    assert not booted.daemon.user_delivery.requests
    assert not app._inbox.pending_messages(TARGET)


@pytest.mark.parametrize(("field", "value"), [("issuer", "https://other.test"),
                                             ("userId", "ou_" + "c" * 32), ("owner", "other")])
def test_pinned_identity_mismatch_refuses_even_an_exact_uid(golden_daemon, monkeypatch, field, value):
    booted = boot(golden_daemon, monkeypatch)
    app = booted.app
    settings = _pin(app, monkeypatch)
    data = json.loads(settings.read_text())
    data["homeAccount"][field] = value
    settings.write_text(json.dumps(data))
    with pytest.raises(DaemonRequestError) as error:
        app._send_local_user_message(TARGET, _params("wrong-pin"))
    assert error.value.code == ipc_errors.TARGET_UNRESOLVED
    assert not booted.daemon.user_delivery.requests
    assert not app._inbox.pending_messages(TARGET)


def test_public_send_cannot_select_the_internal_uid_path(golden_daemon, monkeypatch):
    booted = boot(golden_daemon, monkeypatch)
    _pin(booted.app, monkeypatch)
    answer = booted.app.handle("message.send", {**_params("public"), "to": [TARGET]})
    assert answer["deliveries"][0]["target"] == TARGET
    assert booted.daemon.user_delivery.requests or not answer["ok"]
    assert not booted.app._inbox.pending_messages(TARGET)
