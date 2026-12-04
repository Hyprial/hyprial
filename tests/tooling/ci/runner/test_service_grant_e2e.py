from __future__ import annotations

import importlib
import io
import json
import runpy
import subprocess
import traceback
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[4]
RUNNER = ROOT / "contract/e2e/run-service-grant.py"
ISSUER = "https://staging.example.test"
CLIENT = "public-test-client"
SECRET = "sensitive-value-for-e2e-033-tests"


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(RUNNER.parent))
    return runpy.run_path(str(RUNNER))


def test_cli_profile_arguments(runner, capsys):
    parse = runner["parse_args"]
    options = parse(["--issuer", ISSUER, "--client-id", CLIENT])
    assert (options.issuer, options.client_id, options.profile) == (ISSUER, CLIENT, None)
    assert parse(["--profile", "isolated-profile.json"]).profile == Path("isolated-profile.json")
    assert parse([]).issuer is None
    for args in (["--issuer", SECRET], ["--profile", SECRET, "--client-id", CLIENT], [SECRET]):
        with pytest.raises(SystemExit) as caught:
            parse(args)
        assert caught.value.code == 2
        assert SECRET not in capsys.readouterr().err


def test_role_profiles_are_private_and_ignore_ambient_identity(runner, tmp_path, monkeypatch):
    from mobe.daemon import read_profile, write_profile
    from mobe.daemon.impl.service_connect import parse_catalog_document

    ops = importlib.import_module("_service_grant_runtime")
    options = runner["parse_args"](["--issuer", ISSUER, "--client-id", CLIENT])
    profile = runner["load_staging_profile"](options)
    source = write_profile(profile, mobe_home=tmp_path / "input")
    copied = runner["load_staging_profile"](runner["parse_args"](["--profile", str(source)]))
    assert copied == profile
    for key in ("HOME", "MOBE_HOME", "MOBE_OWNER", "MOBE_USER_ID", "HARNESS_STATE_DIR", "PYTHONPATH"):
        monkeypatch.setenv(key, SECRET)
    fixtures = importlib.import_module("_service_grant_fixture")
    node_ids = set()
    for role in ("a", "b", "c"):
        root = tmp_path / role
        daemon = ops.ServiceGrantDaemon(Path("mobe"), root, role, tailcat_forwarding=True)
        ops.prepare_login(daemon, copied, "/fixture/sidecar")
        assert daemon.env["MOBE_HOME"] == str(root / "home")
        assert daemon.env["HARNESS_STATE_DIR"] == str(root / "state")
        assert daemon.env["HOME"] == str(root)
        assert daemon.env["MOBE_NETWORK_ISOLATED"] == "1"
        assert SECRET not in daemon.env.values()
        assert read_profile(root / "home/profile.json") == profile
        assert (root / "home").stat().st_mode & 0o777 == 0o700
        assert daemon.env["MOBE_NODE_ID"] == daemon.node_id
        document = fixtures.catalog_document(20000, daemon.node_id)
        assert parse_catalog_document("manual-echo.md", document).device_id == daemon.node_id
        node_ids.add(daemon.node_id)
    assert len(node_ids) == 3


def test_rejects_builtin_production_issuer(runner):
    from mobe.daemon import DEFAULT_PROFILE

    options = runner["parse_args"](["--issuer", DEFAULT_PROFILE.issuer, "--client-id", CLIENT])
    with pytest.raises(runner["PrerequisiteUnavailable"], match="non-production"):
        runner["load_staging_profile"](options)


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (1, {"ok": True}, "exited with status 1"),
        (0, {"ok": False, "code": SECRET}, "unclassified failure"),
        (0, {"ok": 1}, "unclassified failure"),
        (0, ["unexpected"], "no structured result"),
        (0, SECRET, "no structured result"),
        (1, {"ok": False, "code": "DAEMON_RESTORING"}, "DAEMON_RESTORING"),
        (1, {"ok": False, "code": "IDENTITY_CONFLICT"}, "IDENTITY_CONFLICT"),
    ],
)
def test_cli_rejects_unconfirmed_success_with_safe_errors(runner, status, body, expected):
    ops = importlib.import_module("_service_grant_runtime")
    output = body if isinstance(body, str) else json.dumps(body)
    result = subprocess.CompletedProcess([SECRET], status, output, SECRET)
    with pytest.raises(ops.ScenarioFailure, match=expected) as caught:
        ops.checked_result(result, "org.join")
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_cli_accepts_only_success_and_keeps_invite_off_argv(runner, tmp_path, monkeypatch):
    ops = importlib.import_module("_service_grant_runtime")
    daemon = ops.ServiceGrantDaemon(Path("mobe"), tmp_path, "b")

    def run(argv, **kwargs):
        assert argv == ["mobe", "org", "join", "-", "--json"]
        assert kwargs["input"] == SECRET
        assert kwargs["capture_output"] is True
        return subprocess.CompletedProcess(argv, 0, '{"ok":true}', SECRET)

    monkeypatch.setattr(ops.subprocess, "run", run)
    assert daemon.command("org", "join", "-", "--json", stdin=SECRET) == {"ok": True}


