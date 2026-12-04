from __future__ import annotations

import importlib
import io
import json
import runpy
import socketserver
import subprocess
import sys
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
    from mobe.core.edge.services.service_connect import parse_catalog_document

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


@pytest.mark.parametrize("field", ["user_id", "device_uid", "device_id", "owner"])
def test_requires_pairwise_distinct_committed_roles(runner, field):
    ops = importlib.import_module("_service_grant_runtime")
    subjects = [SimpleNamespace(user_id=role, device_uid=role) for role in "abc"]
    devices = [SimpleNamespace(owner=role, device_id=role) for role in "abc"]
    ops.require_distinct_roles(devices, subjects)
    rows = devices if field in {"device_id", "owner"} else subjects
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


@pytest.mark.parametrize("source", ["received", "filename"])
def test_recipient_failure_evidence_rejects_unregistered_values(runner, tmp_path, monkeypatch, source):
    scenario_type = runner["Scenario"]
    profile = runner["load_staging_profile"](runner["parse_args"](["--issuer", ISSUER, "--client-id", CLIENT]))
    scenario = scenario_type(tmp_path, Path("mobe"), "/fixture/sidecar", {}, profile)
    scenario.direct_grant_id = "sg." + "a" * 26
    scenario.remote_port = 20000
    entry = "grant." + "a" * 52
    inventory = scenario.b.root / "home" / "secrets" / "providers"
    inventory.mkdir(parents=True)
    (inventory / f"{entry}.json").write_text("{}")
    if source == "filename":
        (inventory / f"grant.{SECRET}.json").write_text("{}")
    keyed = {"effective": True, "keyStored": True, "entryId": entry, "serviceName": "echo-bob", "connected": False}
    received = {**keyed, "entryId": SECRET} if source == "received" else keyed
    monkeypatch.setattr(scenario, "_received", lambda *args: received)
    monkeypatch.setattr(scenario, "_wait_key", lambda *args: keyed)
    monkeypatch.setattr(scenario, "_service_row", lambda *args: None)
    monkeypatch.setattr(scenario.b, "command", lambda *args: {"entry": {"name": "echo-bob", "remotePort": 20000}})
    monkeypatch.setenv("MOBE_E2E_ARTIFACTS", str(tmp_path / "artifacts"))

    scenario._run_phase("recipient", scenario.phase_recipient)
    path = runner["_publish"]({"steps": scenario.results}, scenario.protected)
    evidence = path.read_text()
    assert scenario.results[0]["status"] == "FAIL"
    assert scenario.results[0]["checks"] == ["invalid grant provider entry id"]
    assert SECRET not in evidence
    assert scenario.results[0]["receivedGrantWithKey"]["entryId"] == entry


@pytest.fixture
def serving_daemon(runner, tmp_path, monkeypatch):
    ops = importlib.import_module("_service_grant_runtime")
    daemon = ops.ServiceGrantDaemon(Path("mobe"), tmp_path, "a")
    daemon.env["MOBE_INIT_READY_TIMEOUT"] = "90"
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "daemon.lock").touch()
    monkeypatch.setattr(daemon, "require_network_isolated", lambda: None)
    return ops, daemon


def test_start_drops_init_reply_from_traceback(serving_daemon, monkeypatch):
    ops, daemon = serving_daemon
    monkeypatch.setattr(daemon, "command", lambda *args: {"ok": True, "running": False, "detail": SECRET})
    with pytest.raises(ops.ScenarioFailure, match="daemon startup checks failed") as caught:
        daemon.start()
    assert SECRET not in str(caught.value)
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_start_passes_init_harness_timeout_with_no_service(serving_daemon, monkeypatch):
    ops, daemon = serving_daemon

    def run(argv, **kwargs):
        assert argv == ["mobe", "init", "--no-service", "--json"]
        assert kwargs["timeout"] == ops.init_harness_timeout(daemon.env) == 135
        return subprocess.CompletedProcess(argv, 0, '{"ok":true,"running":true,"pid":123}')

    monkeypatch.setattr(ops.subprocess, "run", run)
    daemon.start()


