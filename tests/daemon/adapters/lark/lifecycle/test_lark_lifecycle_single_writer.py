"""Lark adapter desired-state ownership.

The adapter mutates desired state only through ``LarkDesiredStatePort``.  One
non-Lark lifecycle compensation is reviewed and allowed:
``_compensate_replace`` in ``core/app/application/actors/lifecycle_ops.py``
removes the headless intent that a failed switch just created.
``_ipc_lifecycle_start`` rejects Lark before either compensation call site.
The allowlist admits one occurrence of the exact source fragment in that file.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
import textwrap

import pytest

from mobe.core.app.application import DaemonApplication
from mobe.core.edge.adapters.platform.lark.runtime.effects import _ProcessEffects
from mobe.core.edge.adapters.platform.lark.runtime.runtime import AdapterRuntime
from mobe.kernel import DaemonRequestError, ipc_errors


SOURCE_ROOT = Path(__file__).resolve().parents[5] / 'src/mobe'
APPLICATION = SOURCE_ROOT / 'core/app/application'


_REVIEWED_NON_LARK_MUTATIONS: dict[str, tuple[str, ...]] = {
    "core/app/application/actors/lifecycle_ops.py": (
        "self.desired_state.remove_harness(spec.harness, spec.name, member=spec.member)",
    ),
}


def _application_desired_mutations(
    source: str, *, relative: str = ""
) -> tuple[str, ...]:
    dedented = textwrap.dedent(source)
    tree = ast.parse(dedented)
    remaining = list(_REVIEWED_NON_LARK_MUTATIONS.get(relative, ()))
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        target = node.func.value
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
            and target.attr == "desired_state"
            and node.func.attr in {"upsert_harness", "remove_harness"}
        ):
            segment = (ast.get_source_segment(dedented, node) or "").strip()
            if segment in remaining:
                remaining.remove(segment)
                continue
            found.append(node.func.attr)
    return tuple(found)


def test_application_adapter_ipc_has_no_desired_state_second_writer() -> None:
    paths = sorted(APPLICATION.rglob("*.py"))
    assert paths, f"no application source scanned under {APPLICATION}"
    for path in paths:
        relative = path.relative_to(SOURCE_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        assert _application_desired_mutations(source, relative=relative) == ()
    runtime_source = inspect.getsource(DaemonApplication._startup_compose_delivery_plane)
    assert "desired_state=LarkDesiredStatePort(self.desired_state)" in runtime_source


def test_reviewed_non_lark_allowlist_matches_exactly_one_line() -> None:
    compensation = inspect.getsource(DaemonApplication._compensate_replace)
    for relative, fragments in _REVIEWED_NON_LARK_MUTATIONS.items():
        lines = (SOURCE_ROOT / relative).read_text(encoding="utf-8").splitlines()
        for fragment in fragments:
            assert sum(line.count(fragment) for line in lines) == 1, (relative, fragment)
            assert fragment in compensation
    assert _application_desired_mutations(compensation) == ("remove_harness",)

    with pytest.raises(DaemonRequestError) as refused:
        DaemonApplication._ipc_lifecycle_start(object(), "lifecycle.start", {"provider": "lark"})
    assert refused.value.code == ipc_errors.USE_ADAPTER_COMMAND


def test_adapter_effect_owns_persistence_and_process_ordering() -> None:
    source = inspect.getsource(_ProcessEffects._run)
    assert 'operation in {"spawn", "activate-spawn"}' in source
    assert 'operation in {"stop", "deactivate-stop"}' in source
    stop_branch = source.index('operation in {"stop", "deactivate-stop"}')
    stop_call = source.index("process.stop()", stop_branch)
    deactivate = source.index("self._desired_state.deactivate(name)", stop_call)
    assert stop_call < deactivate
    assert "self._desired_state.activate(name)" in source


def test_reverse_mutation_detects_application_second_writer() -> None:
    source = textwrap.dedent(inspect.getsource(DaemonApplication._ipc_adapter_stop))
    mutated = source.replace(
        'event = self._lark_client.stop(name)',
        'self.desired_state.remove_harness("lark", name)\n    '
        'event = self._lark_client.stop(name)',
    )
    assert mutated != source
    assert _application_desired_mutations(mutated) == ("remove_harness",)


def test_dynamic_non_lark_mutation_is_not_silently_ignored() -> None:
    source = textwrap.dedent(inspect.getsource(DaemonApplication._ipc_adapter_stop))
    mutated = source.replace(
        'event = self._lark_client.stop(name)',
        'self.desired_state.remove_harness(spec.harness, spec.name)\n    '
        'event = self._lark_client.stop(name)',
    )
    assert mutated != source
    assert _application_desired_mutations(mutated) == ("remove_harness",)


def test_pykka_is_gone_from_the_source_tree() -> None:
    source_root = SOURCE_ROOT
    importers = tuple(
        sorted(
            str(path.relative_to(source_root))
            for path in source_root.rglob("*.py")
            if "import pykka" in path.read_text(encoding="utf-8")
        )
    )
    assert importers == ()
    assert "pykka" not in inspect.getsource(AdapterRuntime)
