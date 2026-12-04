"""AST helpers for the T11 resident ownership tripwire (no inventory data here).

The frozen ledger keeps pre-relocation identities. This module owns the single
live projection used by every current-path consumer: ``live_path`` translates a
frozen identity with ``scripts/rename/core_layout.json`` plus exact file
overrides verified against the live tree, and ``live_origins`` classifies both
the frozen identity and the projected current path to the same original
attribution, so the frozen union, parts and historical rows stay byte-identical.
Shared ``core/app`` landings additionally use the generated exact per-file Git
evidence in ``scripts/rename/shared_root_sources.json``: proven non-daemon
origins keep their attribution, everything else at a shared landing fails
closed.
"""
from __future__ import annotations
import ast
from importlib.util import resolve_name
import json
from pathlib import Path
import re

_LOGIN_MODULES = {"mobe.login", "mobe.shell.login", "mobe.core.app.login", "mobe.core.app.login.flow", "mobe.core.app.login.oidc"}
_GETTER = ast.parse('''
def __getattr__(name: str):
    try:
        module_path, symbol_name = _FACADE_EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module
    provider = import_module(module_path)
    export = provider if symbol_name is None else getattr(provider, symbol_name)
    globals()[name] = export
    return export
''').body[0]
_DIR = ast.parse("def __dir__() -> list[str]:\n    return sorted(__all__)\n").body[0]
_ORG_NETWORK_GETTER = ast.parse('''
def __getattr__(name: str):
    try:
        module, symbol = _EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module
    value = getattr(import_module(module), symbol)
    globals()[name] = value
    return value
''').body[0]
_ORG_NETWORK_DIR = ast.parse("def __dir__() -> list[str]:\n    return sorted(set(globals()) | set(__all__))\n").body[0]
_ORG_NETWORK_FACADE = "core/domain/cells/kinds/org/network/__init__.py"
_ORG_NETWORK_PREFIX = "mobe.core.domain.cells.kinds.org.network."
_TYPE_CHECKING_IMPORT = ast.parse("from typing import TYPE_CHECKING").body[0]
_UNKNOWN_LITERAL = object()


def _literal(node):
    # Only literals and literal-string concatenation; no evaluation or dataflow.
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if isinstance(left, str) and isinstance(right, str):
            return left + right
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return _UNKNOWN_LITERAL


def _strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for key, val in value.items() for part in (key, val) for item in _strings(part)]
    if isinstance(value, (tuple, list, set)):
        return [item for part in value for item in _strings(part)]
    return []


def _org_network_binding_only(tree: ast.Module) -> bool:
    """Recognize the declared org network binding and its matching type-only reexports."""
    body = tree.body[1:] if ast.get_docstring(tree) is not None else tree.body
    if len(body) != 6:
        return False
    typing_import, type_branch, table_node, exports_node, getter, directory = body
    if not (
        ast.dump(typing_import) == ast.dump(_TYPE_CHECKING_IMPORT)
        and ast.dump(getter) == ast.dump(_ORG_NETWORK_GETTER)
        and ast.dump(directory) == ast.dump(_ORG_NETWORK_DIR)
        and isinstance(table_node, ast.Assign)
        and isinstance(table_node.value, ast.Dict)
        and len(table_node.targets) == 1
        and isinstance(table_node.targets[0], ast.Name)
        and table_node.targets[0].id == "_EXPORTS"
        and isinstance(exports_node, ast.Assign)
        and isinstance(exports_node.value, ast.List)
        and len(exports_node.targets) == 1
        and isinstance(exports_node.targets[0], ast.Name)
        and exports_node.targets[0].id == "__all__"
    ):
        return False
    table = _literal(table_node.value)
    exports = _literal(exports_node.value)
    if not (
        isinstance(table, dict)
        and len(table) == len(table_node.value.keys)
        and isinstance(exports, list)
        and len(exports) == len(table)
        and all(isinstance(name, str) and name.isidentifier() for name in exports)
        and set(exports) == set(table)
    ):
        return False
    expected_imports = []
    for name, provider in table.items():
        if not isinstance(provider, tuple) or len(provider) != 2:
            return False
        module, symbol = provider
        if not (
            isinstance(module, str)
            and module.startswith(_ORG_NETWORK_PREFIX)
            and all(part.isidentifier() for part in module.removeprefix(_ORG_NETWORK_PREFIX).split("."))
            and symbol == name
        ):
            return False
        expected_imports.append(ast.ImportFrom(module=module, names=[ast.alias(name=name, asname=name)], level=0))
    expected_branch = ast.If(test=ast.Name(id="TYPE_CHECKING", ctx=ast.Load()), body=expected_imports, orelse=[])
    return ast.dump(type_branch) == ast.dump(expected_branch)