@pytest.mark.parametrize("alive", [True, False])
def test_missing_socket_requires_started_process_exit(serving_daemon, monkeypatch, alive):
    ops, daemon = serving_daemon
    monkeypatch.setattr(daemon, "command", lambda *args: {"ok": True, "running": True, "pid": 123})
    probes = []

    def probe(pid):
        probes.append(pid)
        if not alive:
            raise ProcessLookupError

    monkeypatch.setattr(ops, "probe_process", probe)
    daemon.start()
    daemon.stop()
    if alive:
        with pytest.raises(ops.ScenarioFailure, match="daemon process exit unconfirmed"):
            daemon.wait_stopped(timeout=0)
    else:
        daemon.wait_stopped(timeout=0)
        daemon.stop()
        daemon.wait_stopped(timeout=0)
    assert probes == [123]


def test_unconfirmed_daemon_exit_fails_runner_and_retains_root(runner, tmp_path, monkeypatch):
    ops = importlib.import_module("_service_grant_runtime")
    main = runner["main"]
    relay = SimpleNamespace(returncode=0, stdin=None, stdout=None, stderr=None)
    retained = []

    def run(scenario, terminal):
        daemon = scenario.a
        retained.append(scenario.root)
        scenario.attempted_roles.add("a")
        (daemon.root / "state").mkdir(parents=True)
        (daemon.root / "state" / "daemon.lock").touch()
        wait_stopped = daemon.wait_stopped
        monkeypatch.setattr(daemon, "wait_stopped", lambda timeout: wait_stopped(0))
        monkeypatch.setattr(daemon, "command", lambda *args: {"ok": True, "running": True, "pid": 123})
        monkeypatch.setattr(daemon, "require_no_external_triggers", lambda: None)
        monkeypatch.setattr(daemon, "tailcat_forwarding", False)
        monkeypatch.setattr(daemon, "require_network_isolated", lambda: None)
        daemon.start()

    monkeypatch.setattr(ops, "probe_process", lambda pid: None)
    monkeypatch.setattr(runner["Scenario"], "run", run)
    monkeypatch.setitem(main.__globals__, "open", lambda *args, **kwargs: io.StringIO())
    monkeypatch.setitem(main.__globals__, "short_temp_root", lambda: tmp_path)
    monkeypatch.setitem(main.__globals__, "_binaries", lambda: (Path("mobe"), "fixture", "fixture"))
    monkeypatch.setitem(main.__globals__, "_start_relay", lambda path: (relay, {"host": "127.0.0.1"}))
    monkeypatch.setitem(runner["TAILCAT"], "_stop_labrelay", lambda process: None)
    monkeypatch.setenv("MOBE_E2E_ARTIFACTS", str(tmp_path / "artifacts"))

    assert main(["--issuer", ISSUER, "--client-id", CLIENT]) == 1
    assert retained[0].is_dir()
    path, = (tmp_path / "artifacts").glob("*/e2e-033-evidence.json")
    evidence = json.loads(path.read_text())
    assert evidence["result"] == "FAIL"
    assert evidence["teardown"]["unconfirmedDaemonRoles"] == ["a"]
    assert evidence["teardown"]["rootRetained"] is True


def test_missing_unix_server_capability_blocks_before_launch(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(RUNNER.parent))
    monkeypatch.delattr(socketserver, "ThreadingUnixStreamServer", raising=False)
    for module in ("_service_grant_fixture", "_service_grant_scenario"):
        monkeypatch.delitem(sys.modules, module, raising=False)
    monkeypatch.setenv("MOBE_E2E_ARTIFACTS", str(tmp_path / "artifacts"))
    try:
        main = runpy.run_path(str(RUNNER))["main"]
        monkeypatch.setitem(main.__globals__, "_binaries", lambda: pytest.fail("checked binaries before host capability"))
        assert main(["--issuer", ISSUER, "--client-id", CLIENT]) == 3
        path, = (tmp_path / "artifacts").glob("*/e2e-033-evidence.json")
        evidence = json.loads(path.read_text())
        assert evidence["result"] == "BLOCKED"
        assert evidence["steps"] == [
            {"step": "prerequisite", "status": "BLOCKED", "detail": "requires a POSIX host with Unix sockets"},
        ]
    finally:
        for module in ("_service_grant_fixture", "_service_grant_scenario"):
            sys.modules.pop(module, None)
