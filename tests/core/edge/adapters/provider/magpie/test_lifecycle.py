import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from mobe.core.edge.adapters.provider.magpie import (
    MagpieManagement,
    MagpieProvider,
    admin,
    service,
)
from mobe.core.runtime.ports import ModelProviderError


@pytest.mark.parametrize(
    ("status", "action"),
    [
        (b"the magpie service isn't installed", ("daemon", "install", "--no-web")),
        (b"the magpie service is not running", ("daemon", "start")),
    ],
)
def test_cold_start_reprobes_after_command(tmp_path, monkeypatch, status, action):
    calls = []
    attempts = iter(
        [None, None, None, (SimpleNamespace(url="http://127.0.0.1:1"), ("one",))]
    )
    monkeypatch.setattr(service, "_online", lambda: next(attempts))

    def run(*args):
        calls.append(args)
        return status if args == ("daemon", "status") else b""

    monkeypatch.setattr(service, "command", run)
    assert MagpieProvider(tmp_path).prepare_model("one").model_id == "one"
    assert calls == [("daemon", "status"), action]


def test_successful_start_command_with_no_gateway_times_out(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_online", lambda: None)
    monkeypatch.setattr(
        service, "command", lambda *args: b"the magpie service is not running"
    )
    clock = iter([0, 1, 6])
    monkeypatch.setattr(
        service,
        "time",
        SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None),
    )
    with pytest.raises(ModelProviderError, match="gateway_offline"):
        MagpieProvider(tmp_path).prepare_model("one")


def test_unsupported_platform_has_no_manager_io(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "user_service_manager", lambda: None)
    with pytest.raises(ModelProviderError, match="service_manager_unavailable"):
        MagpieProvider(tmp_path).prepare_model("one")
    assert not list(tmp_path.iterdir())


def test_admin_rejects_mismatched_receipt_before_key_creation(tmp_path, monkeypatch):
    provider = MagpieProvider(tmp_path)
    monkeypatch.setattr(
        provider, "ready", lambda: (SimpleNamespace(url="http://127.0.0.1:1"), ())
    )
    monkeypatch.setattr(
        admin,
        "discover",
        lambda *, require_receipt: SimpleNamespace(url="http://127.0.0.1:2"),
    )
    monkeypatch.setattr(
        admin, "command", lambda *args, **kwargs: pytest.fail("unexpected key command")
    )
    with pytest.raises(ModelProviderError, match="gateway_identity"):
        MagpieManagement(provider).ensure_admin()
    assert not (tmp_path / "admin.json").exists()


def test_concurrent_admin_reuses_pending_creation_after_unknown_result(
    tmp_path, monkeypatch
):
    keys = {}
    grants = []
    secret = []
    argv = []
    provider = MagpieProvider(tmp_path)
    key_id = "ab" * 12

    def request(path, *, token):
        assert path == "/v1/magpie/admin/providers" and token == secret[0] and grants
        return {"providers": [], "gateway": {}}

    gateway = SimpleNamespace(
        url="http://127.0.0.1:13579", get=request, verify=lambda: None
    )
    monkeypatch.setattr(admin, "discover", lambda *, require_receipt: gateway)
    monkeypatch.setattr(provider, "ready", lambda: (gateway, ()))

    def run(*args, input_value=b""):
        argv.append(args)
        if args[1] == "list":
            rows = [
                f"{ident}  {name}  enabled  …{secret[0][-4:]}"
                for ident, name in keys.items()
            ]
            return ("ID  NAME  STATE  GATEWAY KEY\n" + "\n".join(rows)).encode()
        if args[1] == "add":
            keys[key_id] = args[2]
            secret.append(input_value.decode())
            raise ModelProviderError("service_unavailable")
        assert args == ("gateway-key", "admin", key_id, "local")
        grants.append(key_id)
        return b""

    monkeypatch.setattr(admin, "command", run)
    management = MagpieManagement(provider)
    with pytest.raises(ModelProviderError, match="service_unavailable"):
        management.ensure_admin()
    record = tmp_path / "admin.json"
    assert json.loads(record.read_bytes())["phase"] == "pending"
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: management.ensure_admin(), range(2)))
    assert json.loads(record.read_bytes())["phase"] == "active"
    assert len(secret) == len(grants) == 1
    assert secret[0] not in repr(argv)