def _binding_only(tree, relative=None):
    """Static reexports or the exact lazy getter form for a declared binding."""
    if relative == _ORG_NETWORK_FACADE:
        return _org_network_binding_only(tree)
    table, exports = None, None
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
            return False
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass)):
            continue
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
            if not node.orelse and all(isinstance(item, (ast.Import, ast.ImportFrom)) for item in node.body):
                continue
            return False
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, _literal(node.value)
            if name == "_FACADE_EXPORTS":
                if table is not None or not isinstance(node.value, ast.Dict) or not isinstance(value, dict):
                    return False
                if len(value) != len(node.value.keys) or not all(
                    isinstance(key, str) and isinstance(provider, tuple) and len(provider) == 2 and
                    isinstance(provider[0], str) and (provider[1] is None or isinstance(provider[1], str))
                    for key, provider in value.items()
                ):
                    return False
                table = value
            elif name == "__all__":
                if exports is not None or not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
                    return False
                exports = value
            elif value is _UNKNOWN_LITERAL:
                return False
            continue
        if isinstance(node, ast.FunctionDef) and node.name in {"__getattr__", "__dir__"}:
            expected = _GETTER if node.name == "__getattr__" else _DIR
            if ast.dump(node, include_attributes=False) == ast.dump(expected, include_attributes=False):
                continue
        return False
    getters = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "__getattr__"]
    return (not getters and table is None) or (len(getters) == 1 and table is not None and exports is not None and
                                             len(exports) == len(set(exports)) and set(table) == set(exports))


