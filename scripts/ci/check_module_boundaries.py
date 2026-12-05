# Decision record (file header; no inline comments by repository rule):
# - The compiled actor ABI is private to the engine. Exactly one backend
#   may import it; every other source hits `native-module-import`. The allowance is by
#   literal module name because the extension has no Python source file for the
#   normal internal-module resolution.
# - `intra/manysys-leaf` pins `mobe.kernel.impl.manysys` as a pure OS/stdlib
#   leaf package: `kernel_non_manysys(root)` merges the static sibling baseline
#   with dynamic discovery of every direct subpackage/module under
#   `src/mobe/kernel/impl` (excluding `manysys` and `__init__`) for each
#   scanned root. Skipping ancestor expansion of `"mobe.kernel"` when
#   `parent_only=True` in `Audit.intra_walk` is strictly scoped to
#   `rule.rule_id == "intra/manysys-leaf"` so all other intra-domain rules
#   retain identical facade-traversal behavior.
# - `src/mobe/skills/**` is DATA, not a sixth domain. It holds skill payloads
#   (SKILL.md plus, for some skills, linters and build tools) that ship inside
#   the wheel; `ste100/SKILL.md` documents its linter by a path RELATIVE to the
#   skill directory, so the payload has to stay in the package. The files are
#   still scanned: parsed, registered and checked like every other source for
#   parse errors, symlinks and duplicate modules; ONLY the domain judgement is
#   skipped, because pruning the subtree would force the imports onto a weaker
#   resolver and a relaxed path must not be a weaker path. The invariant holds
#   in BOTH directions: product code must not import it (`data-area-import`)
#   and it must not import product code (`data-area-imports-product-code`),
#   the package root included on purpose. `scripts/ci/check_structural_limits.py`
#   is deliberately NOT relaxed (pinned by
#   `test_structural_limits_still_governs_the_data_area`). DATA_AREA_MODULE_HEADS
#   is derived once through `module_name()` below its definition, so the
#   `src/` prefix and the `pkg/__init__` shape cannot drift apart.
# - THE ORDER OF THE BRANCHES IN `Audit.collect` AND `Audit.edge` IS A RULE, not
#   layout. In `collect`, a data-area file and a file of a shared package skip
#   the domain judgement FIRST; everything after that chain would otherwise
#   report them (`domain is None`). In `edge`, the two data-area branches and
#   the shared-package branches stay ABOVE the `source.domain is None` return,
#   which is silent: anything placed after it lets a data-area script import
#   product code with nothing reported, the hole those branches close.
# - Core restructure step 0 (2026-12-03): the gate also enforces the M1-M7 rows
#   of the target structure on the same import graph. The decision record of
#   that half (logical ownership, pending modules, the one-pass closure walk,
#   the ledger, what is out of scope, M8) is the file header of
#   module_boundaries_mrules.py; the rows and the ownership table are
#   module_boundaries_rules.py; the historical INTRA protection and its mapped
#   prefixes are in module_boundaries_legacy.py and re-exported here.
# - #163 uses several finite lazy forms. This gate resolves the exact kernel
#   table and checks the relocated compatibility tables without turning app or
#   the Cell kinds into public dependencies. Only the packaging hook's three
#   literal source-path loads can use the packaging implementation directly.
#   `dirty_for` and `intra_allowed` stay in this file: the tests patch
#   `DIRTY_DELIVERY` and `INTRA_DOMAIN_ALLOWANCES` on the gate module, and the
#   readers must look the tables up there.
# - LOADED TWO WAYS. CI runs this file as a script, so `sys.path[0]` is
#   `scripts/ci` and a plain `import module_boundaries_*` resolves. The tests
#   load the entry by path (`importlib.util.spec_from_file_location`), where
#   `sys.path[0]` is not that directory and `scripts/` is not a package, so
#   the import raises ModuleNotFoundError: the handler inserts the directory of
#   this file and imports again. No relative import on either road.
# - THE AST READERS LIVE IN module_boundaries_scan.py (imported as `astread`):
#   the lazy-facade shape, the reflective-call inventory, the literal path
#   resolver, the node-position readers, the shared node helpers and the module
#   name helpers (`under`, `ancestors`), moved out unchanged to keep this entry
#   file under its line budget. This file keeps the Audit, the five-domain
#   rule, the INTRA walk and the report. `judge`, the gate on a synthetic tree,
#   lives in module_boundaries_mrules.py and receives `scan` from here.
"""Read-only, standard-library architecture gate (Python 3.12+).

Five-domain rule, daemon INTRA rules and the M1-M7 rows of the target module
structure. No product imports. Resolve AST imports, explicit public providers
and narrowly audited lazy facades. Unknown reflective calls are review leads,
never a PASS.
"""
from __future__ import annotations

