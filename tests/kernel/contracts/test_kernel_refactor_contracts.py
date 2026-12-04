"""Kernel boundaries and behavior preserved by the five-domain refactor."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, is_dataclass
import importlib
import pickle
import subprocess
import sys
from pathlib import Path

import pytest


def test_kernel_has_no_upper_domain_imports() -> None:
    root = Path(__file__).resolve().parents[3] / 'src/mobe/kernel'
    edges = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            for name in names:
                if name.startswith(
                    ("mobe.identity", "mobe.daemon", "mobe.biz", "mobe.shell")
                ):
                    edges.append((str(path.relative_to(root)), node.lineno, name))
    assert edges == []


def test_kernel_modules_fit_structural_limits() -> None:
    root = Path(__file__).resolve().parents[3] / 'src/mobe/kernel'
    for directory in [root, *root.rglob("*")]:
        if not directory.is_dir() or "__pycache__" in directory.parts:
            continue
        files = [path for path in directory.iterdir() if path.is_file()]
        source = [path for path in files if path.suffix == ".py"]
        if source:
            assert len(files) <= 7, (directory, len(files))
        for path in source:
            assert len(path.read_bytes().splitlines()) <= 1000, path


_LAZY_EXPORTS_BY_MODULE = {
    "mobe.core.engine": (
        "ActorEvent",
        "ActorEventKind",
        "ActorHandle",
        "ActorState",
        "DrainReport",
        "ExpectedActorError",
        "STATE_AUTHORITY",
    ),
    "mobe.core.engine.contracts": ("ActorSpec", "AdmissionResult"),
    "mobe.core.engine.effects": ("EffectCompleted", "EffectLane", "EffectRequest"),
    "mobe.core.engine.policies": (
        "DEFAULT_POLICIES",
        "EXTERNAL_IO",
        "PROCESS_LIFECYCLE",
        "SupervisionPolicy",
    ),
    "mobe.core.engine.port": (
        "ActorCell",
        "ActorEngine",
        "ActorEngineConfig",
        "ActorHost",
        "ActorPoolSpec",
        "ActorSpawnRefused",
        "ActorSpawner",
        "create_actor_host",
        "create_engine",
    ),
    "mobe.core.engine.scheduler": ("GenerationScheduler",),
    "mobe.kernel.impl.hooks": (
        "DEFAULT_LANE_QUEUE",
        "EVENT_NAMES",
        "GRAPH_END_STATES",
        "HOOK_EVENT_SCHEMA_VERSION",
        "HOOKS_CONFIG_NAME",
        "INTERCEPT_EVENT_NAMES",
        "GraphEndState",
        "HookBus",
        "HookEvent",
        "HookInterceptPort",
        "HookEventPublisher",
        "HookRegistration",
        "HooksConfig",
        "InterceptDecision",
        "InterceptRequest",
        "LaneProjection",
        "ObserverHook",
        "delivery_event_payload",
        "graph_closed_event_payload",
        "redact_turn_excerpt",
        "safe_turn_identifier",
        "safe_turn_tool_names",
        "turn_event_payload",
        "usage_refreshed_payload",
        "worker_cleanup_complete_event_payload",
    ),
}


def test_kernel_public_face_is_explicit() -> None:
    kernel = importlib.import_module("mobe.kernel")
    interface = importlib.import_module("mobe.kernel.interface")
    lazy_exports = {
        name: (module, name)
        for module, names in _LAZY_EXPORTS_BY_MODULE.items()
        for name in names
    }
    assert interface._ENGINE_AND_HOOK_EXPORTS == lazy_exports
    assert kernel.__getattr__ is interface.__getattr__
    assert kernel.__all__ == interface.__all__
    public = set(kernel.__all__)
    assert len(public) == len(kernel.__all__)
    assert {"ProcessLivenessProbeError", "ManagedHarnessProcess"} <= public
    assert lazy_exports.keys() <= public
    eager = public - lazy_exports.keys()
    assert eager <= vars(kernel).keys()
    assert eager <= vars(interface).keys()

    for name in public:
        assert getattr(kernel, name) is getattr(interface, name), name
    for module, names in _LAZY_EXPORTS_BY_MODULE.items():
        provider = importlib.import_module(module)
        for name in names:
            assert getattr(interface, name) is getattr(provider, name), (module, name)

    assert hasattr(importlib.import_module("mobe.core.engine"), "ActorSnapshot")
    assert hasattr(importlib.import_module("mobe.kernel.impl.hooks"), "TURN_EXCERPT_CHARS")
    for name in ("ActorSnapshot", "TURN_EXCERPT_CHARS", "unregistered_kernel_export"):
        assert name not in public
        for face in (kernel, interface):
            with pytest.raises(AttributeError):
                getattr(face, name)


def test_kernel_pac_dispatch_exports_and_pickle_path_are_retired() -> None:
    names = {"DEADLINE_NODE", "STATE_DONE", "STATE_ESCALATED", "WORK_NODE", "operation_key"}
    for module in ("mobe.kernel", "mobe.kernel.interface"):
        face = importlib.import_module(module)
        assert names.isdisjoint(face.__all__)
        assert not any(hasattr(face, name) for name in names)

    old_module = "mobe.kernel.impl.facts.pac_dispatch_vocab"
    old_reference = b"cmobe.kernel.impl.facts.pac_dispatch_vocab\noperation_key\n."
    with pytest.raises(ModuleNotFoundError) as error:
        pickle.loads(old_reference)
    assert error.value.name == old_module


def test_kernel_compatibility_exports_resolve_on_first_access() -> None:
    code = """
import sys
import mobe.kernel as kernel
from mobe.kernel import interface