def test_transient_request_error_drops_payload(runner, tmp_path, monkeypatch):
    ops = importlib.import_module("_service_grant_runtime")
    daemon = ops.ServiceGrantDaemon(Path("mobe"), tmp_path, "b")

    def fail(*args, **kwargs):
        raise ops.ipc_errors.transient_error_from_code("DAEMON_RESTORING", SECRET)

    monkeypatch.setattr(ops, "daemon_request_once", fail)
    with pytest.raises(ops.ScenarioFailure, match="org.invite: DAEMON_RESTORING") as caught:
        daemon.request("org.invite", {"user": SECRET})
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_only_device_challenge_fields_reach_operator(runner):
    ops = importlib.import_module("_service_grant_runtime")
    terminal = io.StringIO()
    stream = io.StringIO(
        f"{SECRET}\n"
        + json.dumps({"event": "other", "userCode": SECRET}) + "\n"
        + json.dumps({"event": "device", "verificationUri": "https://staging.example.test/device",
                      "userCode": "ABCD-EFGH", "token": SECRET}) + "\n"
    )
    ops.show_device_challenge(stream, terminal)
    assert "https://staging.example.test/device" in terminal.getvalue()
    assert "ABCD-EFGH" in terminal.getvalue()
    assert SECRET not in terminal.getvalue()


@pytest.mark.parametrize("field", ["user_id", "device_uid", "device_id"])
def test_requires_pairwise_distinct_committed_roles(runner, field):
    ops = importlib.import_module("_service_grant_runtime")
    subjects = [SimpleNamespace(user_id=role, device_uid=role) for role in "abc"]
    devices = [SimpleNamespace(owner=role, device_id=role) for role in "abc"]
    ops.require_distinct_roles(devices, subjects)
    rows = devices if field == "device_id" else subjects
    setattr(rows[1], field, getattr(rows[0], field))
    with pytest.raises(ops.ScenarioFailure, match="distinct"):
        ops.require_distinct_roles(devices, subjects)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [(TimeoutError(), "echo-timeout"), (ConnectionResetError(), "closed"), (b"", "closed"), (b"pong", "wrong-echo")],
)
def test_echo_probe_does_not_confuse_timeout_or_wrong_reply_with_close(runner, outcome, expected):
    from unittest.mock import Mock

    fixtures = importlib.import_module("_service_grant_fixture")
    client = Mock()
    client.recv.side_effect = [outcome]
    assert fixtures.echo_outcome(client, b"ping") == expected


@pytest.mark.parametrize("value", [SECRET, "rotated-fixture-key", "invite-fixture-token", "ABCD-EFGH"])
def test_publish_refuses_every_remembered_secret(runner, tmp_path, monkeypatch, value):
    monkeypatch.setenv("MOBE_E2E_ARTIFACTS", str(tmp_path / "artifacts"))
    secrets = [SECRET, "rotated-fixture-key", "invite-fixture-token", "ABCD-EFGH"]
    publish = runner["_publish"]
    with pytest.raises(AssertionError, match="evidence contained a protected value") as caught:
        publish({"nested": [{"value": value}]}, secrets)
    assert value not in str(caught.value)
    assert not (tmp_path / "artifacts").exists()
    path = publish({"result": "BLOCKED"}, secrets)
    assert json.loads(path.read_text()) == {"result": "BLOCKED"}
    assert path.stat().st_mode & 0o077 == 0
