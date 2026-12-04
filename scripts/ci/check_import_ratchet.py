#!/usr/bin/env python3
"""Exact CLI→backend import ratchet for the A migration window.

The CLI may consume reviewed protocol vocabulary and other individually
reviewed exceptions from backend public faces, but it must not keep adding
business-helper imports.  This gate records one exact
entry per ``(CLI file, imported module, imported symbol)`` triple with an
occurrence count.  Entries may only leave or shrink; a new triple, a higher
count, a lower count not reflected in the ledger, or a backend→CLI reverse
import fails the run.

Coverage includes absolute/relative imports, aliases, function-local imports
and literal ``importlib.import_module`` / ``__import__`` calls.  Dynamic names
that cannot be resolved statically are not silently allowed by this script;
they remain review leads for the module-boundary gate.

Decision (2026-12-03, product rename, t1rd for the owner):
the gate crossed a rename and carries a one-time path for it.

- Every edge of the ledger names the package, so the rename rewrote all 226
  ledger entries and both reviewed manifests.  Against a base branch cut
  before the rename, the renamed tree looked like it had added 226 edges.
- The base ledger is mapped through the rename's own rules before it is
  parsed: ``scripts/rename/impl/rules.py::apply_rules`` is the single
  source of the mapping and this gate holds no table of its own.  The rules
  module is standard library only and is loaded by path, so the gate stays
  runnable without the locked environment.
- The mapping runs only when the base ledger blob has the sha256 of the
  last pre-rename ledger, ``PRE_RENAME_BASE_LEDGER_SHA256``.  A base cut
  after the rename has a different blob and is read as it is, so this path
  retires itself when the renamed dev is the base.
- This path exists only to cross the rename.  It is to be deleted once every
  branch cut before the rename has merged (``#112`` was the only one); the
  infrastructure-migration line owns that deletion.
- ``REVIEWED_EXCEPTION_DIGEST`` was recomputed once without review while
  making the rename pass.  It is now a pair: the pre-rename anchor is kept
  beside the renamed one, and the tests require that the old manifest
  through the rules equals the new one byte for byte.

Decision (2026-12-04, #163 core layout): the CLI root moved to ``mobe.cli``.
The last ledger under the old CLI root is pinned by SHA-256. Replay changes
only its consumer paths according to the reviewed ``core_layout.json`` move.
The reverse check follows backend code into core, and the re-export check
follows moved shell helpers, including those now under core and GUI.

Decision (2026-12-04, t1rd, #142 M1): Kernel is a CLI dependency. The
module-boundary gate still enforces its public face. Preserve the reviewed
legacy ledger and exception bytes, but exclude Kernel from their active
budgets. Direct Core debt uses exact import identities from the existing
module-boundary ledger. Exact base comparisons read committed records. For
an anchored pre-layout ledger, the first published boundary ledger is the
projected ceiling for the relocated imports.

The #163 kernel face and five core faces each perform one lazy lookup from
an audited literal export table. Their exact paths join the reviewed public
faces. The native editable bootstrap runs a literal Python sibling after
its imports, so that expression resolves to a module like a literal import.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
CLI_ROOT = "src/mobe/cli"
PRE_LAYOUT_CLI_ROOT = "src/mobe/shell/impl/cli"
REEXPORT_ROOTS = (CLI_ROOT, "src/mobe/core", "src/mobe/gui", "src/mobe/shell")
BACKEND_ROOTS = (
    "src/mobe/kernel",
    "src/mobe/identity",
    "src/mobe/daemon",
    "src/mobe/biz",
    "src/mobe/core",
)
BACKEND_DOMAINS = frozenset({"identity", "daemon", "biz"})
BOUNDARY_LEDGER_PATH = "scripts/ci/module-boundary-baseline.json"
FIRST_BOUNDARY_LEDGER = "9d3436687d27670227bfcff105cb29363f86b6b9"
BASELINE_RELATIVE_PATH = "scripts/ci/import-ratchet-baseline.json"
BASELINE_VERSION = 1
EXCEPTIONS_RELATIVE_PATH = "scripts/ci/import-ratchet-exceptions.json"
EXCEPTIONS_VERSION = 1
PRE_RENAME_EXCEPTION_DIGEST = "ab5af63c88a8b6f2040ff7881a0de3e880ee19d1a75f6f613da6f77dd0a7a010"
# Reviewed digest of the exact bootstrap/offline/protocol/CLI input-output exception manifest.
# Updating the manifest without updating this anchor fails closed.
REVIEWED_EXCEPTION_DIGEST = "366a54dcc60e473d178369e5ff09e451e613d7dd8aeeead873824330e3e1d7e9"
PRE_LAYOUT_BASE_LEDGER_SHA256 = "cdea74c4c5cf78d1ba659c8219bdc61a175ec3f6c2b68305ba649e51a62cd1d2"
PRE_RENAME_BASE_LEDGER_SHA256 = "50c231f6b572b4142298f54b36591dc6a321f8eb71135c58794a5295ab42d982"
RENAME_RULES_RELATIVE_PATH = "scripts/rename/impl/rules.py"
EXCEPTION_CATEGORIES = frozenset({"bootstrap", "offline-maintenance", "protocol", "cli-input-output"})
EXCEPTION_FIELDS = frozenset({"path", "module", "symbol", "count", "category", "condition"})
ENTRY_FIELDS = frozenset({"path", "module", "symbol", "count"})

REVIEWED_DYNAMIC_IMPORT_PATHS = frozenset(
    {
        "src/mobe/biz/interface.py",
        "src/mobe/core/app/__init__.py",
        "src/mobe/core/domain/cells/kinds/agent/__init__.py",
        "src/mobe/core/domain/cells/kinds/org/network/__init__.py",
        "src/mobe/core/engine/__init__.py",
        "src/mobe/core/runtime/harness/__init__.py",
        "src/mobe/daemon/interface.py",
        "src/mobe/identity/interface.py",
        "src/mobe/kernel/interface.py",
    }
)


@dataclass(frozen=True, order=True)
class Edge:
    path: str
    module: str
    symbol: str | None

    def key(self) -> dict[str, Any]:
        return {"path": self.path, "module": self.module, "symbol": self.symbol}


def _package(relative: str) -> str:
    parts = relative.removeprefix("src/").removesuffix(".py").split("/")
    return ".".join(parts[:-1])


def _resolve(relative: str, module: str | None, level: int) -> str | None:
    if not level:
        return module
    try:
        return importlib.util.resolve_name("." * level + (module or ""), _package(relative))
    except (ImportError, ValueError):
        return None


def _backend_target(module: str | None, symbol: str | None) -> tuple[str, str | None] | None:
    if not module:
        return None
    if module == "mobe" and symbol in BACKEND_DOMAINS:
        return f"mobe.{symbol}", None
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == "mobe" and parts[1] in BACKEND_DOMAINS:
        # Internal ``*.impl`` penetration is a backend dependency even when the
        # module-boundary gate already rejects the direct import.
        return module, symbol
    return None


def _literal_sibling_run_path(relative: str, tree: ast.Module, call: ast.Call) -> str | None:
    """Resolve the editable bootstrap's literal sibling in its import prelude."""

    match call.args[0]:
        case ast.Call(
            func=ast.Name(id="str"),
            args=[ast.Call(
                func=ast.Attribute(
                    value=ast.Call(func=ast.Name(id="Path"), args=[ast.Name(id="__file__")], keywords=[]),
                    attr="with_name",
                ),
                args=[ast.Constant(value=str() as filename)],
                keywords=[],
            )],
            keywords=[],
        ) if filename.endswith(".py") and filename[:-3].isidentifier():
            stem = filename[:-3]
        case _:
            return None

    has_path = False
    for statement in tree.body:
        match statement:
            case ast.Assign(value=value) | ast.Expr(value=value) if value is call:
                if has_path:
                    package = _package(relative)
                    return package if stem == "__init__" else f"{package}.{stem}"
                break
            case ast.ImportFrom(module="pathlib", level=0, names=[ast.alias(name="Path", asname=None)]):
                has_path = True
            case ast.Import(names=aliases) | ast.ImportFrom(names=aliases):
                if any((alias.asname or alias.name.split(".")[0]) in {"Path", "str", "__file__", "*"}
                       for alias in aliases):
                    break
            case ast.Expr(value=ast.Constant(value=str())):
                continue
            case _:
                break
    return None