names = interface._ENGINE_AND_HOOK_EXPORTS.keys()
for face in (kernel, interface):
    assert names <= set(dir(face)), face.__name__
    assert not names & vars(face).keys(), face.__name__

for face, name, target in (
    (kernel, "ActorCell", "mobe.core.engine.port"),
    (interface, "HookBus", "mobe.kernel.impl.hooks"),
):
    assert target not in sys.modules, target
    value = getattr(face, name)
    assert value is getattr(sys.modules[target], name), name
    assert value is vars(interface)[name], name
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_home_initialization_preserves_order_and_policy_path(tmp_path, monkeypatch) -> None:
    from mobe.kernel import initialize_mobe_home

    selected = tmp_path / "selected"
    monkeypatch.setenv("MOBE_HOME", str(selected))
    observations = []

    def policy(path: Path) -> None:
        observations.append(("policy", path, path.is_dir()))

    assert initialize_mobe_home(ensure_dispatch_policy=policy) == selected
    assert observations == [("policy", selected, True)]


def test_home_initialization_propagates_effect_failures(tmp_path, monkeypatch) -> None:
    from mobe.kernel import initialize_mobe_home

    selected = tmp_path / "selected"
    monkeypatch.setenv("MOBE_HOME", str(selected))
    def policy(_path: Path) -> None:
        raise RuntimeError("policy failed")

    with pytest.raises(RuntimeError, match="policy failed"):
        initialize_mobe_home(ensure_dispatch_policy=policy)
    assert selected.is_dir()


@pytest.mark.parametrize(
    "harness,provider,model,expected",
    [
        ("pi", "deepseek", "deepseek-flash", ("pi", "-p", "--provider", "deepseek", "--model", "deepseek-flash", "--thinking", "high", "hello")),
        ("claude", None, "sonnet", ("claude", "-p", "--model", "sonnet", "hello")),
        ("codex", None, "gpt-5.6-luna", ("codex", "exec", "--skip-git-repo-check", "--model", "gpt-5.6-luna", "hello")),
        ("agy", None, "gemini-3.8-flash", ("agy", "-p", "--output-format", "stream-json", "--model", "gemini-3.8-flash", "hello")),
    ],
)
def test_candidate_probe_argv_is_pure(harness, provider, model, expected) -> None:
    from mobe.kernel import Candidate, build_probe_command

    loaded_upper = {name for name in sys.modules if name.startswith("mobe.daemon")}
    assert Candidate(harness, provider, model).probe_cmd == expected
    assert build_probe_command(harness, model, provider) == expected
    assert {name for name in sys.modules if name.startswith("mobe.daemon")} == loaded_upper


def test_probe_invalid_inputs_keep_errors() -> None:
    from mobe.kernel import build_probe_command

    with pytest.raises(ValueError, match="pi probes require an explicit provider"):
        build_probe_command("pi", "model")
    with pytest.raises(ValueError, match="unsupported harness 'unknown'"):
        build_probe_command("unknown", "model")


def test_managed_process_contract_keeps_runtime_check() -> None:
    from mobe.kernel import ManagedHarnessProcess, ProcessLiveness, ProcessLivenessState

    class Child:
        running = True
        pid = 42

        def liveness(self):
            return ProcessLiveness(ProcessLivenessState.ALIVE, observed=True, pid=self.pid)

        def stop(self):
            self.running = False

    child = Child()
    assert isinstance(child, ManagedHarnessProcess)
    assert child.liveness().pid == 42
    child.stop()
    assert child.running is False


def test_contract_namespace_has_no_wire_execution() -> None:
    contracts = importlib.import_module("mobe.kernel.impl.contracts")
    assert "evaluate_case" not in contracts.__all__
    assert not hasattr(contracts, "evaluate_case")


def test_lifecycle_vocabulary_keeps_frozen_slotted_dataclasses() -> None:
    from mobe.kernel import (
        DomainEffectClaim,
        LifecycleMutationCompleted,
        LifecycleMutationRequest,
        MutationProvenance,
    )

    provenance = MutationProvenance(True, False, "resource")
    request = LifecycleMutationRequest("correlation", "attempt", "operation", None, {})
    completed = LifecycleMutationCompleted("correlation", "attempt", 3, 4, "agent", provenance, {})
    claim = DomainEffectClaim("operation", "attempt", False, True, "resource")
    assert completed.replayed is False
    for value in (provenance, request, completed, claim):
        assert is_dataclass(value)
        assert not hasattr(value, "__dict__")
        with pytest.raises(FrozenInstanceError):
            setattr(value, next(iter(value.__dataclass_fields__)), "changed")
    with pytest.raises(ValueError, match="resource_token must not be blank"):
        MutationProvenance(False, False, " ")
    with pytest.raises(ValueError, match="operation_id must not be blank"):
        LifecycleMutationRequest("correlation", "attempt", " ", None, {})


def test_native_ports_do_not_load_windows_dependencies_on_other_platforms() -> None:
    from mobe.kernel import (
        OwnedProcessGroup,
        create_owned_process_group,
        is_windows_owned_process_group,
        windows_process_identity,
    )

    if sys.platform == "win32":
        pytest.skip("this negative path is specific to non-Windows platforms")
    assert "win32api" not in sys.modules
    process_group = create_owned_process_group(label="kernel test")
    assert type(process_group) is OwnedProcessGroup
    assert process_group._label == "kernel test"
    assert not is_windows_owned_process_group(process_group)
    for call in (lambda: windows_process_identity(42),):
        with pytest.raises(OSError, match="Windows named pipes are unavailable"):
            call()
    assert "win32api" not in sys.modules