import argparse
import ast
from collections import deque
from dataclasses import dataclass
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tokenize

try:
    import module_boundaries_legacy as legacy
    import module_boundaries_mrules as mrules
    import module_boundaries_rules as rules
    import module_boundaries_scan as astread
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import module_boundaries_legacy as legacy
    import module_boundaries_mrules as mrules
    import module_boundaries_rules as rules
    import module_boundaries_scan as astread
under, ancestors, digest, internal, module_name, literal_strings, is_name, assigned_names = (
    astread.under, astread.ancestors, astread.digest, astread.internal, astread.module_name, astread.literal_strings, astread.is_name, astread.assigned_names)

DOMAINS = ("kernel", "identity", "daemon", "biz", "shell")
RANK = {name: index for index, name in enumerate(DOMAINS)}
OUTER_ENTRIES = {"gui_build_hook.py"}
SHARED_PACKAGES = ("mobe.error",)
PUBLIC_FACES = {f"mobe.{domain}{suffix}" for domain in DOMAINS for suffix in ("", ".interface")}
NESTED_LAZY_EXPORTS = frozenset({
    "mobe.core.app",
    "mobe.core.domain.cells.kinds.agent",
    "mobe.core.domain.cells.kinds.org.network",
})
WHEEL_HOOK_SOURCES = frozenset({
    "mobe.cli.packaging.tailcat_wheel",
    "mobe.cli.packaging.native_editable",
    "mobe.gui.install.resources",
})

NATIVE_MODULE_IMPORTERS = {"mobe._core.actors": frozenset({"mobe.core.engine.backends.native"})}
IntraRule, IntraAllowance, IntraDirty = legacy.IntraRule, legacy.IntraAllowance, legacy.IntraDirty
KERNEL_IMPL, KERNEL_NON_MANYSYS = legacy.KERNEL_IMPL, legacy.KERNEL_NON_MANYSYS
STATIC_KERNEL_SIBLINGS, kernel_non_manysys = legacy.STATIC_KERNEL_SIBLINGS, legacy.kernel_non_manysys
INTRA_DOMAIN_RULES = legacy.INTRA_DOMAIN_RULES
INTRA_DOMAIN_ALLOWANCES = legacy.INTRA_DOMAIN_ALLOWANCES
DIRTY_DELIVERY = legacy.DIRTY_DELIVERY
witness_of, intra_forbidden = legacy.witness_of, legacy.intra_forbidden

DATA_AREAS = ("src/mobe/skills",)


def in_data_area(path: str) -> bool:
    """True when a repo-relative path is inside a data area, compared BY PATH SEGMENT.

    Segment-wise on purpose: a string prefix would also swallow a sibling directory such as
    `src/mobe/skills-extra/`.
    """

    parts = Path(path).parts
    return any(parts[: len(Path(area).parts)] == Path(area).parts for area in DATA_AREAS)


DATA_AREA_MODULE_HEADS = tuple(module_name(f"{area}/__init__.py") for area in DATA_AREAS)


def module_in_data_area(module: str | None) -> bool:
    """True when a MODULE name belongs to a data area.

    Note that `mobe` itself is NOT a data-area module, so a data-area script importing the
    package root is a direction-2 failure.  That is DELIBERATE: the invariant is "the payload
    must not import product code", and the package root is product code.
    """

    if not module:
        return False
    return any(module == head or module.startswith(head + ".") for head in DATA_AREA_MODULE_HEADS)


def in_shared_package(module: str | None) -> bool:
    return module is not None and any(module == name or module.startswith(name + ".") for name in SHARED_PACKAGES)


def dirty_for(rule: IntraRule, origin: str) -> list[IntraDirty]:
    """The DIRTY_DELIVERY entries of ``rule`` for ``origin``."""

    return [entry for entry in DIRTY_DELIVERY if entry.rule_id == rule.rule_id and entry.source == origin]


def intra_allowed(origin: str, module: str, parent_only: bool = False) -> bool:
    """True when an allowance for ``origin`` covers ``module`` (or, as a parent package, leads to it)."""

    for allowance in INTRA_DOMAIN_ALLOWANCES:
        if under(origin, allowance.source) and (under(module, allowance.target) or (parent_only and under(allowance.target, module))):
            return True
    return False


