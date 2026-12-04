# Decisions (actor-rustify P4, P8):
# - The repository checks run the gate against the real tree.  P7 emptied the
#   holder list and P8 deleted the compatibility facade and the shrinking-only
#   manifest/ceiling machinery, so the repository assertion is simply that no
#   file outside the engine region and the composition roots holds the engine.
# - The recall list below is written by hand from the 2026-11-04 holder survey
#   and deliberately does not reuse the scanner, so a scanner that goes blind
#   (finds nothing) or over-matches (flags wrappers and re-exports) is red.  A
#   regex cross-check, independent of the AST walk, also requires every file
#   with a literal held-name call to be reported as a holder.
# - RED evidence is mechanical: the real-tree mutation copies src/mobe and
#   adds a construction to a known non-holder, which must turn the gate red.
# - P7 (2026-11-13): the last five holders leave (5/5 -> 0/0) after the
#   routine service/coordinator, PAC graph authority and both CLI carrier
#   runtimes take cells from an injected/owned ActorHostCustody.  The only
#   literal held-name call left is the composition root's GenerationScheduler.
# - P8 (2026-11-15): ActorRuntime, the compatibility facade, is deleted, so the
#   held-name set no longer carries it; mutation and recall fixtures use the
#   retained engine names.
"""Engine-holding rule: an empty holder list and mutation proofs."""

from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

from tests.support.gates.actor_boundary_gate import (
    ENGINE_COMPOSITION_ROOTS,
    ENGINE_HELD_NAMES,
    ENGINE_REEXPORT_SURFACES,
    engine_holders,
    is_engine_source,
    scan_actor_boundaries,
    validate_engine_allowlists,
)

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "src" / "mobe"

KNOWN_HOLDERS: dict[str, frozenset[str]] = {}

KNOWN_NON_HOLDERS = (
    "core/domain/messaging/dispatch/runtime/holds.py",
    "core/app/application/__init__.py",
    "core/app/application/messaging/operator_alarm.py",
    "core/edge/services/service_connect/io.py",
    "core/domain/cells/kinds/agent/state/worker_state.py",
    "core/app/usage/actor.py",
    "kernel/impl/log/writer.py",
    "kernel/impl/hooks/bus.py",
    "core/edge/adapters/transport/transport/session_actor.py",
    "kernel/__init__.py",
    "kernel/interface.py",
    "core/domain/pac/actors/coordinator/__init__.py",
    "core/domain/pac/actors/coordinator/core.py",
    "core/domain/pac/actors/coordinator/types.py",
    "core/domain/pac/actors/daemon.py",
    "core/app/application/wiring/services.py",
    "core/runtime/harness/streaming/failure.py",
    "core/edge/adapters/harness/codex/carrier.py",
    "core/runtime/agent/home/effects.py",
    "core/app/processes/orphan_processes.py",
    "core/app/processes/process_owner.py",
    "core/runtime/harness/actor/actor.py",
    "core/runtime/harness/session_actor/actor.py",
    "core/app/state_persistence/impl/desired_state_io.py",
    "core/runtime/harness/actor/behaviors/delivery/__init__.py",
    "core/domain/messaging/inbox/actor/coordinator.py",
    "core/domain/messaging/inbox/tracking/fetch_receipts.py",
    "core/domain/cells/kinds/org/mesh.py",
    "core/domain/cells/kinds/org/network/casdoor/sync.py",
    "core/domain/pac/held_reminder/core.py",
    "core/domain/cells/kinds/agent/actor/_core.py",
    "core/edge/adapters/provider/provider_auth/actor/_authority.py",
    "core/domain/pac/routine/execution/coordinator/__init__.py",
    "core/domain/pac/routine/execution/service.py",
    "core/runtime/harness/carrier/interactive_carrier_runtime.py",
    "core/runtime/harness/turn_delivery/turn/turn_runtime.py",
    "core/domain/pac/graphs/authority/__init__.py",
)

_LITERAL_CALL = re.compile(r"\b(ActorGuardian|EffectLane|GenerationScheduler)(\[[^\]\n]*\])?\(")


def _label(relative: str) -> str:
    return f"src/mobe/{relative}"


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _held(root: Path, **kwargs: frozenset[Path]) -> dict[str, frozenset[str]]:
    return engine_holders(root, **kwargs)


def test_repository_engine_holder_list_is_empty() -> None:
    assert engine_holders(SRC) == {}


def test_repository_engine_allowlists_name_real_files() -> None:
    assert validate_engine_allowlists(SRC) == []
    assert ENGINE_COMPOSITION_ROOTS == {
        Path("core/app/composition/actors/__init__.py")
    }
    assert ENGINE_REEXPORT_SURFACES == {Path("kernel/__init__.py"), Path("kernel/interface.py")}


