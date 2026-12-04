from types import SimpleNamespace

import pytest

from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.kernel import DaemonRequestError, ipc_errors


def test_enumeration_uses_composed_accounts_without_owner_store():
    accounts = SimpleNamespace(list_accounts=lambda provider=None: {"providers": []})
    assert METHOD_REGISTRY.invoke(
        SimpleNamespace(provider_accounts=accounts),
        "user.provider.list",
        {},
        trusted_message_origin="ipc",
    ) == {"providers": []}


def test_missing_key_provider_names_the_gateway_creation_request():
    from mobe.core.edge.adapters.provider.magpie.accounts import MagpieAccounts

    calls = []

    def request(path, body=None):
        calls.append((path, body))
        return {"providers": []}

    accounts = MagpieAccounts(SimpleNamespace(request=request))
    with pytest.raises(DaemonRequestError) as caught:
        METHOD_REGISTRY.invoke(
            SimpleNamespace(provider_accounts=accounts),
            "user.provider.login",
            {"provider": "demo", "kind": "api-key", "secret": "synthetic-input"},
            trusted_message_origin="ipc",
        )
    assert caught.value.code == ipc_errors.TARGET_NOT_FOUND
    assert "POST /v1/magpie/admin/provider/save" in str(caught.value)
    assert calls == [("providers", None)]


def test_rotate_is_retired_and_worker_cannot_probe_the_account_catalog():
    assert "user.provider.rotate" not in METHOD_REGISTRY
    with pytest.raises(DaemonRequestError) as exc:
        METHOD_REGISTRY.invoke(
            object(),
            "user.provider.login",
            {"secret": "sentinel"},
            trusted_message_origin="worker",
        )
    assert exc.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
    assert "sentinel" not in str(exc.value)


@pytest.mark.parametrize(
    "action,params",
    [
        ("login", {"provider": "demo", "kind": "api-key", "secret": "sensitive-input"}),
        (
            "login.callback",
            {
                "operationId": "flow1",
                "callbackUrl": "https://example.test/?code=sensitive-input",
            },
        ),
    ],
)
def test_account_error_does_not_return_upstream_body_or_write_only_value(
    action, params, caplog
):
    def fail(*args):
        raise ValueError("sensitive-input at /example/private")

    app = SimpleNamespace(
        provider_accounts=SimpleNamespace(callback=fail, import_key=fail)
    )
    with pytest.raises(DaemonRequestError) as caught:
        METHOD_REGISTRY.invoke(
            app, "user.provider." + action, params, trusted_message_origin="ipc"
        )
    assert caught.value.code == ipc_errors.DAEMON_ERROR
    assert caught.value.data is None and caught.value.__context__ is None
    assert "sensitive-input" not in str(caught.value) + caplog.text
