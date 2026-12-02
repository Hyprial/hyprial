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

    def install(start, *, register_actor=None):
        def registration(*args):
            return SimpleNamespace(close=lambda: None)

        events = CorrelatedDomainEvents()
        actor = HarnessRuntimeActor(SimpleNamespace(start=start), event_sink=events, desired_state=app.desired_state,
                                   agent_identity=AgentIdentityProjectionView(app._agent_session_domains))
        app._harnesses = HarnessPortClient(actor, events)
        app._inbox = SimpleNamespace(receive=lambda _: None, has_received=lambda _: False, has_fetched=lambda _: False)
        app._presence = SimpleNamespace(actor_online=lambda _: False, is_blocked=lambda _: False)
        app._start_lifecycle_manager(transport=SimpleNamespace(declare_liveliness=registration, subscribe=registration, declare_queryable=registration),
                                     inbox=app._inbox, local_delivery=SimpleNamespace(register_actor=register_actor or registration), harnesses=app._harnesses)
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


@pytest.mark.parametrize("selection", ["same", "changed", "reapproved", "explicit-args", "implicit", "implicit-alias"])
@pytest.mark.parametrize("store_approval", [False, True])
def test_stopped_pi_approval_is_bound_to_its_directory(
    app, pinned_binary, lifecycle_host, tmp_path, monkeypatch, record_property, selection, store_approval,
):
    import subprocess
    from time import monotonic_ns

    from hyprial.daemon.impl.harnesses.actor.actor import HarnessRuntimeActor
    from hyprial.daemon.impl.harnesses.pi.loader import resolve_approved_pi_project
    from hyprial.daemon.impl.harnesses.runtime.ports import EnsureHarnessCommand
    from hyprial.kernel import HarnessLaunchSpec
    from tests.daemon.harnesses.actors.authority.support import _Process
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    owner = app.agents.create("worker", harness_args={"pi": ["--approve"]} if store_approval else {})
    old = tmp_path / "old"
    other = tmp_path / "other"
    pi_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_dir))
    for cwd in (old, other):
        cwd.mkdir()
        subprocess.run(["git", "init", "--quiet", str(cwd)], check=True)
        _pi_transcript(pi_dir, cwd, "retained")
    saved_cwd = old
    if selection == "implicit-alias":
        saved_cwd = tmp_path / "saved-workspace"
        saved_cwd.symlink_to(other, target_is_directory=True)
    stopped = HarnessLaunchSpec(
        "pi", owner.actor, True, member="editor", cwd=str(saved_cwd),
        args=("--offline", "--approve"), session_ref="retained", status="stopped",
    )
    app.desired_state.upsert_harness(stopped)
    admissions = []
    attempts = []
    processes = []
    on_lifecycle = HarnessRuntimeActor._on_lifecycle

    def observe_lifecycle(self, request):
        if isinstance(request.payload, EnsureHarnessCommand):
            admissions.append((request.operation_id, request.attempt_token, monotonic_ns()))
        return on_lifecycle(self, request)

    class Process(_Process):
        session_ref = "retained"

    def launch(spec):
        attempts.append((spec, monotonic_ns()))
        resolve_approved_pi_project(cwd=spec.cwd, runtime_args=spec.args)
        process = Process()
        processes.append(process)
        return process

    monkeypatch.setattr(HarnessRuntimeActor, "_on_lifecycle", observe_lifecycle)
    lifecycle_host(launch)
    assert not admissions and not attempts
    cwd = old if selection in {"same", "implicit"} else other
    params = {"name": owner.actor, "member": "editor"}
    if not selection.startswith("implicit"):
        params["cwd"] = str(cwd)
    if selection == "reapproved":
        params["approve"] = True
    if selection == "explicit-args":
        params["args"] = ["--offline", "--approve"]
    requested_at = monotonic_ns()
    response = _wire_af_unix(app, "agent.start", params)
    returned_at = monotonic_ns()
    trace = [
        (operation, token, spec.name, spec.harness, spec.member, admitted_at - requested_at, launched_at - requested_at)
        for (operation, token, admitted_at), (spec, launched_at) in zip(admissions, attempts)
    ]
    record_property("pi_launch_trace_ns", repr(trace))
    record_property("pi_start_return_ns", returned_at - requested_at)
    assert len(admissions) == len(attempts) and attempts, (admissions, attempts)
    assert len({(operation, token) for operation, token, *_ in trace}) == 1, trace
    assert all(requested_at <= admitted < launched <= returned_at for (_, _, admitted), (_, launched)
               in zip(admissions, attempts, strict=True)), trace
    assert all(launched < next_admitted for (_, launched), (_, _, next_admitted)
               in zip(attempts, admissions[1:])), trace
    denied = selection in {"changed", "implicit-alias"}
    if denied:
        assert response.get("error", {}).get("code") == "PI_P2_LAUNCH_UNTRUSTED", response
        assert app.desired_state.load().harnesses == (stopped,)
        assert not processes
    else:
        assert response.get("result", {}).get("sessionRef") == "retained", response
        assert len(attempts) == len(processes) == 1
    expected_args = ("--offline",) if denied else ("--offline", "--approve")
    assert {(spec.name, spec.harness, spec.member, spec.cwd, spec.args) for spec, _ in attempts} == {
        (owner.actor, "pi", "editor", str(cwd), expected_args),
    }
    assert app.agents.current(owner.actor).args_for("pi") == (("--approve",) if store_approval else ())