def test_composition_roots_construct_a_host_and_are_not_exempt() -> None:
    holders = engine_holders(SRC)
    for relative in sorted(ENGINE_COMPOSITION_ROOTS):
        path = SRC / relative
        assert path.is_file(), relative
        tree = ast.parse(path.read_text(encoding="utf-8"))
        built = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "create_actor_host"
        ]
        assert built, f"{relative} is allowlisted but does not call create_actor_host"
        assert _label(str(relative)) not in holders, relative


def test_held_names_include_the_port_objects_by_name() -> None:
    assert {"create_engine", "create_actor_host", "ActorHost"} <= ENGINE_HELD_NAMES
    assert {"ActorGuardian", "GenerationScheduler", "EffectLane"} <= ENGINE_HELD_NAMES
    assert "ActorRuntime" not in ENGINE_HELD_NAMES


def test_hand_written_recall_list_matches_the_scanner() -> None:
    holders = engine_holders(SRC)
    for relative, names in KNOWN_HOLDERS.items():
        assert (SRC / relative).is_file(), relative
        assert holders.get(_label(relative)) == names, relative
    for relative in KNOWN_NON_HOLDERS:
        assert (SRC / relative).is_file(), relative
        assert _label(relative) not in holders, relative


def test_every_literal_engine_call_is_reported_by_the_ast_scan() -> None:
    holders = engine_holders(SRC)
    literal: set[str] = set()
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC)
        if is_engine_source(relative):
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.lstrip()
            if stripped.startswith(("#", "class ", "def ")):
                continue
            if _LITERAL_CALL.search(line):
                literal.add(_label(str(relative)))
    allowed_roots = {_label(str(relative)) for relative in ENGINE_COMPOSITION_ROOTS}
    # P7 emptied the manifest.  The only literal held-name call left is the
    # composition root's GenerationScheduler; any other literal call is a
    # holder the AST scan must have reported.
    assert len(literal) >= len(allowed_roots)
    assert literal <= set(holders) | allowed_roots, sorted(literal - set(holders) - allowed_roots)


def test_real_tree_mutation_turns_the_gate_red(tmp_path: Path) -> None:
    tree = tmp_path / "mobe"
    shutil.copytree(SRC, tree, ignore=shutil.ignore_patterns("__pycache__", "_gui", "*.pyc"))
    carrier = tree / "core/edge/adapters/harness/codex/carrier.py"
    carrier.write_text(
        carrier.read_text(encoding="utf-8")
        + "\n\ndef _mutant() -> object:\n"
        "    from mobe.kernel import EffectLane\n\n"
        "    return EffectLane(capacity=1)\n",
        encoding="utf-8",
    )
    holds = tree / "core/domain/pac/graphs/authority/__init__.py"
    holds.write_text(
        holds.read_text(encoding="utf-8")
        + "\n\ndef _mutant_scheduler() -> object:\n"
        "    from mobe.kernel import GenerationScheduler\n\n"
        "    return GenerationScheduler()\n",
        encoding="utf-8",
    )
    violations = scan_actor_boundaries(tree)
    assert {(item.rule, item.path) for item in violations} == {
        ("engine-holding", "src/mobe/core/edge/adapters/harness/codex/carrier.py"),
        ("engine-holding", "src/mobe/core/domain/pac/graphs/authority/__init__.py"),
    }


def test_mutation_construction_in_a_non_allowlisted_file_is_red(tmp_path: Path) -> None:
    _write(tmp_path, "core/app/owner.py", "from mobe.kernel import EffectLane\nlane = EffectLane[int](capacity=1)\n")
    violations = scan_actor_boundaries(tmp_path)
    assert {item.detail for item in violations} == {"import EffectLane", "construct EffectLane"}
    assert {item.rule for item in violations} == {"engine-holding"}


def test_mutation_every_held_name_and_spelling_is_a_holding(tmp_path: Path) -> None:
    _write(tmp_path, "core/app/a.py", "from mobe.core.engine.port import create_engine, create_actor_host, ActorHost\n")
    _write(tmp_path, "core/app/b.py", "from mobe.kernel import ActorGuardian as Guardian\n")
    _write(tmp_path, "core/app/c.py", "import mobe.kernel as k\nk.GenerationScheduler()\n")
    _write(tmp_path, "core/app/d.py", "import mobe.kernel as k\nfactory = getattr(k, 'ActorGuardian')\n")
    _write(tmp_path, "core/app/e.py", "from ..engine import EffectLane\n")
    _write(tmp_path, "core/app/f.py", "from mobe.core import engine\n")
    _write(tmp_path, "core/app/g.py", "def build(port):\n    return port.create_actor_host()\n")
    assert _held(tmp_path) == {
        _label("core/app/a.py"): {"create_engine", "create_actor_host", "ActorHost"},
        _label("core/app/b.py"): {"ActorGuardian"},
        _label("core/app/c.py"): {"GenerationScheduler"},
        _label("core/app/d.py"): {"ActorGuardian"},
        _label("core/app/e.py"): {"EffectLane"},
        _label("core/app/f.py"): {"mobe.core.engine"},
        _label("core/app/g.py"): {"create_actor_host"},
    }


