"""G1-G3, G7: the carrier contract stays harness-neutral and layered.

G1 and G7 pin the import surface of the two new daemon modules.  G2 proves
the message authority never imports the carrier package.  G3 proves the only
places that build an ``intent="reply"`` inbox message are the two mechanism
answer functions (ruling 58/59); the ordinary model path never replies.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[4] / "src/mobe/core"
INBOX = Path("domain/messaging/inbox")
APPLICATION = Path("app/application")
RUNTIME = CORE / "app/runtime"
CARRIER = CORE / "runtime/harness/carrier"

CONTRACT = CARRIER / "contract.py"
SETTLEMENT = CORE / INBOX / "contracts/settlement.py"
TURNS = CORE / APPLICATION / "actors/sessions/turns.py"

_CONTRACT_ALLOWED = {
    "mobe.kernel",
    "mobe.core.domain.messaging.inbox.contracts.api",
    "mobe.core.domain.messaging.inbox.contracts.summary",
}
_SETTLEMENT_ALLOWED = {
    "mobe.kernel",
    "mobe.core.domain.messaging.inbox.contracts.api",
}

_MECHANISM_FUNCTIONS = {"_answer_hook_request", "_answer_mechanism_result"}
_FORBIDDEN_STRINGS = ("_reply_and_ack", "mobe-agent-sdk-reply", "message.reply")


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _stdlib(module: str) -> bool:
    return module.split(".", 1)[0] in sys.stdlib_module_names


def test_contract_and_settlement_import_only_allowed_modules() -> None:
    for path, allowed in ((CONTRACT, _CONTRACT_ALLOWED), (SETTLEMENT, _SETTLEMENT_ALLOWED)):
        for module in _imported_modules(path):
            if _stdlib(module):
                continue
            assert module in allowed, f"{path.name} imports {module}"


def _python_files(root: Path) -> list[Path]:
    files = sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)
    assert files, f"no Python files under {root}"
    return files


def _assert_no_carrier_imports(core: Path) -> None:
    forbidden = "mobe.core.runtime.harness.carrier"
    for directory in (INBOX, APPLICATION):
        for path in _python_files(core / directory):
            for module in _imported_modules(path):
                assert not module.startswith(forbidden), f"{path} imports {module}"


def test_inbox_application_never_import_carriers() -> None:
    _assert_no_carrier_imports(CORE)


@pytest.mark.parametrize("source", (SETTLEMENT, TURNS), ids=("inbox", "application"))
def test_inbox_application_guard_rejects_carrier_import(tmp_path: Path, source: Path) -> None:
    core = tmp_path / "src/mobe/core"
    for original in (SETTLEMENT, TURNS):
        path = core / original.relative_to(CORE)
        path.parent.mkdir(parents=True)
        path.write_text(original.read_text(encoding="utf-8"), encoding="utf-8")

    module = "mobe.core.runtime.harness.carrier.contract"
    with (core / source.relative_to(CORE)).open("a", encoding="utf-8") as fixture:
        fixture.write(f"\nimport {module}\n")

    with pytest.raises(AssertionError, match=re.escape(f"{source.name} imports {module}")):
        _assert_no_carrier_imports(core)


def _callee_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _iter_calls(func: ast.AST):
    stack = list(getattr(func, "body", ()))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


def _functions(path: Path) -> list[ast.AST]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def test_only_mechanism_functions_build_a_reply() -> None:
    reply_builders: list[str] = []
    answer_callers: list[str] = []
    settle_calls = 0
    for path in _python_files(RUNTIME) + _python_files(CARRIER):
        text = path.read_text(encoding="utf-8")
        for forbidden in _FORBIDDEN_STRINGS:
            assert forbidden not in text, f"{path} still contains {forbidden}"
        for func in _functions(path):
            if not hasattr(func, "name"):
                continue
            for call in _iter_calls(func):
                name = _callee_name(call)
                if name == "InboxMessage" and any(
                    keyword.arg == "intent"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value == "reply"
                    for keyword in call.keywords
                ):
                    reply_builders.append(func.name)
                if name in _MECHANISM_FUNCTIONS:
                    answer_callers.append(func.name)
                if name == "_settle_mechanism_answer" and path == RUNTIME / "results.py":
                    settle_calls += 1
    assert reply_builders, "no mechanism answer constructs a reply"
    assert set(reply_builders) <= _MECHANISM_FUNCTIONS, reply_builders
    assert set(answer_callers) <= {"_settle_mechanism_answer"}, answer_callers
    assert settle_calls == 2, settle_calls


def test_contract_names_no_harness() -> None:
    forbidden = (
        "pi_interactive",
        "codex_interactive",
        "claude_interactive",
        "claude-channel",
        "CARRIER_RUNTIMES",
    )
    for path in (CONTRACT, SETTLEMENT, TURNS):
        text = path.read_text(encoding="utf-8")
        for name in forbidden:
            assert name not in text, f"{path.name} contains {name}"
