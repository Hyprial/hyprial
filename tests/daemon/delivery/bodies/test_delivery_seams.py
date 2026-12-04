"""Seams of the delivery authority: no OrgFS, cells, conversations or threads.

The delivery package is the authority over the inbox engine (plan Q11), and
the boundary rule says delivery never reaches orgfs, cells or conversations.
The package is stricter than that: every module imports only the standard
library, ``mobe.kernel`` and itself.  The inbox engine imports delivery
leaf modules, so an inbox import from inside delivery would also be a cycle.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DELIVERY = ROOT / "src/mobe/core/domain/messaging/delivery"
FORBIDDEN = (
    "mobe.core.edge.adapters.storage.replicated_spaces",
    "mobe.core.domain.cells",
    "mobe.core.domain.messaging.conversations",
    "mobe.core.app.threads",
    "mobe.core.app.composition",
)
RUNTIME_FORBIDDEN = (*FORBIDDEN, "mobe.core.domain.messaging.inbox")
ALLOWED_MOBE = ("mobe.kernel", "mobe.core.domain.messaging.delivery")


def _imports(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def _violations(source: str) -> set[str]:
    stdlib = set(sys.stdlib_module_names)
    bad: set[str] = set()
    for module in _imports(source):
        root = module.split(".")[0]
        if module.startswith(FORBIDDEN):
            bad.add(module)
        elif root == "mobe" and not module.startswith(ALLOWED_MOBE):
            bad.add(module)
        elif root not in stdlib and root not in {"mobe", "__future__"}:
            bad.add(module)
    return bad


def _modules() -> list[Path]:
    paths = sorted(DELIVERY.rglob("*.py"))
    assert paths, DELIVERY
    return paths


def test_the_package_exists_with_its_public_faces() -> None:
    names = {path.relative_to(DELIVERY).as_posix() for path in _modules()}
    assert {"__init__.py", "ports.py"} <= names


def test_every_delivery_module_imports_only_stdlib_kernel_and_itself() -> None:
    offenders = {
        str(path.relative_to(DELIVERY)): sorted(_violations(path.read_text("utf-8")))
        for path in _modules()
    }
    assert {name: bad for name, bad in offenders.items() if bad} == {}


def test_the_seam_scan_rejects_each_forbidden_import() -> None:
    for module in (*FORBIDDEN, "mobe.core.domain.messaging.inbox.envelope"):
        assert _violations(f"from {module} import x\n") == {module}
        assert _violations(f"import {module}.y\n") == {f"{module}.y"}
    assert _violations("import json\nfrom mobe.kernel import MessageClass\n") == set()


def test_importing_delivery_loads_no_orgfs_cells_conversations_or_inbox() -> None:
    probe = (
        "import sys\n"
        "import mobe.core.domain.messaging.delivery\n"
        "import mobe.core.domain.messaging.delivery.ports\n"
        f"bad = [m for m in sys.modules if m.startswith({RUNTIME_FORBIDDEN!r})]\n"
        "print(','.join(sorted(bad)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True, text=True, timeout=120, check=True, cwd=ROOT,
    )
    assert result.stdout.strip() == ""