@pytest.mark.parametrize("failure", ["wrong-ref", "unready", "later-write", "later-generation"])
def test_strict_resume_failure_preserves_stopped_member_intent(
    app, pinned_binary, lifecycle_host, tmp_path, monkeypatch, failure,
):
    from dataclasses import replace

    from hyprial.daemon.impl.lifecycle_manager import LifecycleOperation
    from hyprial.kernel import HarnessLaunchSpec, ipc_errors
    from tests.daemon.harnesses.actors.authority.support import _Process
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    owner = app.agents.create("worker")
    pi_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_dir))
    _pi_transcript(pi_dir, tmp_path, "retained")
    prior = HarnessLaunchSpec("pi", owner.actor, True, member="editor", cwd=str(tmp_path),
                              args=("--offline",), session_ref="retained", status="stopped")
    later = replace(prior, args=("--offline", "--approve"))
    app.desired_state.upsert_harness(prior)
    apps = []
    replacement = []
    retrying = False

    class Process(_Process):
        session_ref = "retained"

    def launch(spec):
        process = Process()
        apps.append((spec, process))
        return process

    lifecycle_host(launch)
    port = app._harnesses
    real_wait = type(port).wait_ready
    real_refs = type(port).session_refs

    def wait_ready(self, *args, **kwargs):
        if failure == "unready" and not retrying:
            return False
        return real_wait(self, *args, **kwargs)

    def session_refs(self):
        refs = real_refs(self)
        if not retrying:
            if failure == "later-write":
                app.desired_state.remove_harness("pi", owner.actor, "editor")
                app.desired_state.upsert_harness(later)
                assert app.desired_state.load().harnesses == (later,)
            if failure == "later-generation" and not replacement:
                current = app.desired_state.load().harnesses[0]
                app._run_lifecycle_operation(LifecycleOperation.deactivate(
                    "replace-resume-stop", app._lifecycle_spec(current),
                ))
                target = app._lifecycle_spec(replace(later, status="running"))
                app._run_lifecycle_operation(LifecycleOperation.resume("replace-resume-start", target))
                replacement.append((
                    app.desired_state.load(), app._agent_registry.lifecycle_binding(target.actor),
                ))
            return {**refs, ("pi", owner.actor, "editor"): "wrong"}
        return refs

    monkeypatch.setattr(type(port), "wait_ready", wait_ready)
    monkeypatch.setattr(type(port), "session_refs", session_refs)
    params = {"name": owner.actor, "member": "editor"}
    response = _wire_af_unix(app, "agent.start", params)
    assert response.get("error", {}).get("code") == ipc_errors.STRICT_RESUME_FAILED, response
    assert response["error"]["data"]["established"] == (None if failure == "unready" else "wrong")
    if failure == "later-generation":
        assert len(replacement) == 1 and len(apps) == 2
        observed, binding = replacement[0]
        current = app.desired_state.load()
        assert current.harnesses == observed.harnesses
        assert current.lifecycle_resources == observed.lifecycle_resources
        assert app._agent_registry.lifecycle_binding(app._lifecycle_spec(current.harnesses[0]).actor) == binding
        assert apps[0][1].stops == 1 and apps[1][1].running and apps[1][1].stops == 0
        return
    assert len(apps) == 1
    expected = later if failure == "later-write" else prior
    assert app.desired_state.load().harnesses == (expected,)
    assert apps[0][1].stops == 1
    retrying = True
    response = _wire_af_unix(app, "agent.start", params)
    assert response.get("result", {}).get("sessionRef") == prior.session_ref, response
    assert apps[-1][0].args == expected.args
    assert apps[-1][0].cwd == prior.cwd
    assert app.desired_state.load().harnesses[0].status == "running"


