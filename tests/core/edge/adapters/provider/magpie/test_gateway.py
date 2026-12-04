import json
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mobe.core.app import composition
from mobe.core.edge.adapters.provider.magpie import service


@pytest.fixture(autouse=True)
def supported_service_manager(monkeypatch):
    monkeypatch.setattr(service, "user_service_manager", lambda: "systemd")


@pytest.fixture
def gateway(monkeypatch, tmp_path):
    state = {"name": "magpie", "ids": ["group/tier", "example/model"], "calls": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["calls"].append(self.path)
            if self.path == "/":
                result = {"name": state["name"], "pid": 234, "version": "1"}
            elif self.path == "/v1/models":
                result = {"data": [{"id": model} for model in state["ids"]]}
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        addr = f"127.0.0.1:{server.server_port}"
        monkeypatch.setenv("MAGPIE_ADDR", addr)
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        monkeypatch.setenv("MAGPIE_NO_ACCOUNTS", "1")
        monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
        try:
            yield state, "http://" + addr
        finally:
            server.shutdown()
            worker.join()


def test_catalog_and_execution_share_the_exact_logical_id(gateway, tmp_path):
    state, url = gateway
    provider = composition.build_model_provider(tmp_path)
    assert provider.list_models() == ("group/tier", "example/model")
    execution = provider.prepare_model("group/tier")
    assert asdict(execution) == {"model_id": "group/tier", "gateway_url": url}
    assert state["calls"] == ["/", "/v1/models"] * 2
    assert not list(tmp_path.glob("**/admin.json"))


def test_discovery_pid_must_match(gateway, tmp_path, monkeypatch):
    from mobe.core.runtime.ports import ModelProviderError

    state, url = gateway
    monkeypatch.delenv("MAGPIE_ADDR")
    record = tmp_path / "config/magpie/gateway.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"pid": 233, "addr": url.removeprefix("http://")}))
    record.chmod(0o600)
    with pytest.raises(ModelProviderError, match="gateway_identity"):
        composition.build_model_provider(tmp_path).list_models()
    assert state["calls"] == ["/"]


def test_changed_catalog_and_unrelated_listener_fail_closed(gateway, tmp_path):
    from mobe.core.runtime.ports import ModelProviderError

    state, _ = gateway
    provider = composition.build_model_provider(tmp_path)
    state["ids"] = []
    with pytest.raises(ModelProviderError, match="model_not_found"):
        provider.prepare_model("group/tier")
    state["name"] = "other"
    with pytest.raises(ModelProviderError, match="gateway_identity"):
        provider.prepare_model("group/tier")
    assert state["calls"][-1] == "/"


@pytest.mark.parametrize(
    "addr",
    [
        "example.test:80",
        "127.0.0.1:0",
        "127.0.0.1:1234/path",
        "localhost:80@localhost:99",
        ":4321",
        "0.0.0.0:4321",
        "[::]:4321",
    ],
)
def test_unsafe_address_is_rejected_before_io(addr, monkeypatch, tmp_path):
    from mobe.core.runtime.ports import ModelProviderError

    monkeypatch.setenv("MAGPIE_ADDR", addr)
    with pytest.raises(ModelProviderError, match="gateway_address"):
        composition.build_model_provider(tmp_path).list_models()
