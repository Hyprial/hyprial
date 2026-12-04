"""U2 ownership tripwires for PAC/workflow-v1 decoupling."""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

from mobe.core.domain.messaging.dispatch.admission import DISPATCH_ROLES
from mobe.core.domain.messaging.dispatch.identity import (
    DISPATCH_SERVICE_ACTOR_NAME,
    dispatch_service_actor_uri,
)

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "src" / "mobe"
PAC = SRC / "core/domain/pac"
MESSAGING = SRC / "core/domain/messaging"
SHARED_MODULES = (
    SRC / "kernel/impl/primitives/duration.py",
    MESSAGING / "dispatch/admission.py",
    MESSAGING / "dispatch/identity.py",
    PAC / "actors/assignments.py",
    PAC / "storage/assignments.py",
    PAC / "actors/reconcile.py",
    MESSAGING / "inbox/links/io.py",
    PAC / "actors/daemon.py",
)
WORKFLOW_PACKAGES = ("mobe.workflow", "mobe.daemon.impl.pac.workflows", "mobe.core.domain.pac.workflows")


def _tree(path: Path) -> ast.Module:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert tree.body, path
    return tree


def test_shared_foundations_have_no_workflow_package_import() -> None:
    offenders: list[str] = []
    for path in SHARED_MODULES:
        package = ".".join(("mobe", *path.parent.relative_to(SRC).parts))
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.ImportFrom):
                module = resolve_name("." * node.level + (node.module or ""), package)
                names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                if any(name == face or name.startswith(f"{face}.") for face in WORKFLOW_PACKAGES):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: {name}")
    assert offenders == []


def test_legacy_modules_no_longer_own_the_moved_definitions() -> None:
    for module in ("schema", "store", "registry", "executor", "service", "ports", "observation", "inbox_io"):
        assert not (SRC / "workflow" / f"{module}.py").exists()
    _tree(PAC / "workflows/runtime/__init__.py")
    _tree(PAC / "storage/legacy.py")
    assert not (SRC / "daemon" / "dispatch_gate.py").exists()


def test_dispatch_roles_and_sender_identity_are_stable_shared_contracts() -> None:
    assert DISPATCH_ROLES == frozenset({"plan", "dispatch", "review", "execute"})
    assert DISPATCH_SERVICE_ACTOR_NAME == "dispatch-coordinator"
    assert dispatch_service_actor_uri("allen", "node") == (
        "agent:allen:node:dispatch-coordinator"
    )