def _dynamic_targets(relative: str, tree: ast.Module) -> tuple[list[str], list[str]]:
    names: dict[str, str] = {"__import__": "__import__"}
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in {"importlib", "builtins", "runpy"}:
                    modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in {"importlib", "builtins", "runpy"}:
            for alias in node.names:
                if alias.name in {"import_module", "__import__", "run_module", "run_path"}:
                    names[alias.asname or alias.name] = alias.name
    targets: list[str] = []
    unresolved: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callable_name = names.get(node.func.id) if isinstance(node.func, ast.Name) else None
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            owner = modules.get(node.func.value.id)
            if (owner == "importlib" and node.func.attr == "import_module") or (
                owner == "builtins" and node.func.attr == "__import__"
            ) or (owner == "runpy" and node.func.attr in {"run_module", "run_path"}):
                callable_name = node.func.attr
        if callable_name is None or not node.args:
            continue
        first = node.args[0]
        if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
            sibling = _literal_sibling_run_path(relative, tree, node) if callable_name == "run_path" else None
            if sibling is None:
                unresolved.append("<non-literal>")
            else:
                targets.append(sibling)
            continue
        value = first.value
        package = next(
            (
                keyword.value.value
                for keyword in node.keywords
                if keyword.arg == "package"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            ),
            None,
        )
        if value.startswith("."):
            if package is None:
                unresolved.append(repr(value))
                continue
            try:
                value = importlib.util.resolve_name(value, package)
            except (ImportError, ValueError):
                unresolved.append(repr(value))
                continue
        targets.append(value)
    return targets, unresolved


