"""CLI and GUI code only wrap the ``teleport.run`` daemon request.

Handoff §3 fences the daemon's private teleport implementation. The CLI,
Python GUI host, and remaining shell sources are checked by AST and literal
strings. The root ``gui/`` tree is checked by text.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MOBE = ROOT / "src" / "mobe"
CLI = MOBE / "cli"
PYTHON_ROOTS = (CLI, MOBE / "gui", MOBE / "shell")
GUI = ROOT / "gui"
CLI_COMMAND = CLI / "commands" / "agent" / "teleport" / "__init__.py"
PRIVATE = "mobe.core.engine.teleport"
PRIVATE_NAMES = (PRIVATE, "core/engine/teleport", "daemon/impl/teleport")
GUI_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".vue"}
GUI_SKIP = {"node_modules", "dist", ".vite", "coverage"}


def _private(module: str) -> bool:
    return module == PRIVATE or module.startswith(PRIVATE + ".")


def python_offences(source: str) -> list[str]:
    """Find absolute imports and literal references to the private teleport package."""

    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names if _private(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if _private(node.module):
                found.append(node.module)
            else:
                targets = (f"{node.module}.{alias.name}" for alias in node.names)
                found.extend(target for target in targets if _private(target))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(name in node.value for name in PRIVATE_NAMES):
                found.append(node.value)
    return found


def test_checker_catches_every_import_form() -> None:
    for sample in (
        "import mobe.core.engine.teleport\n",
        "import mobe.core.engine.teleport.source as s\n",
        "from mobe.core.engine.teleport.source import AgentTeleportService\n",
        "from mobe.core.engine import teleport as private_teleport\n",
        "import importlib\nimportlib.import_module('mobe.core.engine.teleport')\n",
        "x = 'src/mobe/core/engine/teleport/source'\n",
        "x = 'src/mobe/daemon/impl/teleport/source'\n",
    ):
        assert python_offences(sample), sample
    assert python_offences("from mobe.daemon import daemon_catalog\n") == []
    assert python_offences("x = 'teleport.run'\n") == []


def test_the_cli_command_is_inside_the_fenced_tree() -> None:
    assert CLI_COMMAND.is_file()
    assert CLI in CLI_COMMAND.parents
    assert CLI in PYTHON_ROOTS


def test_shell_never_imports_daemon_teleport() -> None:
    offenders = {}
    for root in PYTHON_ROOTS:
        paths = sorted(root.rglob("*.py"))
        assert paths, f"no Python sources under {root.relative_to(ROOT)}"
        for path in paths:
            if hits := python_offences(path.read_text(encoding="utf-8")):
                offenders[str(path.relative_to(ROOT))] = hits
    assert offenders == {}


def test_gui_never_names_daemon_teleport() -> None:
    offenders = []
    scanned = 0
    for directory, subdirs, files in os.walk(GUI):
        subdirs[:] = sorted(name for name in subdirs if name not in GUI_SKIP)
        for name in sorted(files):
            path = Path(directory) / name
            if path.suffix not in GUI_SUFFIXES:
                continue
            scanned += 1
            text = path.read_text(encoding="utf-8", errors="replace")
            if any(name in text for name in PRIVATE_NAMES):
                offenders.append(str(path.relative_to(ROOT)))
    assert scanned, f"no sources under {GUI.relative_to(ROOT)}"
    assert offenders == []
