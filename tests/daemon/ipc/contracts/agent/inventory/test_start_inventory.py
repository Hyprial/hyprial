"""agent.start: the forward-launch enumeration, survival and real producer.

``USER_AGENT_IMMUTABLE`` is declared but outside the enumeration: the catalog
dispatcher raises it before the start walk (UA1b).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY

from .enumeration import (
    _START_METHOD,
    _TerminalManager,
    _declared_codes,
    _desired_harness,
    _inventory_reachable,
    _wire_af_unix,
)


def test_inventory_covers_the_start_declaration_exactly() -> None:
    declared = _declared_codes(_START_METHOD)
    reachable = _inventory_reachable()
    missing = reachable - declared
    assert not missing, f"reachable codes not declared on {_START_METHOD}: {sorted(missing)}"
    undeclared_only = declared - reachable - {
        "CALLER_NOT_AUTHORIZED",
        "TARGET_NOT_AUTHORIZED",
        "DAEMON_ERROR",
        "AGENT_DEFAULT_ROUTINE_PENDING",
        "AGENT_DEFAULT_ROUTINE_FAILED",
        "USER_AGENT_IMMUTABLE",
    }
    assert not undeclared_only, (
        f"{_START_METHOD} declares codes outside the enumeration: "
        f"{sorted(undeclared_only)}"
    )
    for code in reachable & {
        "SUBMIT_OUTCOME_UNKNOWN",
        "PORT_CLOSING",
        "DAEMON_START_FAILED",
        "LIFECYCLE_MANAGER_UNAVAILABLE",
    }:
        error = {e.code: e for e in METHOD_REGISTRY.get(_START_METHOD).spec.errors}[code]
        assert error.data_schema is not None, code
        properties = error.data_schema["properties"]
        if code == "SUBMIT_OUTCOME_UNKNOWN":
            assert set(error.data_schema["required"]) == {"operationId"}
            assert "operationId" in properties
        assert "lastError" in properties, code



# --- implB3: the forward launch set survives legacy, registry and AF_UNIX ----


@pytest.fixture
def pinned_binary(monkeypatch):
    import shutil as shutil_module

    monkeypatch.setattr(shutil_module, "which", lambda name: f"/fake/bin/{name}")


def _assert_start_survives(app, error_code: str) -> None:
    from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY

    app._lifecycle_manager = _TerminalManager(error_code)
    with pytest.raises(Exception) as legacy:
        app.handle(
            "lifecycle.start",
            {
                "provider": "claude",
                "name": "alpha",
                "headless": True,
                "args": [],
                "cwd": str(app.state_dir),
            },
        )
    assert getattr(legacy.value, "code", None) == error_code, (
        f"legacy lifecycle.start erased {error_code}: {legacy.value}"
    )

    app._lifecycle_manager = _TerminalManager(error_code)
    with pytest.raises(Exception) as routed:
        METHOD_REGISTRY.invoke(app, "agent.start", {"name": "alpha"})
    assert routed.value.code == error_code, (
        f"registry erased {error_code}: {routed.value}"
    )
    assert routed.value.data is None, error_code

    app._lifecycle_manager = _TerminalManager(error_code)
    with pytest.raises(Exception) as ipc:
        app.handle("agent.start", {"name": "alpha"})
    assert ipc.value.code == routed.value.code, error_code
    assert ipc.value.data == routed.value.data, error_code


@pytest.mark.parametrize(
    "error_code",
    sorted(_inventory_reachable() - {"SUBMIT_OUTCOME_UNKNOWN"}),
)
def test_every_reachable_start_code_survives_legacy_registry_and_ipc(
    app, pinned_binary, error_code: str
) -> None:
    _desired_harness(app)
    _assert_start_survives(app, error_code)


def test_start_reservation_outcome_unknown_survives_with_its_operation_id(
    app, pinned_binary
) -> None:
    from hyprial.daemon.impl.lifecycle.lifecycle_coordinator import (
        LifecycleReservationOutcomeUnknown,
    )
    from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY

    class _AdmissionUnknown:
        crashed = False

        def submit(self, operation):
            raise LifecycleReservationOutcomeUnknown(operation.operation_id)

        def wait(self, _operation_id: str, _timeout: float):
            raise AssertionError("never waited; the reservation never admitted")

        def drain(self, _timeout: float) -> bool:
            return True

    _desired_harness(app)
    app._lifecycle_manager = _AdmissionUnknown()
    with pytest.raises(Exception) as routed:
        METHOD_REGISTRY.invoke(app, "agent.start", {"name": "alpha"})
    assert routed.value.code == "SUBMIT_OUTCOME_UNKNOWN"
    assert set(routed.value.data) == {"operationId"}
    assert routed.value.data["operationId"].startswith("lifecycle-start:")

    app._lifecycle_manager = _AdmissionUnknown()
    with pytest.raises(Exception) as ipc:
        app.handle("agent.start", {"name": "alpha"})
    assert ipc.value.code == "SUBMIT_OUTCOME_UNKNOWN"
    assert set(ipc.value.data) == {"operationId"}


def test_real_missing_cwd_launch_keeps_its_code_across_every_boundary(
    app, pinned_binary
) -> None:
    """The real producer regression: a fully composed forward launch whose
    cwd is missing must reach the boundary as HARNESS_CWD_MISSING, not as a
    terminal-manager fixture code."""

    import threading

    from hyprial.kernel import HarnessLaunchSpec
    from hyprial.daemon.impl.composition import (
        AgentIdentityProjectionView,
        CorrelatedDomainEvents,
        HarnessPortClient,
    )
    from hyprial.daemon.impl.harnesses.actor.actor import HarnessRuntimeActor
    from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY

    class _Process:
        pid = None

        def __init__(self):
            self.running = True
            self.stopping = threading.Event()
            self.release = threading.Event()
            self.stops = 0

        def stop(self):
            self.stops += 1
            self.stopping.set()
            assert self.release.wait(5), "test did not release process stop"
            self.running = False

    class _Launcher:
        def __init__(self):
            self.processes = []

        def start(self, _spec):
            process = _Process()
            self.processes.append(process)
            return process

    class _Registration:
        def close(self):
            return None

    class _Transport:
        def declare_liveliness(self, _key):
            return _Registration()

        def subscribe(self, _key, _callback):
            return _Registration()

        def declare_queryable(self, _key, _handler):
            return _Registration()

    class _LocalDelivery:
        def register_actor(self, _actor):
            return _Registration()

    class _Inbox:
        def receive(self, _message):
            return None

        def has_received(self, _message_id):
            return False

        def has_fetched(self, _message_id):
            return False

    class _Presence:
        def actor_online(self, _actor: str) -> bool:
            return False

        def is_blocked(self, _actor: str) -> bool:
            return False

    launcher = _Launcher()
    events = CorrelatedDomainEvents()
    actor = HarnessRuntimeActor(
        launcher,
        event_sink=events,
        desired_state=app.desired_state,
        agent_identity=AgentIdentityProjectionView(app._agent_session_domains),
    )
    harnesses = HarnessPortClient(actor, events)
    app._harnesses = harnesses
    app._inbox, app._presence = _Inbox(), _Presence()
    app._start_lifecycle_manager(
        transport=_Transport(),
        inbox=app._inbox,
        local_delivery=_LocalDelivery(),
        harnesses=harnesses,
    )
    missing = (Path(app.state_dir) / "missing-worktree").resolve()
    app.agents.create("alpha")
    app.desired_state.upsert_harness(
        HarnessLaunchSpec("claude", "alpha", headless=True, cwd=str(missing))
    )
    try:
        with pytest.raises(Exception) as routed:
            METHOD_REGISTRY.invoke(app, "agent.start", {"name": "alpha"})
        assert routed.value.code == "HARNESS_CWD_MISSING", routed.value
        response = _wire_af_unix(app, "agent.start", {"name": "alpha"})
        assert response["error"]["code"] == "HARNESS_CWD_MISSING"
        extra = set(response["error"].get("data") or {}) - {"lastError"}
        assert not extra, response["error"]
    finally:
        app._lifecycle_manager = None


@pytest.fixture
def lifecycle_host(app):
    from types import SimpleNamespace
    from hyprial.daemon.impl.composition import AgentIdentityProjectionView, CorrelatedDomainEvents, HarnessPortClient
    from hyprial.daemon.impl.harnesses.actor.actor import HarnessRuntimeActor

    actors = []

    def install(start):
        def registration(*args):
            return SimpleNamespace(close=lambda: None)

        events = CorrelatedDomainEvents()
        actor = HarnessRuntimeActor(SimpleNamespace(start=start), event_sink=events, desired_state=app.desired_state,
                                   agent_identity=AgentIdentityProjectionView(app._agent_session_domains))
        app._harnesses = HarnessPortClient(actor, events)
        app._inbox = SimpleNamespace(receive=lambda _: None, has_received=lambda _: False, has_fetched=lambda _: False)
        app._presence = SimpleNamespace(actor_online=lambda _: False, is_blocked=lambda _: False)
        app._start_lifecycle_manager(transport=SimpleNamespace(declare_liveliness=registration, subscribe=registration, declare_queryable=registration),
                                     inbox=app._inbox, local_delivery=SimpleNamespace(register_actor=registration), harnesses=app._harnesses)
        actors.append(actor)

    yield install
    app._close()
    for actor in actors:
        actor.close_runtime(15)


@pytest.mark.parametrize(("error", "expected"), [
    ("acquisition", "TERMINAL_HOST_UNAVAILABLE"), ("generation", "TERMINAL_HOST_UNAVAILABLE"),
    ("transport", "TERMINAL_HOST_UNAVAILABLE"), ("rpc", "TERMINAL_HOST_UNAVAILABLE"),
    ("timeout", "TERMINAL_HOST_UNAVAILABLE"), ("os", "TERMINAL_HOST_UNAVAILABLE"),
    ("command", "TERMINAL_HOST_UNAVAILABLE"), ("path", "TERMINAL_SOCKET_PATH_TOO_LONG"),
    ("typed", "INTERACTIVE_KEY_CONNECTION_UNSUPPORTED"),
])
def test_interactive_launcher_failure_survives_real_io_and_wire(app, pinned_binary, error, expected, tmp_path, lifecycle_host):
    from subprocess import CalledProcessError
    from hyprial.daemon.impl.terminals import HcAcquisitionError, HcGenerationIncompatibleError, HcRpcError, HcSocketPathTooLongError, HcTransportError

    class TypedRefusal(RuntimeError):
        code = "INTERACTIVE_KEY_CONNECTION_UNSUPPORTED"

    errors = {"acquisition": HcAcquisitionError(), "generation": HcGenerationIncompatibleError(),
              "transport": HcTransportError(), "rpc": HcRpcError(1, "unavailable"),
              "timeout": RuntimeError(), "os": OSError(), "command": CalledProcessError(1, "test"),
              "path": HcSocketPathTooLongError(), "typed": TypedRefusal("typed refusal")}
    calls = []

    def fail(spec):
        calls.append(spec)
        raise errors[error]

    lifecycle_host(fail)
    response = _wire_af_unix(app, "agent.start", {"name": "worker", "harness": "claude", "mode": "interactive", "cwd": str(tmp_path), "model": "chosen"})
    assert calls and all(not attempt.headless for attempt in calls), response
    assert response["error"]["code"] == expected, response
    agent = app.agents.current("worker")
    assert agent.cwd == str(tmp_path) and agent.model == "chosen"
    assert not app.desired_state.load().harnesses


@pytest.mark.parametrize(("harness", "effort", "expected_args"), [
    ("codex", "max", ("-c", 'model_reasoning_effort="max"')),
    ("claude", "low", ("--effort", "low")),
    ("agy", "medium", ("--effort", "medium")),
    ("codex", None, ()),
])
@pytest.mark.parametrize("legacy_row", [False, True], ids=["fresh", "legacy-no-command"])
def test_headless_start_persists_launch_selection(
    app, lifecycle_host, tmp_path, monkeypatch, harness, effort, expected_args, legacy_row,
):
    import shutil

    from hyprial.kernel import HarnessLaunchSpec
    from tests.daemon.harnesses.actors.authority.support import _Process

    binary = str(tmp_path / harness)
    monkeypatch.setattr(shutil, "which", lambda name: binary)
    if legacy_row:
        app.agents.create("worker")
        app.desired_state.upsert_harness(HarnessLaunchSpec(
            harness, "worker", True, cwd=str(tmp_path), status="failed",
        ))
    attempts = []

    def launch(spec):
        attempts.append(spec)
        return _Process()

    lifecycle_host(launch)
    params = {"name": "worker", "harness": harness, "cwd": str(tmp_path)}
    if effort is not None:
        params["effort"] = effort
    if harness == "codex":
        params.update(provider="openai", model="gpt-test")
    started = _wire_af_unix(app, "agent.start", params)
    assert started.get("result", {}).get("running") is True, started
    assert len(attempts) == 1
    stored, = app.desired_state.load().harnesses
    for spec in (attempts[0], stored):
        assert spec.harness == harness
        assert spec.command == (binary,)
        assert spec.args == expected_args
        assert spec.effort is None
        if harness == "codex":
            assert spec.model_provider == "openai"
            assert spec.model == "gpt-test"
    assert stored.status == "running"


@pytest.mark.parametrize("target", ["worker", "editor"])
def test_stopped_member_is_confirmed_running_then_explicitly_stopped(app, lifecycle_host, tmp_path, target):
    from hyprial.kernel import HarnessLaunchSpec
    from tests.daemon.harnesses.actors.authority.support import _Process

    attempts = []

    def launch(spec):
        attempts.append(spec)
        return _Process()

    agent = app.agents.create("worker")
    for member in (target, "author"):
        app.desired_state.upsert_harness(HarnessLaunchSpec("claude", agent.actor, False, cwd=str(tmp_path),
            member=member, args=("--verbose",), command=(f"/{member}/claude",), status="stopped"))
    lifecycle_host(launch)
    started = _wire_af_unix(app, "agent.start", {"name": agent.actor, "member": target, "mode": "interactive"})
    assert started.get("result", {}).get("running") is True, started
    assert attempts and attempts[0].command == (f"/{target}/claude",)
    assert attempts[0].args == ("--verbose",)
    assert not attempts[0].headless
    assert {s.member: s.status for s in app.desired_state.load().harnesses} == {target: "running", "author": "stopped"}
    stopped = _wire_af_unix(app, "agent.stop", {"name": agent.actor})
    assert stopped.get("result", {}).get("ok"), stopped
    assert not app.desired_state.load().harnesses


@pytest.mark.parametrize("concurrent", [False, True], ids=["bind-only", "later-write"])
def test_real_failed_resume_restores_the_agent_after_lifecycle_bind(app, pinned_binary, lifecycle_host, tmp_path, monkeypatch, concurrent):
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    before = app.agents.create("worker", model="prior")
    agent_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent_dir))
    _pi_transcript(agent_dir, tmp_path, "session-1")
    attempts = []

    def fail(spec):
        binding = app._agent_registry.lifecycle_binding(spec.name)
        attempts.append((binding["sessionId"], binding["runtime"]))
        if concurrent and len(attempts) == 1:
            app.agents.rename(before.actor, "newer-name")
        raise RuntimeError("controlled connector refusal")

    lifecycle_host(fail)
    response = _wire_af_unix(app, "agent.start", {"name": before.actor, "harness": "pi", "mode": "interactive", "cwd": str(tmp_path), "model": "chosen", "sessionRef": "session-1"})
    assert attempts and set(attempts) == {("session-1", "interactive")}, response
    assert response["error"]["code"] == "TERMINAL_HOST_UNAVAILABLE", response
    current = app.agents.current(before.actor)
    if concurrent:
        assert response["error"]["data"]["restoreError"]["code"] == "RESUME_AGENT_RESTORE_FAILED"
        assert current.display_name == "newer-name"
        assert current.entity_token == before.entity_token
    else:
        assert "restoreError" not in (response["error"].get("data") or {}), response
        assert current == before


@pytest.mark.parametrize("mode", ["interactive", "headless"])
def test_interactive_binding_mode_without_session(app, pinned_binary, lifecycle_host, tmp_path, mode):
    from tests.daemon.harnesses.actors.authority.support import _Process

    modes = []

    def launch(spec):
        assert spec.headless == (mode == "headless")
        modes.append(app._agent_registry.lifecycle_binding(spec.name)["runtime"])
        return _Process()

    lifecycle_host(launch)
    started = _wire_af_unix(app, "agent.start", {"name": "worker", "harness": "claude", "mode": mode, "cwd": str(tmp_path)})
    assert started.get("result", {}).get("running") is True, started
    assert modes == [mode]


def test_two_active_members_survive_selective_release_and_generation_replay(
    app, pinned_binary, lifecycle_host, tmp_path, monkeypatch
):
    from dataclasses import replace

    from hyprial.daemon.impl.lifecycle_manager import LifecycleOperation
    from hyprial.identity import BindAgentCommand, ReleaseAgentCommand
    from hyprial.kernel import HarnessLaunchSpec, LifecycleMutationCompleted, LifecycleMutationRequest
    from tests.daemon.harnesses.actors.authority.support import _Process
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    agent = app.agents.create("worker")
    app.agents.record_session(agent.actor, harness="claude", session_id="parent-history")
    pi_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_dir))
    launches = {"author": [], "editor": []}
    for member in launches:
        cwd = tmp_path / member
        cwd.mkdir()
        _pi_transcript(pi_dir, cwd, f"{member}-session")

    class Process(_Process):
        session_ref: str

    def launch(spec):
        process = Process()
        process.session_ref = spec.session_ref or f"fresh-{spec.member}"
        launches[spec.member].append((spec, process))
        return process

    lifecycle_host(launch)
    domains = app._agent_session_domains
    registry = app._agent_registry

    def start(member, **params):
        response = _wire_af_unix(app, "agent.start", {
            "name": agent.actor, "member": member, "harness": "pi", "mode": "interactive",
            "cwd": str(tmp_path / member), **params,
        })
        assert response.get("result", {}).get("running") is True, response
        assert "harnessHandover" not in response["result"]
        return response["result"]

    def rows():
        return {spec.member: spec for spec in app.desired_state.load().harnesses}

    def observed(member):
        uri = app._lifecycle_spec(rows()[member]).actor
        binding = registry.lifecycle_binding(uri)
        assert binding and binding["actor"] == uri
        token, active = registry._db.execute(
            "SELECT resource_token, active FROM lifecycle_resources WHERE resource_key = ?",
            (f"binding:{uri}",),
        ).fetchone()
        assert active and token
        key = domains.agent.read_binding_key(uri)
        assert key[0] > 0
        ref = app._harnesses.session_refs()[("pi", agent.actor, member)]
        spec, process = launches[member][-1]
        assert process.running and process.stops == 0
        assert rows()[member].status == "running"
        return token, key, binding["sessionId"], ref, id(process), len(launches[member])

    def deactivate(operation):
        selected = app._lifecycle_spec(rows()["editor"])
        target = replace(selected, expected_entity_token=agent.entity_token)
        app._run_lifecycle_operation(LifecycleOperation.deactivate(operation, target))
        assert registry.lifecycle_binding(target.actor) is None
        assert launches["editor"][-1][1].stops == 1
        assert observed("author") == sibling
        return target.actor

    app.desired_state.upsert_harness(HarnessLaunchSpec(
        "pi", agent.actor, False, member="editor", cwd=str(tmp_path / "editor"),
        session_ref="editor-session", status="stopped",
    ))
    assert start("author", sessionRef="author-session")["sessionRef"] == "author-session"
    assert rows()["editor"].status == "stopped"
    assert start("editor")["sessionRef"] == "editor-session"
    for member in launches:
        assert launches[member][-1][0].session_ref == f"{member}-session"
    sibling = observed("author")
    previous = observed("editor")
    assert previous[0] != sibling[0]
    assert sibling[2:4] == ("author-session", "author-session")
    editor_uri = deactivate("stop-editor")
    assert "editor" not in rows()
    assert start("editor", sessionRef="editor-session")["sessionRef"] == "editor-session"
    assert launches["editor"][-1][0].session_ref == "editor-session"
    resumed = observed("editor")
    assert resumed[0] != previous[0] and resumed[1][0] > previous[1][0]
    assert observed("author") == sibling

    for payload in (
        ReleaseAgentCommand("lifecycle:old-editor:compensation:0", editor_uri),
        BindAgentCommand("lifecycle:old-editor:compensation:1", editor_uri, "pi", "interactive", "editor-session"),
    ):
        correlation = payload.correlation_id
        attempt = correlation.removeprefix("lifecycle:")
        stale = LifecycleMutationRequest(
            correlation, attempt, "old-editor", previous[0], payload, expected_entity_token=agent.entity_token,
        )
        for _ in range(2):
            completion = domains.call_agent(stale, LifecycleMutationCompleted)
            assert not completion.provenance.changed
            assert observed("editor") == resumed
            assert observed("author") == sibling

    deactivate("release-editor")
    assert "editor" not in rows()
    assert "sessionRef" not in start("editor")
    assert launches["editor"][-1][0].session_ref is None
    fresh = observed("editor")
    assert fresh[0] != resumed[0] and fresh[2:4] == (None, "fresh-editor")
    assert observed("author") == sibling
    assert app.agents.current(agent.actor).last_session_id == "parent-history"
    assert [item.entity_token for item in app.agents.list()] == [agent.entity_token]
