from copy import deepcopy

import pytest

from mobe.core.edge.adapters.provider.magpie.accounts import MagpieAccounts
from mobe.core.runtime.ports import ModelProviderError


class Management:
    def __init__(self):
        self.row = {
            "id": "vendor",
            "off": False,
            "keyList": [
                {"id": key, "on": True, "masked": "private"} for key in ("one", "two")
            ],
            "account": {
                "agent": "subscription",
                "logins": [
                    {"user": user, "on": True, "token": "private"}
                    for user in ("alice", "bob")
                ],
            },
            "headers": {"Authorization": "private"},
        }
        self.calls = []

    def request(self, path, body=None):
        self.calls.append((path, body))
        if path == "providers":
            return {"providers": [deepcopy(self.row)]}
        if path == "keys/remove":
            assert body == {"id": "vendor", "ref": "two"}
            self.row["keyList"].pop()
        elif path == "login/forget":
            assert body == {"agent": "subscription", "user": "bob"}
            self.row["account"]["logins"].pop()
        elif path == "signin":
            assert body == {"agent": "subscription"}
            return {
                "id": "flow-1",
                "state": "waiting",
                "url": "https://example.test/device",
                "code": "AB-CD",
                "proxy": "private",
                "error": "private",
            }
        elif path == "keys/import":
            assert body == {"id": "vendor", "key": "synthetic-input"}
            return {"added": 1, "headers": {"Authorization": "private"}}
        else:
            assert path == "signin/flow-1/cancel"
        return {}


def test_list_projects_only_account_references_and_enabled_state():
    accounts = MagpieAccounts(Management())
    assert accounts.list_accounts() == {
        "providers": [
            {
                "provider": "vendor",
                "enabled": True,
                "keys": [{"keyId": key, "enabled": True} for key in ("one", "two")],
                "accounts": [
                    {"accountId": user, "enabled": True} for user in ("alice", "bob")
                ],
            }
        ]
    }


@pytest.mark.parametrize(
    ("field", "removed", "remaining"),
    [
        ("keyId", "two", "one"),
        ("accountId", "bob", "alice"),
    ],
)
def test_remove_targets_one_entry_and_reads_back(field, removed, remaining):
    management = Management()
    accounts = MagpieAccounts(management)
    target = {"provider": "vendor", field: removed}
    assert accounts.logout(**target) == {**target, "state": "removed"}
    assert management.calls[0] == management.calls[-1] == ("providers", None)
    assert remaining in str(accounts.list_accounts())


def test_key_import_and_signin_disclose_only_the_declared_result():
    accounts = MagpieAccounts(Management())
    assert accounts.import_key("vendor", "synthetic-input") == {
        "state": "ready",
        "provider": "vendor",
    }
    assert accounts.begin("subscription") == {
        "operationId": "flow-1",
        "state": "waiting",
        "verificationUrl": "https://example.test/device",
        "userCode": "AB-CD",
    }
    assert (
        accounts.cancel("flow-1")
        == accounts.cancel("flow-1")
        == {"operationId": "flow-1", "accepted": True}
    )


@pytest.mark.parametrize("extra", [[], ["demo-2"]])
def test_first_import_creates_a_preset_and_checks_the_saved_id(extra):
    calls = []

    def request(path, body=None):
        calls.append(path)
        if path == "providers":
            return {"providers": [], "presets": [{"id": "demo"}]}
        assert path == "provider/save"
        assert body == {"id": "demo", "preset": "demo", "key": "sample", "new": True}
        return {
            "providers": [
                {"id": ident, "off": False, "keyList": [{"id": "one", "on": True}]}
                for ident in ["demo", *extra]
            ]
        }

    management = Management()
    management.request = request
    accounts = MagpieAccounts(management)
    if extra:
        with pytest.raises(ModelProviderError, match="outcome_unknown"):
            accounts.import_key("demo", "sample")
    else:
        assert accounts.import_key("demo", "sample") == {
            "provider": "demo",
            "state": "ready",
        }
    assert calls == ["providers", "provider/save"]


def test_unknown_preset_is_rejected_before_save():
    management = Management()
    with pytest.raises(ModelProviderError, match="unknown_preset"):
        MagpieAccounts(management).import_key("absent", "sample")
    assert management.calls == [("providers", None)]


def test_partial_catalog_cannot_confirm_absence():
    management = Management()
    management.request = lambda *args: {"providers": [], "fileError": "/private/path"}
    with pytest.raises(ModelProviderError, match="gateway_response"):
        MagpieAccounts(management).list_accounts()


def test_callback_reads_that_flow_and_drops_tokens():
    calls = []

    def request(path, body=None):
        calls.append((path, body))
        if body:
            return {}
        return {"id": "one", "state": "done", "access_token": "private"}

    management = Management()
    management.request = request
    result = MagpieAccounts(management).callback(
        "one", "http://localhost/callback?code=private"
    )
    assert calls == [
        ("signin/one/callback", {"url": "http://localhost/callback?code=private"}),
        ("signin/one", None),
    ]
    assert result == {"operationId": "one", "state": "done"}


@pytest.mark.parametrize("operation", ["../other", "two/other", "one?code=private"])
def test_operation_reference_cannot_change_management_route(operation):
    management = Management()
    with pytest.raises(ModelProviderError, match="invalid_operation"):
        MagpieAccounts(management).status(operation)
    assert management.calls == []