@pytest.mark.parametrize("later_write", [False, True], ids=["original-intent", "later-intent"])
@pytest.mark.parametrize("member", ["worker", "editor"], ids=["default-member", "named-member"])
def test_route_failure_undoes_resume_of_stopped_member_without_session_ref(
    app, pinned_binary, lifecycle_host, tmp_path, monkeypatch, member, later_write,
):
    from dataclasses import replace
    from types import SimpleNamespace

    from hyprial.daemon.impl.lifecycle_manager.process import LifecycleProcessManager
    from hyprial.daemon.impl.lifecycle_manager.vocabulary import LifecycleStepFailed
    from hyprial.kernel import HarnessLaunchSpec, ipc_errors
    from tests.daemon.harnesses.actors.authority.support import _Process

    agent = app.agents.create("worker", model="before")
    prior = HarnessLaunchSpec("pi", agent.actor, True, member=member, cwd=str(tmp_path),
                              args=("--offline",), status="stopped")
    later = replace(prior, args=("--offline", "--approve"))
    app.desired_state.upsert_harness(prior)
    launches = []
    route_states = []
    fail = True

    def launch(spec):
        process = _Process()
        launches.append((spec, process))
        return process

    def register_actor(_):
        if not launches or not fail:
            return SimpleNamespace(close=lambda: None)
        if not route_states:
            assert launches[0][1].running
            assert app.desired_state.load().harnesses[0].status == "running"
            if later_write:
                app.desired_state.remove_harness("pi", agent.actor, member)
                app.desired_state.upsert_harness(later)
            route_states.append(app.desired_state.load())
        raise RuntimeError("controlled managed route refusal")

    if member == agent.actor:
        perform = LifecycleProcessManager._perform

        def fail_managed_step(self, operation_id, ordinal, step, direction):
            if fail and step.name == "route.managed.ensure" and direction == "forward":
                try:
                    register_actor(step.spec.actor)
                except RuntimeError as error:
                    raise LifecycleStepFailed(str(error), code=ipc_errors.ROUTE_IO_FAILED) from error
            return perform(self, operation_id, ordinal, step, direction)

        monkeypatch.setattr(LifecycleProcessManager, "_perform", fail_managed_step)
    lifecycle_host(launch, register_actor=register_actor)
    params = {"name": agent.actor, "member": member, "model": "after"}
    first = _wire_af_unix(app, "agent.start", params)
    assert first.get("error", {}).get("code") == ipc_errors.ROUTE_IO_FAILED, first
    assert route_states and launches[0][0].session_ref is None
    restored = app.desired_state.load()
    expected = later if later_write else prior
    assert (launches[0][1].stops, restored.harnesses) == (1, (expected,))
    if later_write:
        assert restored.lifecycle_resources == route_states[0].lifecycle_resources
    assert app.agents.current(agent.actor).entity_token == agent.entity_token
    assert app._agent_registry.lifecycle_binding(app._lifecycle_spec(prior).actor) is None, first
    fail = False
    retried = _wire_af_unix(app, "agent.start", {"name": agent.actor, "member": member})
    assert retried.get("result", {}).get("running"), (first, retried)
    assert launches[1][0].args == expected.args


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