def _scan_imports(
    relative: str, tree: ast.Module
) -> tuple[list[tuple[str, str | None, str]], list[str]]:
    found: list[tuple[str, str | None, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = _resolve(relative, node.module, node.level)
            for alias in node.names:
                found.append((module or "", alias.name, "from"))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, None, "import"))
    targets, unresolved = _dynamic_targets(relative, tree)
    for target in targets:
        found.append((target, None, "dynamic"))
    return found, unresolved


def _is_type_checking(test: ast.AST) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _build_reexports(root: Path) -> dict[str, dict[str, tuple[str, str | None]]]:
    """Resolve module-level re-exports through CLI and former shell modules.

    Pass one records the aliases. Pass two resolves chains to the backend
    domain symbols they expose, with cycle detection.
    """

    raw: dict[str, dict[str, tuple[str, str | None]]] = {}
    for path in sorted(path for base in REEXPORT_ROOTS for path in (root / base).rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        package = _package(relative)
        module_name = package if path.name == "__init__.py" else f"{package}.{path.stem}"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, SyntaxError):
            continue
        entries = list(tree.body)
        for node in tree.body:
            if isinstance(node, ast.If) and _is_type_checking(node.test):
                entries.extend(node.body)
        names: dict[str, tuple[str, str | None]] = {}
        for node in entries:
            if isinstance(node, ast.ImportFrom):
                target_module = _resolve(relative, node.module, node.level)
                if not target_module:
                    continue
                for alias in node.names:
                    names[alias.asname or alias.name] = (target_module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        names[alias.asname] = (alias.name, None)
        if names:
            raw[module_name] = names

    def resolve(
        module: str,
        symbol: str | None,
        seen: frozenset[tuple[str, str | None]],
    ) -> tuple[str, str | None] | None:
        key = (module, symbol)
        if key in seen:
            return None
        direct = _backend_target(module, symbol)
        if direct is not None:
            return direct
        target = raw.get(module, {}).get(symbol or "")
        if target is None:
            return None
        return resolve(target[0], target[1], seen | {key})

    reexports: dict[str, dict[str, tuple[str, str | None]]] = {}
    for module_name, names in raw.items():
        resolved: dict[str, tuple[str, str | None]] = {}
        for local, (target_module, target_symbol) in names.items():
            backend = resolve(target_module, target_symbol, frozenset({(module_name, local)}))
            if backend is not None:
                resolved[local] = backend
        if resolved:
            reexports[module_name] = resolved
    return reexports


def _in_domain(module: str, domain: str) -> bool:
    return module == f"mobe.{domain}" or module.startswith(f"mobe.{domain}.")


def _core_edge(root: Path, path: str, module: str, symbol: str | None) -> Edge | None:
    if module == "mobe" and symbol == "core":
        return Edge(path, "mobe.core", None)
    if not _in_domain(module, "core"):
        return None
    if symbol and symbol != "*":
        child = f"{module}.{symbol}"
        source = root / "src" / child.replace(".", "/")
        if source.is_dir() or source.with_suffix(".py").is_file() or source.with_suffix(".pyi").is_file():
            return Edge(path, child, None)
    return Edge(path, module, symbol)


def scan(
    root: Path,
) -> tuple[Counter[Edge], list[dict[str, Any]], set[Edge], list[dict[str, Any]], Counter[tuple[Edge, str]]]:
    """Count exact CLI→backend edges and collect reverse/dynamic failures."""

    counts: Counter[Edge] = Counter()
    direct: Counter[tuple[Edge, str]] = Counter()
    reexported: set[Edge] = set()
    reexports = _build_reexports(root)
    reverse: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    cli_root = root / CLI_ROOT
    for path in sorted(cli_root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, SyntaxError) as error:
            reverse.append({"kind": "unreadable-cli-source", "path": relative, "detail": str(error)})
            continue
        imports, dynamic_unresolved = _scan_imports(relative, tree)
        if relative not in REVIEWED_DYNAMIC_IMPORT_PATHS:
            for value in dynamic_unresolved:
                unresolved.append(
                    {"kind": "unresolved-dynamic-import", "path": relative, "target": value}
                )
        for module, symbol, kind in imports:
            core = _core_edge(root, relative, module, symbol)
            if core is not None:
                direct[core, kind] += 1
            target = _backend_target(module, symbol)
            if target is not None:
                counts[Edge(relative, target[0], target[1])] += 1
                continue
            exported = reexports.get(module, {}).get(symbol or "")
            if exported is not None:
                edge = Edge(relative, exported[0], exported[1])
                counts[edge] += 1
                reexported.add(edge)
    for base in BACKEND_ROOTS:
        for path in sorted((root / base).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
            except (OSError, SyntaxError) as error:
                reverse.append({"kind": "unreadable-backend-source", "path": relative, "detail": str(error)})
                continue
            imports, dynamic_unresolved = _scan_imports(relative, tree)
            if relative not in REVIEWED_DYNAMIC_IMPORT_PATHS:
                for value in dynamic_unresolved:
                    unresolved.append(
                        {"kind": "unresolved-dynamic-import", "path": relative, "target": value}
                    )
            for module, symbol, _kind in imports:
                target = _resolve(relative, module, 0) if module else None
                if target == "mobe" and symbol in {"shell", "cli"}:
                    reverse.append(
                        {
                            "kind": "reverse-backend-import",
                            "path": relative,
                            "module": f"mobe.{symbol}",
                            "symbol": None,
                        }
                    )
                    continue
                if target and (
                    target in {"mobe.shell", "mobe.cli"}
                    or target.startswith(("mobe.shell.", "mobe.cli."))
                ):
                    reverse.append(
                        {
                            "kind": "reverse-backend-import",
                            "path": relative,
                            "module": target,
                            "symbol": symbol,
                        }
                    )
    return counts, reverse, reexported, unresolved, direct


def _direct_limits(raw: bytes) -> Counter[tuple[str, str, str]]:
    """Project exact CLI→Core selectors from the module-boundary ledger."""
    limits: Counter[tuple[str, str, str]] = Counter()
    for row in json.loads(raw)["entries"]:
        source = row["source"]
        if row["rule"] != "public-face-bypass" or not _in_domain(source, "cli"):
            continue
        target, kind = row["forbidden"].removesuffix("]").rsplit(" [", 1)
        if _in_domain(target.partition(":")[0], "core"):
            limits[source, target, kind] += row["count"]
    return limits


def _direct_growth(
    direct: Counter[tuple[Edge, str]], limits: Counter[tuple[str, str, str]], *, base: bool = False
) -> list[dict[str, Any]]:
    violations = []
    seen: Counter[tuple[str, str, str]] = Counter()
    for (edge, kind), count in direct.items():
        source = edge.path.removeprefix("src/").removesuffix(".py").replace("/", ".")
        target = f"{edge.module}:{edge.symbol}" if edge.symbol else edge.module
        key = source.removesuffix(".__init__"), target, kind
        limit = limits[key]
        seen[key] += count
        if seen[key] > limit:
            violation = "base-import-edge-growth" if base else (
                "cli-backend-import-grew" if limit else "new-cli-backend-import"
            )
            violations.append({"kind": violation, **_entry(edge, seen[key])})
    return violations


def _active_budget(edges: dict[Edge, int]) -> dict[Edge, int]:
    return {edge: count for edge, count in edges.items() if not _in_domain(edge.module, "kernel")}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_exceptions(path: Path) -> dict[Edge, int]:
    """Read the exact, reviewed exception manifest (empty when absent)."""

    if not path.exists():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{path}: cannot read exception manifest: {error}") from error
    if not isinstance(document, dict) or document.get("version") != EXCEPTIONS_VERSION:
        raise ValueError(f"{path}: exception manifest version must be {EXCEPTIONS_VERSION}")
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError(f"{path}: entries must be a JSON array")
    exceptions: dict[Edge, int] = {}
    for index, raw in enumerate(raw_entries):
        where = f"{path}: exception #{index}"
        if not isinstance(raw, dict) or set(raw) != EXCEPTION_FIELDS:
            raise ValueError(f"{where}: fields must be exactly {sorted(EXCEPTION_FIELDS)}")
        if raw["category"] not in EXCEPTION_CATEGORIES:
            raise ValueError(f"{where}: category must be one of {sorted(EXCEPTION_CATEGORIES)}")
        if not all(isinstance(raw[name], str) and raw[name] for name in ("path", "module", "condition")):
            raise ValueError(f"{where}: path/module/condition must be non-empty strings")
        symbol = raw["symbol"]
        if symbol is not None and (not isinstance(symbol, str) or not symbol):
            raise ValueError(f"{where}: symbol must be null or a non-empty string")
        count = raw["count"]
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError(f"{where}: count must be a positive integer")
        edge = Edge(raw["path"], raw["module"], symbol)
        if edge in exceptions:
            raise ValueError(f"{where}: duplicate exception edge {edge}")
        exceptions[edge] = count
    return exceptions


def _exception_problems(
    current: dict[Edge, int], exceptions: dict[Edge, int], baseline: dict[Edge, int]
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    for edge, count in sorted(exceptions.items()):
        if edge in baseline:
            problems.append(
                {"kind": "exception-overlaps-baseline", **_entry(edge, count), "baseline": baseline[edge]}
            )
        observed = current.get(edge, 0)
        if observed == 0:
            problems.append({"kind": "exception-unused", **_entry(edge, count)})
        elif observed != count:
            problems.append(
                {"kind": "exception-count-mismatch", **_entry(edge, observed), "exception": count}
            )
    return problems


def _without_exceptions(
    current: dict[Edge, int], exceptions: dict[Edge, int], baseline: dict[Edge, int]
) -> dict[Edge, int]:
    return {
        edge: count
        for edge, count in current.items()
        if exceptions.get(edge) != count or edge in baseline
    }


def _entry(edge: Edge, count: int) -> dict[str, Any]:
    return {"path": edge.path, "module": edge.module, "symbol": edge.symbol, "count": count}


def _baseline_edges(document: Any) -> dict[Edge, int]:
    if not isinstance(document, dict) or document.get("version") != BASELINE_VERSION:
        raise ValueError("baseline version must be 1")
    raw = document.get("edges")
    if not isinstance(raw, list):
        raise ValueError("baseline edges must be a list")
    edges: dict[Edge, int] = {}
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict) or set(entry) != ENTRY_FIELDS:
            raise ValueError(f"baseline entry #{index} has unexpected fields")
        path, module, symbol, count = (
            entry["path"],
            entry["module"],
            entry["symbol"],
            entry["count"],
        )
        if not isinstance(path, str) or not path or not isinstance(module, str) or not module:
            raise ValueError(f"baseline entry #{index} needs path and module strings")
        if symbol is not None and not isinstance(symbol, str):
            raise ValueError(f"baseline entry #{index}: symbol must be a string or null")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"baseline entry #{index}: count must be a positive integer")
        edge = Edge(path, module, symbol)
        if edge in edges:
            raise ValueError(f"baseline entry #{index}: duplicate edge {edge}")
        edges[edge] = count
    return edges


def load_baseline(path: Path) -> dict[Edge, int]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ValueError(f"missing baseline {path}") from error
    return _baseline_edges(document)


def _rename_rules(root: Path) -> Any:
    """The rename's rule table, loaded by path; nothing else maps the base ledger."""

    path = root / RENAME_RULES_RELATIVE_PATH
    if not path.is_file():
        raise ValueError(f"missing rename rules {path}")
    spec = importlib.util.spec_from_file_location("import_ratchet_rename_rules", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load rename rules {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        raise ValueError(f"rename rules {path} do not load: {error}") from error
    if not callable(getattr(module, "apply_rules", None)):
        raise ValueError(f"rename rules {path} have no apply_rules")
    return module


def _base_ledger_text(raw: bytes, root: Path) -> tuple[str, bool]:
    """``raw`` mapped through the rename only when it is the last pre-rename ledger."""

    if hashlib.sha256(raw).hexdigest() != PRE_RENAME_BASE_LEDGER_SHA256:
        return raw.decode("utf-8"), False
    mapped, _replaced = _rename_rules(root).apply_rules(
        raw.decode("utf-8"), relative=BASELINE_RELATIVE_PATH
    )
    return mapped, True


def _git_blob(root: Path, ref: str, path: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), "show", f"{ref}:{path}"],
        capture_output=True,
        check=False,
    )


def _base_direct_limits(root: Path, ref: str, *, projected: bool) -> Counter[tuple[str, str, str]]:
    result = _git_blob(root, ref, BOUNDARY_LEDGER_PATH)
    if result.returncode and projected:
        result = _git_blob(root, FIRST_BOUNDARY_LEDGER, BOUNDARY_LEDGER_PATH)
    return Counter() if result.returncode else _direct_limits(result.stdout)


def _current_direct_limits(root: Path) -> Counter[tuple[str, str, str]]:
    path = root / BOUNDARY_LEDGER_PATH
    return _direct_limits(path.read_bytes()) if path.exists() else Counter()


def load_git_baseline(root: Path, ref: str) -> tuple[dict[Edge, int], bool]:
    """Read the committed ledger and report whether its CLI paths were projected."""

    result = _git_blob(root, ref, BASELINE_RELATIVE_PATH)
    if result.returncode != 0:
        raise ValueError(
            f"cannot read {BASELINE_RELATIVE_PATH} from {ref!r}: "
            f"{result.stderr.decode('utf-8', 'replace').strip()}"
        )
    try:
        text, _mapped = _base_ledger_text(result.stdout, root)
        projected = hashlib.sha256(text.encode("utf-8")).hexdigest() == PRE_LAYOUT_BASE_LEDGER_SHA256
        if projected:
            text = text.replace(f'"path":"{PRE_LAYOUT_CLI_ROOT}/', f'"path":"{CLI_ROOT}/')
        return _baseline_edges(json.loads(text)), projected
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"base ledger from {ref!r} is not JSON: {error}") from error