def domain_of(module: str) -> str | None:
    if module == "mobe":
        return "kernel"
    parts = module.split(".")
    if len(parts) > 1 and parts[0] == "mobe" and parts[1] in DOMAINS:
        return parts[1]
    if any(under(module, client) for client in rules.CLIENT_ROOTS):
        return parts[1]
    if under(module, rules.NEW_TREE_ROOT):
        return "core"
    if module in {f"mobe.{Path(name).stem}" for name in OUTER_ENTRIES}:
        return "shell"
    return None


@dataclass
class Source:
    path: str
    module: str
    domain: str | None
    sha256: str
    tree: ast.Module
    data_area: bool = False

    @property
    def package(self) -> str:
        return self.module if self.path.endswith("/__init__.py") else self.module.rpartition(".")[0]


def relative_target(source: Source, name: str | None, level: int) -> str | None:
    try:
        return importlib.util.resolve_name("." * level + (name or ""), source.package) if level else name
    except (ImportError, ValueError):
        return None


class Audit:
    def __init__(self, root: Path):
        self.root = root
        self.sources: dict[str, Source] = {}
        self.modules: set[str] = set()
        self.violations: list[dict] = []
        self.unknown: list[dict] = []
        self.edges: list[dict] = []
        self.faces: dict[str, dict] = {}
        self.bindings: dict[str, dict] = {}
        self.managed_calls: set[tuple[str, int]] = set()
        self.imports_covered = 0
        self.dynamic_covered = 0
        self.parents: dict[str, dict] = {}
        self.tc_bindings: dict[str, tuple[set[str], set[str]]] = {}
        self.links: dict[str, list[tuple[str, str | None, bool, bool, ast.AST]]] = {}
        self.loads: dict[tuple[str, str | None, object], list[tuple[str, bool, bool]]] = {}
        self.dirty_used: set[tuple[IntraDirty, str]] = set()
        self.m_hits: list[dict] = []
        self.core_faces: set[str] = set()
        self.client_faces: set[str] = set()
        self.empty_initializers: set[str] = set()
        self.public_faces = PUBLIC_FACES.copy()
        self.private_lazy: dict[str, dict] = {}
        self.lazy_edges: list[tuple[Source, ast.AST, str, dict]] = []
        manysys_forbidden = kernel_non_manysys(root)
        self.intra_rules = tuple(
            IntraRule(row.rule_id, row.sources, tuple(dict.fromkeys((*row.forbidden, *manysys_forbidden))))
            if row.rule_id == "intra/manysys-leaf" else row
            for row in INTRA_DOMAIN_RULES
        )

    def location(self, source: Source, node: ast.AST | None) -> dict:
        line, column = getattr(node, "lineno", 1), getattr(node, "col_offset", 0)
        owner, current = [], node
        parents = self.parents.get(source.module, {})
        while current is not None and id(current) in parents:
            current = parents[id(current)]
            if isinstance(current, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                owner.append(current.name)
        qualified = ".".join(reversed(owner)) or "<module>"
        return {"path": source.path, "line": line, "column": column, "owner": qualified,
                "sha256": source.sha256,
                "site": f"{source.path}:{line}:{column}:{type(node).__name__}:{qualified}"}

    def error(self, kind: str, source: Source | None = None, node: ast.AST | None = None, **details):
        self.violations.append({"kind": kind, **(self.location(source, node) if source else {}), **details})

    def collect(self):
        base = self.root / "src/mobe"
        if not base.is_dir() or base.is_symlink():
            self.error("missing-product-root", path="src/mobe")
            return
        for directory, names, files in os.walk(base, followlinks=False):
            names[:] = sorted(name for name in names if name != "__pycache__")
            for name in names + sorted(files):
                path = Path(directory) / name
                if path.is_symlink():
                    self.error("source-symlink", path=path.relative_to(self.root).as_posix())
            names[:] = [name for name in names if not (Path(directory) / name).is_symlink()]
            for name in sorted(files):
                path = Path(directory) / name
                if path.is_symlink() or path.suffix not in {".py", ".pyi"}:
                    continue
                rel = path.relative_to(self.root).as_posix()
                try:
                    raw = path.read_bytes()
                except OSError as exc:
                    self.error("unreadable-input", path=rel, detail=str(exc))
                    continue
                try:
                    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
                    tree = ast.parse(raw.decode(encoding), filename=rel)
                except (SyntaxError, UnicodeError) as exc:
                    self.error("parse-error", path=rel, sha256=digest(raw), detail=str(exc))
                    continue
                mod = module_name(rel) if path.suffix == ".py" else module_name(rel[:-1])
                source = Source(rel, mod, domain_of(mod), digest(raw), tree, in_data_area(rel))
                if mod in self.sources:
                    self.error("duplicate-module", source, detail="Python and stub source share an ambiguous identity")
                    continue
                self.sources[mod] = source
                self.parents[mod] = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
                self.modules.update(".".join(mod.split(".")[:i]) for i in range(1, len(mod.split(".")) + 1))
                if source.data_area or in_shared_package(mod):
                    continue
                if mod.split(".")[:2] == ["mobe", "core"]:
                    kind, _owner = rules.classify(mod)
                    if kind == "unmapped":
                        self.error("unmapped-product-file", source, detail="not a module of the target structure")
                elif source.domain is None:
                    self.error("unmapped-product-file", source)
                elif mod != "mobe" and mod.split(".")[1] in DOMAINS:
                    tail = mod.split(".")[2:]
                    if tail and tail != ["interface"] and tail[0] != "impl":
                        self.error("unmapped-product-file", source, detail="domain code must live under impl")
        for face in sorted(PUBLIC_FACES):
            if face not in self.sources:
                self.error("missing-public-face", module=face)
        if "mobe" not in self.sources:
            self.error("missing-package-metadata", path="src/mobe/__init__.py")
        for module, source in self.sources.items():
            if source.package == module and all(astread.is_docstring(item) for item in source.tree.body):
                self.empty_initializers.add(module)
            if mrules.is_new_face(module) and astread.declares_exports(source.tree):
                if module not in NESTED_LAZY_EXPORTS or not astread.assignments_to(source.tree, "_EXPORTS"):
                    self.core_faces.add(module)
            elif module in rules.CLIENT_ROOTS and astread.declares_exports(source.tree):
                self.client_faces.add(module)
        self.public_faces.update(self.client_faces)

    def build_bindings(self):
        for module, source in self.sources.items():
            bindings = {}
            for node in ast.walk(source.tree):
                if not astread.module_level(self, source, node):
                    continue
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    bindings[node.name] = {"module": module, "symbol": node.name, "local": True}
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        for name in assigned_names(target):
                            bindings[name] = {"module": module, "symbol": name, "local": True}
                elif isinstance(node, ast.ImportFrom):
                    target = relative_target(source, node.module, node.level)
                    if not target:
                        continue
                    for alias in node.names:
                        child = f"{target}.{alias.name}"
                        bindings[alias.asname or alias.name] = {"module": child if child in self.modules else target,
                            "symbol": None if child in self.modules else alias.name}
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        bindings[alias.asname or alias.name.split(".")[0]] = {"module": alias.name if alias.asname else alias.name.split(".")[0], "symbol": None}
            self.bindings[module] = bindings

    def table_mutated(self, source: Source, name: str) -> bool:
        assignments = 0
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store):
                assignments += 1
            if isinstance(node, ast.Subscript) and is_name(node.value, name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                return True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and is_name(node.func.value, name):
                return True
            if isinstance(node, ast.AugAssign) and is_name(node.target, name):
                return True
        return assignments > 1

    def face(self, module: str, stack: tuple = ()) -> dict:
        if module in self.faces:
            return self.faces[module]
        source = self.sources.get(module)
        if source is None or module in stack:
            return {"names": [], "providers": {}}
        names, forwarded = None, None
        for node in source.tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(is_name(target, "__all__") for target in targets):
                    names = literal_strings(node.value)
                    if names is None:
                        self.error("nonliteral-all", source, node)
                    elif len(names) != len(set(names)):
                        self.error("duplicate-export", source, node)
            elif isinstance(node, ast.ImportFrom) and any(alias.name == "__all__" for alias in node.names):
                forwarded = relative_target(source, node.module, node.level)
                expected = module + ".interface" if module in {f"mobe.{d}" for d in DOMAINS} or module in self.core_faces else None
                if forwarded != expected or any(alias.name == "__all__" and alias.asname not in (None, "__all__") for alias in node.names):
                    self.error("invalid-all-forwarding", source, node, target=forwarded)
                    forwarded = None
        if self.table_mutated(source, "__all__"):
            self.error("mutated-export-table", source, table="__all__")
        if names is not None and forwarded is not None:
            self.error("invalid-all-forwarding", source, detail="forwarded __all__ is reassigned")
        providers = {}
        if forwarded:
            delegated = self.face(forwarded, (*stack, module))
            names = delegated["names"]
            getter = self.bindings[module].get("__getattr__", {})
            if getter.get("module") == forwarded and getter.get("symbol") == "__getattr__":
                providers = {name: {"module": forwarded, "symbol": name} for name in delegated["providers"]}
        if names is None:
            self.error("missing-export-allowlist", source)
            names = []
        for name in names:
            if name in self.bindings[module]:
                providers[name] = self.bindings[module][name]
        if module == "mobe.kernel.interface":
            table_name = "_ENGINE_AND_HOOK_EXPORTS"
        elif module in self.core_faces:
            table_name = "_EXPORTS"
        else:
            table_name = "_FACADE_EXPORTS"
        providers.update(self.lazy_map(source, names, table_name) or {})
        if module == "mobe.cli" and "main" in names and "main" not in providers:
            providers.update(astread.cli_entry_provider(source.tree))
        result = {"names": names, "providers": providers, "path": source.path, "sha256": source.sha256}
        self.faces[module] = result
        for name in names:
            provider = providers.get(name)
            chain, resolved = self.provider_chain(provider)
            if resolved is None:
                self.error("missing-export-provider", source, export=name, provider=provider)
            elif module in self.core_faces:
                target = next((name for name in chain if name != module and name in self.core_faces), None)
                if target is not None and not under(target, module.removesuffix(".interface")):
                    source_owner = rules.logical_owner(module)
                    if source_owner is None or source_owner != rules.logical_owner(target):
                        self.error("cross-owner-public-reexport", source, target=target, export=name, via=chain)
        if forwarded:
            for name in names:
                actual = providers.get(name)
                expected = delegated["providers"].get(name)
                if actual and expected and self.canonical_provider(actual) != self.canonical_provider(expected):
                    self.error("inconsistent-forwarded-provider", source, export=name, provider=actual)
        return result

    def canonical_provider(self, provider: dict) -> dict | None:
        _, resolved = self.provider_chain(provider)
        return resolved

    def provider_chain(self, provider: dict | None, *, stop_at=None) -> tuple[list[str], dict | None]:
        """Return the selected modules in load order and the final symbol separately."""

        modules = []
        seen = set()
        while provider is not None:
            module, symbol = provider["module"], provider.get("symbol")
            if not internal(module):
                return modules, {"module": module, "symbol": symbol}
            key = module, symbol
            if module not in self.modules:
                break
            if not modules or modules[-1] != module:
                modules.append(module)
            if symbol is None or provider.get("local") or (stop_at is not None and stop_at(module)):
                return modules, {"module": module, "symbol": symbol}
            if key in seen:
                break
            if module in self.public_faces or module in self.core_faces:
                provider = self.face(module)["providers"].get(symbol)
            else:
                provider = self.bindings.get(module, {}).get(symbol) or self.private_lazy.get(module, {}).get(symbol)
            seen.add(key)
        return modules, None

    def lazy_map(self, source: Source, names: list[str], table_name: str) -> dict | None:
        entries = astread.assignments_to(source.tree, table_name)
        if not entries:
            return None
        table = entries[0].value
        providers = {}
        valid = len(entries) == 1 and isinstance(table, ast.Dict)
        if valid:
            for key, value in zip(table.keys, table.values):
                if not isinstance(key, ast.Constant) or not isinstance(key.value, str) or key.value in providers:
                    valid = False
                    continue
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    providers[key.value] = {"module": value.value, "symbol": key.value}
                elif isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == 2 and isinstance(value.elts[0], ast.Constant) and isinstance(value.elts[0].value, str) and isinstance(value.elts[1], ast.Constant) and (isinstance(value.elts[1].value, str) or value.elts[1].value is None):
                    providers[key.value] = {"module": value.elts[0].value, "symbol": value.elts[1].value}
                else:
                    valid = False
        if not valid:
            self.error("invalid-lazy-provider-map", source, entries[0])
        missing = set(names) - set(providers)
        if source.module == "mobe.kernel.interface":
            missing -= self.bindings[source.module].keys()
        extras = set(providers) - set(names)
        if missing or extras:
            self.error("lazy-map-all-mismatch", source, missingFromAll=sorted(extras), missingFromMap=sorted(missing))
            valid = False
        if self.table_mutated(source, table_name):
            self.error("mutated-export-table", source, table=table_name)
            valid = False
        for node in ast.walk(source.tree):
            if is_name(node, table_name) and isinstance(node.ctx, ast.Load):
                parent = self.parents[source.module][id(node)]
                if not isinstance(parent, ast.Subscript) or parent.value is not node:
                    self.error("escaped-export-table", source, node)
                    valid = False
        if not any(isinstance(node, ast.FunctionDef) and node.name == "__getattr__" for node in source.tree.body):
            self.error("missing-lazy-facade", source)
        if not valid:
            return {}
        provider_modules = {provider["module"] for provider in providers.values()}
        call = astread.lazy_call_shape(source.tree, table, table_name, provider_modules)
        if call is None:
            return {}
        self.managed_calls.add((source.module, id(call)))
        self.lazy_edges.extend((source, call, name, provider) for name, provider in providers.items())
        return providers

    def edge_boundary_error(self, rule: str, source: Source, node: ast.AST, edge: dict, **details):
        self.error(rule, source, node, target=edge["to"], symbol=edge["symbol"], export=edge.get("export"),
                   importKind=edge["kind"], **{"from": source.module}, **details)

    def edge(self, source: Source, node: ast.AST, target: str | None, symbol: str | None, kind: str, **details):
        if not target:
            self.error("unresolved-import-target", source, node)
            return
        if not internal(target):
            return
        edge = {**self.location(source, node), "kind": kind, "from": source.module, "to": target, "symbol": symbol, **details}
        self.edges.append(edge)
        native_importers = NATIVE_MODULE_IMPORTERS.get(target)
        if native_importers is not None:
            if source.module not in native_importers:
                self.error("native-module-import", source, node, target=target)
            return
        if target not in self.modules:
            self.error("missing-internal-module", source, node, target=target)
            return
        self.intra_edge(source, node, target, symbol)
        destination_is_data = module_in_data_area(target)
        if source.data_area != destination_is_data:
            self.error(
                "data-area-imports-product-code" if source.data_area else "data-area-import",
                source,
                node,
                target=target,
            )
            return
        if destination_is_data:
            return
        if in_shared_package(source.module) and not in_shared_package(target):
            self.error("shared-package-imports-product-code", source, node, target=target)
            return
        if in_shared_package(target):
            return
        if source.module == "mobe.gui_build_hook" and kind == "dynamic-source-path" and target in WHEEL_HOOK_SOURCES:
            return
        if mrules.core_edge(self, source, node, edge):
            return
        destination = domain_of(target)
        if destination is None:
            self.error("unmapped-internal-module", source, node, target=target)
            return
        if source.domain is None:
            return
        if RANK[source.domain] < RANK[destination]:
            self.edge_boundary_error("reverse-domain", source, node, edge, sourceDomain=source.domain, targetDomain=destination)
        if source.domain == destination:
            return
        if astread.version_metadata(self, target, symbol):
            return
        if target not in PUBLIC_FACES:
            self.edge_boundary_error("public-face-bypass", source, node, edge)
        elif symbol is not None and symbol not in self.face(target)["names"]:
            self.error("unlisted-public-symbol", source, node, target=target, symbol=symbol)

    def intra_edge(self, source: Source, node: ast.AST, target: str, symbol: str | None):
        """Record the edge for the closure walk and reject a literal import a rule forbids."""

        typed = astread.type_checking(self, source, node)
        self.links.setdefault(source.module, []).append((target, symbol, typed, not typed and not astread.deferred(self, source, node), node))
        for rule in (row for row in self.intra_rules if any(under(source.module, prefix) for prefix in row.sources)):
            forbidden = intra_forbidden(rule, target)
            if forbidden and not intra_allowed(source.module, target):
                self.error("intra-domain-import", source, node, rule=rule.rule_id, target=target,
                           forbidden=forbidden, via=[], **{"from": source.module})

    def intra_loads(self, target: str, symbol: str | None, *, stop_at=None) -> list[tuple[str, bool, bool]]:
        """(module, reached only as a parent package, literal) for what importing ``target`` loads."""

        key = target, symbol, stop_at
        if key not in self.loads:
            loaded = [(target, False, True)] + [(parent, True, True) for parent in reversed(ancestors(target))]
            if symbol is not None and (target in self.public_faces or target in self.core_faces or target in self.private_lazy):
                chain, _ = self.provider_chain({"module": target, "symbol": symbol}, stop_at=stop_at)
                for provider in chain[1:]:
                    loaded.append((provider, False, False))
                    loaded.extend((parent, True, False) for parent in reversed(ancestors(provider)))
            self.loads[key] = list(dict.fromkeys(loaded))
        return self.loads[key]

    def provider_witness(self, target: str, symbol: str | None, loaded: str, *, stop_at) -> list[str]:
        chain, _ = self.provider_chain({"module": target, "symbol": symbol}, stop_at=stop_at)
        for index, provider in enumerate(chain):
            if loaded == provider or loaded in ancestors(provider):
                return [*chain[:index], loaded]
        return [loaded]

    def intra_closure(self):
        for origin in sorted(self.sources):
            for rule in (row for row in self.intra_rules if any(under(origin, prefix) for prefix in row.sources)):
                self.intra_walk(rule, origin)
        for entry in DIRTY_DELIVERY:
            rule = next((row for row in self.intra_rules if row.rule_id == entry.rule_id), None)
            if rule is None or not any(under(entry.source, prefix) and prefix in self.sources for prefix in rule.sources):
                continue
            for forbidden in entry.forbidden:
                if (entry, forbidden) not in self.dirty_used:
                    self.error("stale-intra-dirty-allowance", self.sources.get(entry.source), None, rule=entry.rule_id,
                               witness=entry.witness, forbidden=forbidden, **{"from": entry.source})

    def ancestors(self, module: str) -> list[str]:
        return ancestors(module)

    def m_closure(self):
        """The M1-M7 rows on the same graph; their hits are ledgered, so they are kept apart from ``violations``."""

        for hit in mrules.walk(self):
            source = self.sources[hit["from"]]
            self.m_hits.append({**self.location(source, None), **hit, "via": hit["via"]})
        self.violations.extend(mrules.unmapped(self))

    def intra_walk(self, rule: IntraRule, origin: str):
        """Breadth-first walk of what ``origin`` loads at import time; report each forbidden package once."""

        source = self.sources[origin]
        dirty = dirty_for(rule, origin)
        queue = deque()
        for target, symbol, typed, _, node in self.links.get(origin, []):
            if not typed:
                queue.extend((module, parent_only, None, (module,), node, literal) for module, parent_only, literal in self.intra_loads(target, symbol))
        queue.extend((parent, True, None, (parent,), None, False) for parent in reversed(ancestors(origin))
                     if not any(under(parent, prefix) for prefix in rule.sources))
        seen, reported = set(), set()
        while queue:
            module, parent_only, exempt, via, site, literal = queue.popleft()
            if parent_only and module not in self.sources:
                continue
            forbidden = intra_forbidden(rule, module)
            if parent_only and module == legacy.MOVED_CELLS:
                forbidden = None
            child_exempt = None
            if forbidden and intra_allowed(origin, module, parent_only):
                child_exempt = forbidden if intra_allowed(origin, module) else None
            elif forbidden and exempt == forbidden:
                child_exempt = None if parent_only else forbidden
            elif forbidden:
                excuse = next((entry for entry in dirty if not literal and witness_of(rule, via) == entry.witness and forbidden in entry.forbidden), None)
                if excuse is not None:
                    self.dirty_used.add((excuse, forbidden))
                    continue
                if not literal and forbidden not in reported:
                    reported.add(forbidden)
                    self.error("intra-domain-import", source, site, rule=rule.rule_id, target=module,
                               forbidden=forbidden, via=list(via), **{"from": origin})
                continue
            if module != origin and any(under(module, prefix) for prefix in rule.sources):
                continue
            if rule.rule_id == "intra/manysys-leaf" and parent_only and module == "mobe.kernel":
                continue
            key = (module, child_exempt, witness_of(rule, via) if dirty else None)
            if key in seen:
                continue
            seen.add(key)
            for target, symbol, _, eager, _ in self.links.get(module, []):
                if eager:
                    queue.extend((loaded, only_parent, child_exempt, (*via, loaded), site, False) for loaded, only_parent, _ in self.intra_loads(target, symbol))

    def static_imports(self, source: Source):
        for node in ast.walk(source.tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            self.imports_covered += 1
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.edge(source, node, alias.name, None, "import")
            else:
                base = relative_target(source, node.module, node.level)
                for alias in node.names:
                    if alias.name == "*":
                        self.error("star-import", source, node, target=base)
                        continue
                    child = f"{base}.{alias.name}" if base else ""
                    self.edge(source, node, child if child in self.modules else base, None if child in self.modules else alias.name, "from")

    def report(self) -> dict:
        self.collect()
        self.build_bindings()
        for module in sorted((NESTED_LAZY_EXPORTS & self.sources.keys()) - self.core_faces):
            source = self.sources[module]
            declarations = astread.assignments_to(source.tree, "__all__")
            if len(declarations) == 1 and (names := literal_strings(declarations[0].value)) is not None:
                self.private_lazy[module] = self.lazy_map(source, names, "_EXPORTS") or {}
        for module in sorted((self.public_faces | self.core_faces) & self.sources.keys()):
            self.face(module)
        for source, call, name, provider in self.lazy_edges:
            self.edge(source, call, provider["module"], provider.get("symbol"), "lazy-provider", export=name)
        for source in self.sources.values():
            self.static_imports(source)
            astread.dynamic_imports(self, source)
        self.intra_closure()
        self.m_closure()
        for source in self.sources.values():
            try:
                unchanged = digest((self.root / source.path).read_bytes()) == source.sha256
            except OSError:
                unchanged = False
            if not unchanged:
                self.error("input-drift", source)
        status = "FAIL" if self.violations else "BLOCKED" if self.unknown else "PASS"
        return {"schemaVersion": 1, "status": status, "root": str(self.root), "domainOrder": DOMAINS,
            "gateSha256": digest(Path(__file__).read_bytes()),
            "dynamicReviewStatus": "BLOCKED" if self.unknown else "PASS",
            "approvedOuterEntries": sorted(OUTER_ENTRIES), "filesCovered": len(self.sources),
            "importStatementsCovered": self.imports_covered, "dynamicCallsResolved": self.dynamic_covered,
            "unknownDynamicCalls": self.unknown, "violations": self.violations, "edges": self.edges,
            "inputs": [{"path": s.path, "sha256": s.sha256, "module": s.module, "domain": s.domain} for s in self.sources.values()],
            "publicFaces": [{"module": face, **self.faces[face],
                "canonicalExports": {name: self.canonical_provider(provider) for name, provider in self.faces[face]["providers"].items()}}
                for face in sorted(self.faces.keys() & PUBLIC_FACES)],
            "corePublicFaces": sorted(self.core_faces), "clientPublicFaces": sorted(self.client_faces),
            "mRules": [{"rule_id": row.rule_id, "sources": row.sources, "forbidden": row.forbidden, "allowed_faces": row.allowed_faces, "allow_own_module": row.allow_own_module} for row in rules.M_RULES],
            "mViolations": self.m_hits,
            "limitations": ["Static AST proof only; no product imported or runtime behavior proven.",
                "Reflective callable detection covers importlib.import_module, builtin __import__, runpy module/path calls and direct import aliases; indirect aliases, eval/exec and plugin reflection require separate review.",
                "Provider existence follows explicit imports/definitions; conditional runtime availability needs installed import tests."]}


def judge(files: dict, rule_id: str | None = None, pending: tuple = ()) -> dict:
    """The gate on a synthetic tree: ``files`` (repository-relative path -> text) over ``mrules.SCAFFOLD``.

    See ``mrules.judge``. The tree has no ``scripts/ci`` directory and so no
    ledger: an M hit is red.
    """

    return mrules.judge(scan, files, rule_id, pending)


def audit_tree(root: Path) -> dict:
    return Audit(root).report()


def scan(root: Path, base_ref: str | None = None, *, sync_baseline_targets: bool = False) -> dict:
    root = root.resolve()
    report = audit_tree(root)
    findings = mrules.ledger_diff(root, report, base_ref, sync_baseline_targets, audit_tree)
    report["violations"].extend(findings)
    report["status"] = "FAIL" if report["violations"] else "BLOCKED" if report["unknownDynamicCalls"] else "PASS"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--base-ref", help="exact Git event-base commit SHA for the ledger comparison")
    parser.add_argument("--sync-baseline-targets", action="store_true", help="refresh drifted targets and witnesses on a passing scan")
    args = parser.parse_args()
    report = scan(args.root, args.base_ref, sync_baseline_targets=args.sync_baseline_targets)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    for row in (*report["violations"], *report["mDiagnostics"]):
        if (line := mrules.describe(row)):
            print(line, file=sys.stderr)
        elif row["kind"] == "stale-intra-dirty-allowance":
            print(f"{row['rule']}: stale DIRTY_DELIVERY entry {row['from']} via {row['witness']} -> {row['forbidden']}; delete it", file=sys.stderr)
        elif row.get("rule"):
            chain = " -> ".join(row["via"]) or "direct"
            print(f"{row['rule']}: {row['from']} must not load {row['forbidden']} ({row['path']}:{row['line']}, via {chain})", file=sys.stderr)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