@pytest.mark.parametrize("collision", ["start", "release", "stopped"])
def test_member_slot_rejects_another_agent(
    app, pinned_binary, lifecycle_host, tmp_path, collision,
):
    from hyprial.daemon.impl.lifecycle_manager import LifecycleOperation
    from hyprial.kernel import DaemonRequestError, HarnessLaunchSpec
    from tests.daemon.harnesses.actors.authority.support import _Process

    owner = app.agents.create("first")
    other = app.agents.create("second")
    attempts = []

    def launch(spec):
        process = _Process()
        attempts.append((spec, process))
        return process

    def start(agent):
        return _wire_af_unix(app, "agent.start", {
            "name": agent.actor, "member": "editor", "harness": "pi", "cwd": str(tmp_path),
        })

    lifecycle_host(launch)
    registry = app._agent_registry
    spec = HarnessLaunchSpec("pi", owner.actor, True, member="editor", cwd=str(tmp_path), status="stopped")
    other_spec = HarnessLaunchSpec("pi", other.actor, True, member="editor", cwd=str(tmp_path))
    uri = app._lifecycle_spec(spec).actor
    other_uri = app._lifecycle_spec(other_spec).actor
    if collision == "stopped":
        app.desired_state.upsert_harness(spec)
    else:
        active = start(owner)
        assert active.get("result", {}).get("running"), active
    before = app.desired_state.load().harnesses
    binding = registry.lifecycle_binding(uri)
    other_before = app.agents.current(other.actor)
    for attempt in range(2):
        if collision == "release":
            operation = LifecycleOperation.deactivate(f"release-other-{attempt}", app._lifecycle_spec(other_spec))
            with pytest.raises(DaemonRequestError) as exc:
                app._run_lifecycle_operation(operation)
            assert exc.value.code == "AGENT_ALREADY_RUNNING"
        else:
            response = start(other)
            assert response.get("error", {}).get("code") == "AGENT_ALREADY_RUNNING", response
        assert app.desired_state.load().harnesses == before
        assert registry.lifecycle_binding(uri) == binding
        assert registry.lifecycle_binding(other_uri) is None
        assert app.agents.current(other.actor) == other_before
        assert len(attempts) == (0 if collision == "stopped" else 1)
        if attempts:
            assert attempts[0][1].running and attempts[0][1].stops == 0

    if collision == "stopped":
        assert start(owner).get("result", {}).get("running") is True
    else:
        operation = LifecycleOperation.deactivate("release-owner", app._lifecycle_spec(before[0]))
        app._run_lifecycle_operation(operation)
        assert attempts[0][1].stops == 1
        assert start(other).get("result", {}).get("running") is True
        assert app.desired_state.load().harnesses[0].name == other.actor