def _base_growth(
    current: dict[Edge, int],
    baseline: dict[Edge, int],
    base: dict[Edge, int],
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for edge, count in sorted(current.items()):
        limit = base.get(edge)
        if limit is None:
            violations.append({"kind": "base-import-edge-growth", **_entry(edge, count)})
        elif count > limit:
            violations.append(
                {"kind": "base-import-edge-growth", **_entry(edge, count), "base": limit}
            )
    for edge, count in sorted(baseline.items()):
        limit = base.get(edge)
        if limit is None:
            violations.append({"kind": "ledger-growth", **_entry(edge, count)})
        elif count > limit:
            violations.append(
                {"kind": "ledger-growth", **_entry(edge, count), "base": limit}
            )
    return violations


def check(root: Path, baseline_path: Path, *, base_ref: str | None = None) -> dict[str, Any]:
    current, reverse, reexported, unresolved, direct = scan(root)
    try:
        baseline = load_baseline(baseline_path)
    except ValueError as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-baseline", "detail": str(error)}]}
    exceptions_path = root / EXCEPTIONS_RELATIVE_PATH
    try:
        exceptions = load_exceptions(exceptions_path)
    except ValueError as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-exceptions", "detail": str(error)}]}
    if exceptions_path.exists() and REVIEWED_EXCEPTION_DIGEST:
        digest = _digest(exceptions_path)
        if digest != REVIEWED_EXCEPTION_DIGEST:
            return {
                "status": "FAIL",
                "violations": [
                    {
                        "kind": "exception-digest-mismatch",
                        "expected": REVIEWED_EXCEPTION_DIGEST,
                        "actual": digest,
                    }
                ],
            }
    try:
        direct_limits = _current_direct_limits(root) if direct else Counter()
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-boundary-ledger", "detail": str(error)}]}
    active_baseline = _active_budget(baseline)
    active_exceptions = _active_budget(exceptions)
    violations = _exception_problems(current, active_exceptions, active_baseline)
    effective = _without_exceptions(current, active_exceptions, active_baseline)
    if base_ref is not None:
        try:
            base, projected = load_git_baseline(root, base_ref)
            base_limits = _base_direct_limits(root, base_ref, projected=projected) if direct else Counter()
        except (OSError, ValueError, KeyError, TypeError) as error:
            return {"status": "FAIL", "violations": [{"kind": "missing-base-ledger", "detail": str(error)}]}
        violations.extend(_base_growth(effective, baseline, base))
        violations.extend(_direct_growth(direct, base_limits, base=True))
    violations.extend(_direct_growth(direct, direct_limits))
    for edge, count in sorted(effective.items()):
        previous = active_baseline.get(edge)
        if previous is None:
            kind = "cli-reexport-bypass" if edge in reexported else "new-cli-backend-import"
            violations.append({"kind": kind, **_entry(edge, count)})
        elif count > previous:
            violations.append(
                {
                    "kind": "cli-backend-import-grew",
                    **_entry(edge, count),
                    "baseline": previous,
                }
            )
        elif count < previous:
            violations.append(
                {
                    "kind": "stale-baseline-entry",
                    **_entry(edge, count),
                    "baseline": previous,
                }
            )
    for edge, previous in sorted(active_baseline.items()):
        if edge not in current:
            violations.append(
                {
                    "kind": "stale-baseline-entry",
                    **_entry(edge, 0),
                    "baseline": previous,
                }
            )
    violations.extend(reverse)
    violations.extend(unresolved)
    return {
        "status": "FAIL" if violations else "PASS",
        "cliEdges": sum(current.values()),
        "exceptionEdges": sum(exceptions.values()),
        "baselineEdges": sum(baseline.values()),
        "violations": violations,
    }


def write_baseline(root: Path, baseline_path: Path) -> dict[str, Any]:
    current, reverse, reexported, unresolved, direct = scan(root)
    try:
        exceptions = _active_budget(load_exceptions(root / EXCEPTIONS_RELATIVE_PATH))
    except ValueError as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-exceptions", "detail": str(error)}]}
    try:
        direct_limits = _current_direct_limits(root) if direct else Counter()
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-boundary-ledger", "detail": str(error)}]}
    violations = _direct_growth(direct, direct_limits)
    if violations:
        return {"status": "FAIL", "violations": violations}
    try:
        previous = load_baseline(baseline_path) if baseline_path.exists() else {}
    except ValueError as error:
        return {"status": "FAIL", "violations": [{"kind": "invalid-baseline", "detail": str(error)}]}
    current = _without_exceptions(current, exceptions, previous)
    if unresolved:
        return {
            "status": "FAIL",
            "violations": [{"kind": "unresolved-dynamic-import-blocked", **row} for row in unresolved],
        }
    if reverse:
        return {
            "status": "FAIL",
            "violations": [{"kind": "reverse-backend-import-blocked", **row} for row in reverse],
        }
    if baseline_path.exists():
        try:
            previous = load_baseline(baseline_path)
        except ValueError as error:
            return {"status": "FAIL", "violations": [{"kind": "invalid-baseline", "detail": str(error)}]}
        violations = []
        for edge, count in sorted(current.items()):
            old = previous.get(edge)
            if old is None:
                kind = "cli-reexport-bypass" if edge in reexported else "new-cli-backend-import"
                violations.append({"kind": kind, **_entry(edge, count)})
            elif count > old:
                violations.append(
                    {"kind": "cli-backend-import-grew", **_entry(edge, count), "baseline": old}
                )
        if violations:
            return {"status": "FAIL", "violations": violations}
    document = {
        "version": BASELINE_VERSION,
        "policy": (
            "Exact CLI -> daemon/biz/identity import triples with occurrence "
            "counts. Entries may only leave or shrink; updating this file is a "
            "reviewed decrease, never a new permit."
        ),
        "edges": [
            _entry(edge, count)
            for edge, count in sorted({
                **{edge: count for edge, count in previous.items() if _in_domain(edge.module, "kernel")},
                **current,
            }.items())
        ],
    }
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "{",
        f'  "version": {document["version"]},',
        f'  "policy": {json.dumps(document["policy"])},',
        '  "edges": [',
    ]
    for index, entry in enumerate(document["edges"]):
        comma = "," if index + 1 < len(document["edges"]) else ""
        lines.append("    " + json.dumps(entry, separators=(",", ":")) + comma)
    lines.extend(["  ]", "}"])
    baseline_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "status": "PASS",
        "wrote": str(baseline_path),
        "edges": len(document["edges"]),
        "occurrences": sum(entry["count"] for entry in document["edges"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help=f"baseline path (default: {BASELINE_RELATIVE_PATH})",
    )
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="rewrite only after a verified shrink; new/grown edges are refused",
    )
    parser.add_argument(
        "--base-ref",
        default=None,
        help="independent git ref whose ledger is the growth ceiling; missing means FAIL",
    )
    parser.add_argument("--json", action="store_true", help="emit the full report")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    baseline = args.baseline or root / BASELINE_RELATIVE_PATH
    if args.write_baseline:
        report = write_baseline(root, baseline)
    else:
        report = check(root, baseline, base_ref=args.base_ref)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{report['status']} import ratchet")
        for violation in report.get("violations", []):
            print(json.dumps(violation, sort_keys=True))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