def _protected_lines(source, relative, pattern):
    """Original forbidden vocabulary applied to implementation AST, not metadata."""
    tree = ast.parse(source, filename=relative)
    docstrings = {id(node.value) for parent in ast.walk(tree) if isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  for node in parent.body[:1] if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)}
    allowed, literal_stores, protected_names = set(docstrings), set(), set()
    login_gate = bool(pattern.search("run_login"))

    def forbidden(value):
        return any(pattern.search(item) or (login_gate and item in _LOGIN_MODULES) for item in _strings(value))

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = _literal(node.value)
            if value is not _UNKNOWN_LITERAL:
                allowed.update(id(child) for child in ast.walk(node.value))
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                stored = {child.id for target in targets for child in ast.walk(target) if isinstance(child, ast.Name)}
                literal_stores.update(id(child) for target in targets for child in ast.walk(target) if isinstance(child, ast.Name))
                if forbidden(value) or any(pattern.search(name) for name in stored):
                    protected_names.update(stored)
    lines = set()
    package = "mobe." + relative.removesuffix(".py").replace("/", ".")
    package = package.removesuffix(".__init__") if relative.endswith("/__init__.py") else package.rsplit(".", 1)[0]
    for node in ast.walk(tree):
        if id(node) in allowed:
            continue
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store) and id(node) in literal_stores:
                continue
            if pattern.search(node.id) or (isinstance(node.ctx, ast.Load) and node.id in protected_names):
                lines.add(node.lineno)
        elif isinstance(node, ast.Attribute) and pattern.search(node.attr):
            lines.add(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and pattern.search(node.name):
            lines.add(node.lineno)
        elif isinstance(node, (ast.Constant, ast.BinOp)) and forbidden(_literal(node)):
            lines.add(node.lineno)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if pattern.search(ast.unparse(node)):
                lines.add(node.lineno)
            if login_gate:
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                else:
                    module = node.module or ""
                    if node.level:
                        module = resolve_name("." * node.level + module, package)
                    modules = [module] + [module + "." + alias.name for alias in node.names]
                if set(modules) & _LOGIN_MODULES:
                    lines.add(node.lineno)
    return sorted(lines)


_LOGIN_PATTERN = re.compile(
    r"(?:from\s+mobe\.login\s+import|import\s+mobe\.login|from\s+mobe\s+import\s+login|"
    r"login\.json|SECRETS_DIRNAME|read_login_credential|refresh_access_token|run_login)"
)
_JOIN_PATTERN = re.compile(r"(?:tsnet_join|tsnet_sidecar|node\.json|TSNET_STATE_DIRNAME|run_join|install_sidecar)")

_LAYOUT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "rename" / "core_layout.json"
_FILE_OVERRIDES = {
    "daemon/impl/orgfs/web.py": "core/edge/services/orgfs_web/web.py",
    "daemon/impl/orgfs/webserver/__init__.py": "core/edge/services/orgfs_web/webserver/__init__.py",
    "daemon/impl/orgfs/webserver/config.py": "core/edge/services/orgfs_web/webserver/config.py",
    "daemon/impl/orgfs/webserver/identity.py": "core/edge/services/orgfs_web/webserver/identity.py",
    "daemon/impl/orgfs/webserver/ipc.py": "core/edge/services/orgfs_web/webserver/ipc.py",
    "daemon/impl/orgfs/webserver/server.py": "core/edge/services/orgfs_web/webserver/server.py",
    "daemon/impl/alias_resolver.py": "core/app/identity/impl/alias_resolver.py",
    "daemon/impl/desired_state_io.py": "core/app/state_persistence/impl/desired_state_io.py",
    "daemon/impl/forwarding_config.py": "core/app/configuration/impl/forwarding_config.py",
    "kernel/impl/facts/pac_dispatch_vocab.py": "core/domain/pac/contracts/dispatch_vocab.py",
    "daemon/impl/teleport/stream/unpack.py": "core/edge/adapters/storage/bundle_stream/unpack.py",
    "daemon/impl/cells/runtime/cache.py": "core/domain/cells/persistence/cache.py",
    "daemon/impl/cells/runtime/cache_identity.py": "core/domain/cells/persistence/cache_identity.py",
}
_LEGACY_OVERRIDES = {new: old for old, new in _FILE_OVERRIDES.items()}


def _relocation_pairs() -> list[tuple[str, str]]:
    raw = json.loads(_LAYOUT_PATH.read_text(encoding="utf-8"))
    pairs = [
        (old.replace(".", "/").removeprefix("mobe/"), new.replace(".", "/").removeprefix("mobe/"))
        for old, new in raw.items()
    ]
    return sorted(pairs, key=lambda pair: -len(pair[0]))


_RELOCATIONS = _relocation_pairs()


def _landing_olds(key: str) -> list[str]:
    best, olds = 0, []
    for old, new in _RELOCATIONS:
        if key == new + ".py" or key.startswith(new + "/"):
            if len(new) > best:
                best, olds = len(new), [old]
            elif len(new) == best:
                olds.append(old)
    return olds


def _has_landing(key: str) -> bool:
    """True when any relocation row names a current landing for ``key``."""

    return bool(_landing_olds(key))


def ambiguous_shared_root(key: str) -> bool:
    """Maximal landings name both daemon and non-daemon pre-image roots."""

    olds = _landing_olds(key)
    return any(old.startswith("daemon/") for old in olds) and any(
        not old.startswith("daemon/") for old in olds
    )


_EXACT_SOURCES_PATH = Path(__file__).resolve().parents[3] / "scripts" / "rename" / "shared_root_sources.json"


def exact_shared_root_document() -> dict:
    """The generated exact Git evidence for shared-root current paths."""

    return json.loads(_EXACT_SOURCES_PATH.read_text(encoding="utf-8"))


def exact_non_daemon_sources() -> set[str]:
    """Current paths whose exact Git evidence proves a non-daemon origin."""

    document = exact_shared_root_document()
    return set(document["non_daemon"]) | set(document["new_package_inits"])


_EXACT_NON_DAEMON = exact_non_daemon_sources()


def in_live_resident_scope(relative: str, origins: dict) -> bool:
    """The one scope predicate shared by the real scan and the live-tree check.

    Declared rows are always scanned. Exact non-daemon evidence only exempts
    ambiguous shared-root paths, so a forged entry cannot cover an
    unambiguous daemon landing; every other unclassified file at a daemon or
    ambiguous landing, or with no landing at all, fails closed into the scan.
    """

    if relative in origins:
        return True
    if relative in _EXACT_NON_DAEMON and ambiguous_shared_root(relative):
        return False
    return (ambiguous_shared_root(relative) or legacy_path(relative).startswith("daemon/")
            or (relative.startswith("core/") and not _has_landing(relative)))


def live_path(key: str) -> str:
    """Current path of a frozen pre-relocation identity (identity if unmoved)."""

    if key in _FILE_OVERRIDES:
        return _FILE_OVERRIDES[key]
    for old, new in _RELOCATIONS:
        if key == old + ".py" or key.startswith(old + "/"):
            return new + key[len(old):]
    return key


def legacy_path(key: str) -> str:
    """Pre-relocation identity of a current path; most specific landing wins."""

    if key in _LEGACY_OVERRIDES:
        return _LEGACY_OVERRIDES[key]
    best: tuple[str, str] | None = None
    for old, new in _RELOCATIONS:
        if key == new + ".py" or key.startswith(new + "/"):
            if best is None or len(new) > len(best[1]):
                best = (old, new)
    if best is None:
        return key
    old, new = best
    return old + key[len(new):]


def declared_legacy_path(key: str) -> str:
    """Declared rows originate in daemon/impl: a merged landing namespace
    resolves to the daemon candidate, not to the neighbour's pre-image."""

    if key in _LEGACY_OVERRIDES:
        return _LEGACY_OVERRIDES[key]
    best: tuple[str, str] | None = None
    for old, new in _RELOCATIONS:
        if not old.startswith("daemon/"):
            continue
        if key == new + ".py" or key.startswith(new + "/"):
            if best is None or len(new) > len(best[1]):
                best = (old, new)
    if best is None:
        return legacy_path(key)
    old, new = best
    return old + key[len(new):]


_USER_DELIVERY_OLD = "daemon/impl/adapters/user_delivery/"
_USER_DELIVERY_INIT = "core/domain/messaging/user_delivery/__init__.py"


def live_ledger_paths(origins: dict, historical: frozenset[str]) -> dict[str, str]:
    """Project live identities, keeping the #157 replacement package distinct."""
    retired_init = _USER_DELIVERY_OLD + "__init__.py"
    retired_parts = {_USER_DELIVERY_OLD + name for name in ("actor.py", "ledger_actor.py", "receiver.py")}
    if (
        origins.get(retired_init) == ("other-original", ("src/mobe/squire/",))
        and origins.get(_USER_DELIVERY_INIT) == ("resident", ("src/mobe/core/domain/messaging/user_delivery/",))
        and retired_parts <= historical
    ):
        historical = historical | {retired_init}
    return {old: live_path(old) for old in origins if old not in historical}


def live_origins() -> dict:
    """The one reconcilable projection of the frozen ledger onto current paths.

    Both the frozen identity and the projected current path classify to the
    same original (role, origins); historical rows keep their old identity.
    """

    from .resident_metadata import HISTORICAL_ROWS
    from .test_native_resident_tripwires import NATIVE_ORIGINS

    projected = dict(NATIVE_ORIGINS)
    for old, new in live_ledger_paths(NATIVE_ORIGINS, HISTORICAL_ROWS).items():
        if new != old and new in projected:
            raise ValueError(f"relocation collision at {new!r}: {old!r}")
        projected[new] = NATIVE_ORIGINS[old]
    return projected


def scan_sources(sources, pattern, origins):
    """Classify every source against ``origins`` (the caller's literal inventory)."""
    offenders = {}
    for relative, source in sorted(sources.items()):
        declared = origins.get(relative)
        if declared is None:
            offenders[relative] = [1]  # Unclassified additions are a review-required failure.
            continue
        role, _ = declared
        try:
            if role == "binding":
                lines = [] if _binding_only(ast.parse(source), relative) else [1]
            elif role == "resident":
                lines = _protected_lines(source, relative, pattern)
            else:
                lines = []  # Exact old-root origin, never a directory/prefix waiver.
        except (SyntaxError, ValueError, TypeError):
            lines = [1]
        if lines:
            offenders[relative] = lines
    return offenders


def scan_resident_offenders(src_root: Path, pattern, origins, historical):
    """Scan current daemon inputs for classification, then the resident scope.

    The live scan and the live-tree reconciliation share
    ``in_live_resident_scope``: every projected row, every unclassified file
    at a daemon or ambiguous shared landing without exact non-daemon Git
    evidence, and every brand-new identity with no landing at all. Exact
    evidence never exempts unambiguous daemon landings. Resident rows outside
    ``daemon/`` and ``core/`` keep their own cluster scan; only current
    identities take the missing-file check.
    """
    root = src_root / "mobe"
    sources = {}
    for top in ("daemon", "core"):
        for path in sorted((root / top).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if in_live_resident_scope(relative, origins):
                sources[relative] = path.read_text(encoding="utf-8")
    extra_clusters = {str(Path(path).parent) for path, (role, _) in origins.items()
                      if role == "resident" and not path.startswith(("daemon/", "core/"))}
    for cluster in sorted(extra_clusters):
        for path in sorted((root / cluster).rglob("*.py")):
            sources[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    result = scan_sources(sources, pattern, origins)
    for relative, (role, _) in origins.items():
        if (role == "resident" and live_path(relative) == relative
                and relative not in sources and relative not in historical):
            result[relative] = [1]  # A moved/deleted live descendant cannot silently shrink the scan.
    return {root / path: lines for path, lines in result.items()}


def native_scan_sources(sources, pattern):
    """Use the closed literal inventory without changing scan semantics."""

    return scan_sources(sources, pattern, live_origins())


def native_resident_offenders(src_root: Path, pattern):
    """Scan all daemon inputs with the same live and historical inventory."""
    from .resident_metadata import HISTORICAL_ROWS

    return scan_resident_offenders(src_root, pattern, live_origins(), HISTORICAL_ROWS)
