from concurrent.futures import ThreadPoolExecutor
from threading import Event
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


def test_two_create_only_requests_in_one_daemon_save_once():
    from mobe.core.edge.adapters.provider.magpie.accounts import MagpieAccounts

    saving = Event()
    competing = Event()
    overlapping_read = Event()
    rows = []
    saves = []

    def request(path, body=None):
        if path == "provider/save":
            saves.append(body.copy())
            saving.set()
            assert competing.wait(5)
            assert not overlapping_read.wait(0.2)
            ident = "demo" if not rows else "demo-2"
            rows.append(
                {"id": ident, "off": False, "keyList": [{"id": "first", "on": True}]}
            )
        else:
            assert path == "providers"
            if saving.is_set() and not rows:
                overlapping_read.set()
        return {"providers": rows.copy(), "presets": [{"id": "demo"}]}

    app = SimpleNamespace(
        provider_accounts=MagpieAccounts(SimpleNamespace(request=request))
    )

    def invoke(secret):
        if secret == "second-key":
            competing.set()
        return METHOD_REGISTRY.invoke(
            app,
            "user.provider.login",
            {"provider": "demo", "kind": "api-key", "secret": secret, "new": True},
            trusted_message_origin="ipc",
        )

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(invoke, "first-key")
        if not saving.wait(2):
            first.result(timeout=5)
            pytest.fail("first request did not reach provider/save")
        second = pool.submit(invoke, "second-key")
        assert first.result(timeout=5) == {"state": "ready", "provider": "demo"}
        with pytest.raises(DaemonRequestError) as caught:
            second.result(timeout=5)
    assert caught.value.code == ipc_errors.MODEL_CONFIGURATION_CONFLICT
    assert [row["id"] for row in rows] == ["demo"]
    assert saves == [{"id": "demo", "preset": "demo", "key": "first-key", "new": True}]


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
    def fail(*args, **kwargs):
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