@pytest.mark.parametrize("registered", [False, True])
def test_member_slot_has_one_owner_during_start_and_after_delayed_release(
    app, pinned_binary, lifecycle_host, tmp_path, monkeypatch, registered,
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from hyprial.daemon.impl.application.actors import agent_start
    from hyprial.daemon.impl.composition.events import DomainCommandError
    from hyprial.daemon.impl.desired_state.documents import HarnessMemberOwnerConflict
    from hyprial.daemon.impl.harnesses.runtime.ports import (
        EnsureHarnessCommand, HarnessLaunchProjection, RemoveHarnessCommand,
    )
    from hyprial.daemon.impl.lifecycle_manager import LifecycleOperation
    from hyprial.kernel import LifecycleMutationCompleted, LifecycleMutationRequest
    from tests.daemon.harnesses.actors.authority.support import _Process

    owner = app.agents.create("first")
    other = app.agents.create("second") if registered else None
    other_name = app.agents.native_actor("second")
    launched = Event()
    unblock = Event()
    other_entered = Event()
    processes = []
    original_start = agent_start.start_member

    def enter(application, agent, launch, create, spec, **kwargs):
        if spec.name == other_name:
            other_entered.set()
        return original_start(application, agent, launch, create, spec, **kwargs)

    def launch(spec):
        process = _Process()
        processes.append((spec, process))
        if spec.name == owner.actor:
            launched.set()
            assert unblock.wait(5)
        return process

    def start(name):
        return _wire_af_unix(app, "agent.start", {
            "name": name, "member": "editor", "harness": "pi", "cwd": str(tmp_path),
        })

    def resource():
        return next(item for item in app.desired_state.load().lifecycle_resources
                    if item.resource_key == "harness:pi:editor")

    monkeypatch.setattr(agent_start, "start_member", enter)
    lifecycle_host(launch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(start, owner.actor)
        try:
            assert launched.wait(5)
            second = pool.submit(start, other_name)
            assert other_entered.wait(5)
            assert app.desired_state.load().harnesses == ()
            old = resource()
            assert old.active and old.payload["name"] == owner.actor
            competing = LifecycleMutationRequest(
                "competing-member", "competing-member", "competing-member", None,
                EnsureHarnessCommand("competing-member", HarnessLaunchProjection(
                    "pi", other_name, True, member="editor",
                )),
            )
            with pytest.raises(HarnessMemberOwnerConflict):
                app.desired_state.apply_harness_lifecycle(competing)
            assert resource() == old
        finally:
            unblock.set()
        first_response = first.result(timeout=10)
        second_response = second.result(timeout=10)
    assert first_response.get("result", {}).get("running") is True, first_response
    assert second_response.get("error", {}).get("code") == "AGENT_ALREADY_RUNNING", second_response
    first_row, = app.desired_state.load().harnesses
    assert first_row.name == owner.actor and len(processes) == 1
    assert resource().resource_token == old.resource_token
    assert processes[0][1].running and processes[0][1].stops == 0
    assert app.agents.current(other_name) == other
    first_target = app._lifecycle_spec(first_row)
    release = LifecycleOperation.deactivate("transfer-member-slot", first_target)
    app._run_lifecycle_operation(release)
    assert processes[0][1].stops == 1
    accepted = start(other_name)
    assert accepted.get("result", {}).get("running") is True, accepted
    new = resource()
    assert new.active and new.resource_token != old.resource_token
    new_row, = app.desired_state.load().harnesses
    new_uri = app._lifecycle_spec(new_row).actor
    binding = app._agent_registry.lifecycle_binding(new_uri)
    assert binding and new_row.name == other_name
    assert app._agent_registry.lifecycle_binding(first_target.actor) is None

    stale = LifecycleMutationRequest(
        "delayed-member-release", "delayed-member-release", "delayed-member-release", old.resource_token,
        RemoveHarnessCommand("delayed-member-release", "pi", owner.actor, member="editor"),
    )
    app._run_lifecycle_operation(release)
    for _ in range(2):
        with pytest.raises(DomainCommandError) as err:
            app._harnesses.call(stale, LifecycleMutationCompleted, timeout=5)
        assert err.value.code == "AGENT_ALREADY_RUNNING"
        assert resource() == new
        assert app.desired_state.load().harnesses == (new_row,)
        assert app._agent_registry.lifecycle_binding(new_uri) == binding
        assert processes[-1][1].running and processes[-1][1].stops == 0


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