def test_mutation_engine_module_imports_and_unknown_siblings_are_holdings(tmp_path: Path) -> None:
    _write(tmp_path, "core/app/a.py", "import mobe.core.engine\n")
    _write(tmp_path, "core/app/b.py", "from mobe.core.engine import backends\n")
    _write(tmp_path, "core/app/c.py", "from mobe.core import engine\n")
    _write(tmp_path, "core/engine/backends/abi.py", "class EffectLane: pass\n")
    _write(tmp_path, "core/app/d.py", "from mobe.core.engine.backends import abi\n")
    for sibling in ("teleport", "transfer", "unknown"):
        _write(tmp_path, f"core/engine/{sibling}/leak.py", "class EffectLane: pass\n")

    assert engine_holders(tmp_path) == {
        _label("core/app/a.py"): {"mobe.core.engine"},
        _label("core/app/b.py"): {"mobe.core.engine.backends"},
        _label("core/app/c.py"): {"mobe.core.engine"},
        _label("core/app/d.py"): {"mobe.core.engine.backends.abi"},
        **{
            _label(f"core/engine/{sibling}/leak.py"): {"EffectLane"}
            for sibling in ("teleport", "transfer", "unknown")
        },
    }


def test_mutation_subclasses_and_shadows_are_holdings(tmp_path: Path) -> None:
    _write(tmp_path, "core/engine/effects.py", "class EffectLane:\n    pass\n\nclass TimedLane(EffectLane):\n    pass\n")
    _write(tmp_path, "core/app/user.py", "from mobe.kernel import TimedLane\nTimedLane()\n")
    _write(tmp_path, "core/app/sub.py", "from mobe.kernel import EffectLane\n\nclass MyLane(EffectLane[int]):\n    pass\n")
    _write(tmp_path, "core/app/sub_user.py", "from mobe.core.app.sub import MyLane\nMyLane()\n")
    _write(tmp_path, "core/app/pac.py", "from typing import Protocol\n\nclass GenerationScheduler(Protocol):\n    pass\n")
    assert _held(tmp_path) == {
        _label("core/app/user.py"): {"TimedLane"},
        _label("core/app/sub.py"): {"EffectLane", "MyLane"},
        _label("core/app/sub_user.py"): {"MyLane"},
        _label("core/app/pac.py"): {"GenerationScheduler"},
    }


def test_mutation_non_holdings_stay_green(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "core/app/typed.py",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from mobe.kernel import EffectLane\n",
    )
    _write(tmp_path, "core/app/foreign.py", "from sqlalchemy import create_engine\ncreate_engine('sqlite://')\n")
    _write(tmp_path, "core/app/contracts.py", "from mobe.core.engine import AdmissionResult\n")
    _write(
        tmp_path,
        "core/app/transfer.py",
        "import mobe.core.engine.transfer\nfrom mobe.core.engine import teleport\n",
    )
    _write(tmp_path, "core/app/wrapper.py", "class TurnRuntime:\n    pass\n\nDaemonScheduler = TurnRuntime\n")
    _write(tmp_path, "kernel/__init__.py", "from mobe.core.engine import EffectLane as EffectLane\n")
    _write(tmp_path, "core/app/root.py", "from mobe.kernel import EffectLane\nEffectLane()\n")
    assert _held(tmp_path, composition_roots=frozenset({Path("core/app/root.py")})) == {}


def test_mutation_reexport_surface_may_import_but_not_construct(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "kernel/interface.py",
        "from mobe.core.engine import EffectLane\nDEFAULT = EffectLane(capacity=1)\n",
    )
    holdings = scan_actor_boundaries(tmp_path)
    assert [(item.path, item.detail) for item in holdings] == [
        (_label("kernel/interface.py"), "construct EffectLane")
    ]


def test_mutation_stale_allowlist_is_red(tmp_path: Path) -> None:
    errors = validate_engine_allowlists(
        tmp_path,
        composition_roots=frozenset({Path("core/app/composition/domains.py")}),
        reexport_surfaces=frozenset({Path("core/engine/port/__init__.py")}),
    )
    assert errors == [
        "stale engine composition root allowlist entry: src/mobe/core/app/composition/domains.py",
        "engine re-export surface core/engine/port/__init__.py is inside the engine region already",
    ]
