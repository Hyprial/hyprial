"""Z-6b: the GUI session host forwards to the daemon through its admitted host.

The source checks cover named imports and calls in the entry and forwarding
assembly. The standalone request HTTP command also refuses retired GUI configs.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from mobe.core.app.application.onboarding.gui_host import GuiRuntimeHost
from mobe.core.edge.api import request_http
from mobe.core.edge.api.request_http.__main__ import main as request_http_main
from mobe.kernel import harden_private_path

SOURCE = Path(__file__).resolve().parents[4] / "src" / "mobe"
CHILD_MODULES = (
    pytest.param(
        "core/app/application/onboarding/gui_host.py", {"daemon_request_once"}, id="gui_host.py"
    ),
    pytest.param(
        "core/edge/api/request_http/bootstrap/gui.py", {"GuiRuntimeHost"}, id="gui.py"
    ),
    pytest.param(
        "gui/host/local/__init__.py", {"open_gui_host", "RequestHttpServer"}, id="local"
    ),
    pytest.param("gui/host/__main__.py", {"LocalDaemon.open"}, id="host-entry"),
)
FORBIDDEN_NAMES = {"BootstrapRuntime", "BootstrapDispatcher", "build_daemon_application"}


@pytest.mark.parametrize(
    "member",
    ["enable_promotion", "run_promoted", "take_post_reply", "reopen_required", "stop_promoted"],
)
def test_the_gui_host_has_no_promotion_member(member):
    assert not hasattr(GuiRuntimeHost, member)


@pytest.mark.parametrize(("module", "expected_calls"), CHILD_MODULES)
def test_the_child_modules_do_not_import_the_hosted_machinery(module, expected_calls):
    tree = ast.parse((SOURCE / module).read_text(encoding="utf-8"))
    imported = {
        alias.name.rsplit(".", 1)[-1]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert expected_calls <= calls, (module, expected_calls - calls)
    referenced = imported | {name.rsplit(".", 1)[-1] for name in calls}
    assert not referenced.intersection(FORBIDDEN_NAMES), (module, referenced & FORBIDDEN_NAMES)


@pytest.mark.parametrize("retired_key", [None, "transport", "nativeHost"])
def test_standalone_request_http_refuses_gui_configs(tmp_path, monkeypatch, capsys, retired_key):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    config = tmp_path / "request-http.json"
    payload = {
        "schemaVersion": 1,
        "backend": {"kind": "local-daemon", "socket": str(home / "daemon.sock")},
        "principal": {"kind": "local-gui", "owner": None, "actor": None},
        "runtime": {"dir": str(home)},
        "home": str(home),
    }
    config.write_text(json.dumps(payload), encoding="utf-8")
    harden_private_path(config, mode=0o600)
    assert request_http.load_config(config).principal_kind == "local-gui"
    message = "a local-gui config is served by the GUI host, not by this entry"
    if retired_key is not None:
        config.write_text(json.dumps({**payload, retired_key: {}}), encoding="utf-8")
        message = f"config: unknown keys {[retired_key]}"

    def unexpected_server(*_args, **_kwargs):
        pytest.fail("standalone request HTTP attempted to construct a server")

    monkeypatch.setattr(request_http, "RequestHttpServer", unexpected_server)
    assert request_http_main(["serve", "--config", str(config)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert json.loads(output.err) == {"ok": False, "code": "CONFIG_INVALID", "message": message}
