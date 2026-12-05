"""Seams of the conversations package (plan §2.0 boundary rules).

Network, the inbox engine, delivery, cells and OrgFS never import conversations.
Conversations reads delivery through the facade ports only: it imports no
inbox engine, application, network or composition module, so the recorder
and ``ConversationBodies`` stay testable over plain ports.
"""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src/mobe"
CONVERSATION_PACKAGE = "core/domain/messaging/conversations"
CONVERSATIONS = "mobe.core.domain.messaging.conversations"
LOWER_PACKAGES = (
    "core/edge/adapters/transport/network",
    "core/domain/messaging/inbox",
    "core/domain/messaging/delivery",
    "core/domain/cells",
    "core/edge/adapters/storage/replicated_spaces",
)
RETIRED_THREAD_PACKAGES = ("core/app/threads", "daemon/impl/threads")
CONVERSATIONS_FORBIDDEN = (
    "mobe.core.domain.messaging.inbox",
    "mobe.core.edge.adapters.transport.network",
    "mobe.core.app.application",
    "mobe.core.app.composition",
    "mobe.core.app.inbox",
    "mobe.core.app.network",
    "mobe.core.app.links",
    "mobe.core.app.threads",
)


def _imports(path: Path) -> set[str]:
    package = ".".join(("mobe", *path.parent.relative_to(SRC).parts))
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_the_package_has_its_faces() -> None:
    root = SRC / CONVERSATION_PACKAGE
    names = {path.relative_to(root).as_posix() for path in root.rglob("*.py")}
    assert {"__init__.py", "bodies.py", "record/recorder.py"} <= names


def test_no_lower_package_imports_conversations() -> None:
    offenders = {}
    for name in (*LOWER_PACKAGES, *RETIRED_THREAD_PACKAGES):
        paths = sorted((SRC / name).rglob("*.py"))
        if name in LOWER_PACKAGES:
            assert paths, name
        for path in paths:
            bad = sorted(module for module in _imports(path) if module.startswith(CONVERSATIONS))
            if bad:
                offenders[path.relative_to(SRC).as_posix()] = bad
    assert offenders == {}


def test_conversations_imports_no_engine_or_composition() -> None:
    paths = sorted((SRC / CONVERSATION_PACKAGE).rglob("*.py"))
    assert paths, CONVERSATION_PACKAGE
    offenders = {
        path.relative_to(SRC).as_posix(): sorted(
            module for module in _imports(path) if module.startswith(CONVERSATIONS_FORBIDDEN)
        )
        for path in paths
    }
    assert {name: bad for name, bad in offenders.items() if bad} == {}
