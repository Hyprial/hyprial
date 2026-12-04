# Decision record (file header; no inline comments by repository rule):
# - Core restructure step 0 (2026-12-03): the readers of the source AST that
#   the gate's Audit carried as methods moved here, unchanged, so the gate
#   entry file stays under its line budget. They moved with `self` renamed to
#   `audit` and calls between them made direct; nothing else was rewritten.
#   Their decisions (what a supported lazy facade may look like, which
#   reflective calls are resolved, that an unresolved one is a review lead)
#   stay with the gate, which imports this module as `astread` because its own
#   public `scan()` owns the name `scan`.
# - They read the audit the gate built (its root, the parent map and the
#   bindings of one source) and report only through its outlets: `edge`,
#   `error`, the `unknown` list and the covered-call counters. The single
#   write is the memo `type_checking` keeps per module (which names stand for
#   `TYPE_CHECKING` and for the `typing` module); it caches, it decides nothing.
# - The module-name and AST-node helpers (`module_name`, `internal`, `digest`,
#   `literal_strings`, `is_name`, `assigned_names`) are defined here once and
#   imported back by the gate, which still exposes them under those names.
# - `module_level` and `deferred` walk the same parent chain and differ only in
#   what counts as "inside" (a class body is module level for bindings, not
#   for an import). They are kept apart on purpose: merging them would be a
#   rewrite of two long-standing readers, not a move.
# - Reconciliation with #112: a fixed literal import in a lazy facade is
#   provable when every validated export points to that same module.
"""AST readers of the boundary gate: imports, lazy facade shape, node positions, paths.

Loaded by path next to ``check_module_boundaries.py`` (the ``scripts/`` tree
is not a package). Every reader takes the ``Audit`` it reads as its first
argument and is otherwise the method it replaces. In file order:

``digest(data)`` / ``internal(module)`` / ``module_name(relative)`` /
``literal_strings(node)`` / ``is_name(node, name)`` / ``assigned_names(node)``
-> the shared module-name and AST-node helpers;
``type_checking(audit, source, node)`` -> True under `if TYPE_CHECKING`;
``module_level(audit, source, node)`` -> True at module level outside `TYPE_CHECKING`;
``deferred(audit, source, node)`` -> True inside a function or lambda body;
``lazy_call_shape(tree, table, table_name, provider_modules)`` -> the reflective call of a supported facade, else None;
``dynamic_imports(audit, source)`` -> None (records edges and unknown calls);
``literal_source_path(audit, source, node, seen=())`` -> the path a literal expression names, else None.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
from pathlib import Path


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def under(module: str, prefix: str) -> bool:
    """True when ``module`` is ``prefix`` or lies below it, compared by name segment."""

    return module == prefix or module.startswith(prefix + ".")


def ancestors(module: str) -> list[str]:
    """The packages above ``module``, nearest first."""

    parts = module.split(".")
    return [".".join(parts[:index]) for index in range(1, len(parts))]


def version_metadata(audit, target: str, symbol: str | None) -> bool:
    return target == "mobe" and symbol == "__version__" and "__version__" in audit.bindings.get("mobe", {})


def internal(module: str) -> bool:
    return module == "mobe" or module.startswith("mobe.")

def module_name(relative: str) -> str:
    parts = relative.removeprefix("src/").removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)

def literal_strings(node: ast.AST) -> list[str] | None:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return None
    if all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.elts):
        return [item.value for item in node.elts]
    return None

def is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def is_docstring(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)

def assigned_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [name for item in node.elts for name in assigned_names(item)]
    return []

def type_checking(audit, source, node: ast.AST) -> bool:
    if source.module not in audit.tc_bindings:
        names, modules = {"TYPE_CHECKING"}, {"typing"}
        for item in ast.walk(source.tree):
            if isinstance(item, ast.ImportFrom) and item.module == "typing":
                names.update(alias.asname or alias.name for alias in item.names if alias.name == "TYPE_CHECKING")
            elif isinstance(item, ast.Import):
                modules.update(alias.asname or alias.name for alias in item.names if alias.name == "typing")
        audit.tc_bindings[source.module] = names, modules
    names, modules = audit.tc_bindings[source.module]
    current = node
    while id(current) in audit.parents[source.module]:
        parent = audit.parents[source.module][id(current)]
        if isinstance(parent, ast.If) and current in parent.body:
            test = parent.test
            if (isinstance(test, ast.Name) and test.id in names) or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING" and isinstance(test.value, ast.Name) and test.value.id in modules):
                return True
        current = parent
    return False

def module_level(audit, source, node: ast.AST) -> bool:
    current = node
    while id(current) in audit.parents[source.module]:
        current = audit.parents[source.module][id(current)]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return False
    return not type_checking(audit, source, node)

def deferred(audit, source, node: ast.AST) -> bool:
    current = node
    while id(current) in audit.parents[source.module]:
        current = audit.parents[source.module][id(current)]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return True
    return False

def assignments_to(tree: ast.Module, name: str) -> list[ast.Assign | ast.AnnAssign]:
    return [
        node for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
            is_name(target, name) for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
    ]


def declares_exports(tree: ast.Module) -> bool:
    return bool(assignments_to(tree, "__all__")) or any(
        isinstance(node, ast.ImportFrom) and any(alias.name == "__all__" for alias in node.names)
        for node in tree.body
    )


CLI_ENTRY_GETTER = ast.parse('''
if name != "main":
    raise AttributeError(name)
from .runtime.entry import main
return main
''').body


def cli_entry_provider(tree: ast.Module) -> dict:
    getters = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "__getattr__"]
    if len(getters) == 1:
        getter = getters[0]
        args = getter.args
        if [arg.arg for arg in args.args] != ["name"] or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults:
            return {}
        if not getter.decorator_list and [ast.dump(node) for node in getter.body] == [ast.dump(node) for node in CLI_ENTRY_GETTER]:
            return {"main": {"module": "mobe.cli.runtime.entry", "symbol": "main"}}
    return {}


def lazy_call_shape(tree: ast.Module, table: ast.Dict, table_name: str, provider_modules: set[str]) -> ast.Call | None:
    """Prove that a lazy getter loads the declared providers."""
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "__getattr__"]
    if len(functions) != 1:
        return None
    function = functions[0]
    if len(function.args.args) != 1 or function.args.posonlyargs or function.args.kwonlyargs or function.args.vararg or function.args.kwarg:
        return None
    public_name = function.args.args[0].arg
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body.pop(0)
    if not body or not isinstance(body[0], ast.Try):
        return None
    guard = body.pop(0)
    if len(guard.body) != 1 or len(guard.handlers) != 1 or guard.orelse or guard.finalbody:
        return None
    lookup, handler = guard.body[0], guard.handlers[0]
    if not isinstance(lookup, ast.Assign) or len(lookup.targets) != 1 or not isinstance(lookup.value, ast.Subscript) or not is_name(lookup.value.value, table_name) or not is_name(lookup.value.slice, public_name):
        return None
    if not is_name(handler.type, "KeyError") or len(handler.body) != 1 or not isinstance(handler.body[0], ast.Raise) or not isinstance(handler.body[0].exc, ast.Call) or not is_name(handler.body[0].exc.func, "AttributeError"):
        return None
    targets = assigned_names(lookup.targets[0])
    pair_values = all(isinstance(value, (ast.Tuple, ast.List)) for value in table.values)
    if len(targets) != (2 if pair_values else 1):
        return None
    module_var, symbol_var = targets[0], targets[1] if pair_values else public_name
    if len(set([public_name, *targets])) != len(targets) + 1:
        return None
    reflect_names = {alias.asname or alias.name for item in tree.body if isinstance(item, ast.ImportFrom) and item.module == "importlib" for alias in item.names if alias.name == "import_module"}
    if body and isinstance(body[0], ast.ImportFrom) and body[0].module == "importlib" and len(body[0].names) == 1 and body[0].names[0].name == "import_module":
        reflect_names = {body.pop(0).names[0].asname or "import_module"}
    if not body or not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1 or not isinstance(body[0].targets[0], ast.Name):
        return None
    assignment = body.pop(0)
    value = assignment.value
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in reflect_names:
        dynamic = value
        provider_var = assignment.targets[0].id
        if not pair_values or not body or not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1 or not isinstance(body[0].targets[0], ast.Name):
            return None
        assignment = body.pop(0)
        selected = assignment.value
        if not isinstance(selected, ast.IfExp) or not isinstance(selected.test, ast.Compare) or not is_name(selected.test.left, symbol_var) or len(selected.test.ops) != 1 or not isinstance(selected.test.ops[0], ast.Is) or len(selected.test.comparators) != 1 or not isinstance(selected.test.comparators[0], ast.Constant) or selected.test.comparators[0].value is not None or not is_name(selected.body, provider_var):
            return None
        access = selected.orelse
        if not isinstance(access, ast.Call) or not is_name(access.func, "getattr") or len(access.args) != 2 or access.keywords or not is_name(access.args[0], provider_var) or not is_name(access.args[1], symbol_var):
            return None
    else:
        if pair_values and any(isinstance(value.elts[1], ast.Constant) and value.elts[1].value is None for value in table.values):
            return None
        if not isinstance(value, ast.Call) or not is_name(value.func, "getattr") or len(value.args) != 2 or value.keywords or not is_name(value.args[1], symbol_var):
            return None
        dynamic = value.args[0]
    if not isinstance(dynamic, ast.Call) or not isinstance(dynamic.func, ast.Name) or dynamic.func.id not in reflect_names or len(dynamic.args) != 1 or dynamic.keywords:
        return None
    target = dynamic.args[0]
    if not is_name(target, module_var):
        if not isinstance(target, ast.Constant) or not isinstance(target.value, str) or provider_modules != {target.value}:
            return None
    result_var = assignment.targets[0].id
    if body and isinstance(body[0], ast.Assign):
        cache = body.pop(0)
        if len(cache.targets) != 1 or not isinstance(cache.targets[0], ast.Subscript) or not isinstance(cache.targets[0].value, ast.Call) or not is_name(cache.targets[0].value.func, "globals") or cache.targets[0].value.args or cache.targets[0].value.keywords or not is_name(cache.targets[0].slice, public_name) or not is_name(cache.value, result_var):
            return None
    if len(body) != 1 or not isinstance(body[0], ast.Return) or not is_name(body[0].value, result_var):
        return None
    return dynamic

def dynamic_imports(audit, source):
    names, modules = {"__import__": "__import__"}, {}
    for node in ast.walk(source.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in {"importlib", "builtins", "runpy"}:
                    modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in {"importlib", "builtins", "runpy"}:
            for alias in node.names:
                if alias.name in {"import_module", "__import__", "run_module", "run_path"}:
                    names[alias.asname or alias.name] = alias.name
    for node in ast.walk(source.tree):
        if not isinstance(node, ast.Call):
            continue
        callable_name = names.get(node.func.id) if isinstance(node.func, ast.Name) else None
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in modules:
            owner = modules[node.func.value.id]
            if (owner == "importlib" and node.func.attr == "import_module") or (owner == "builtins" and node.func.attr == "__import__") or (owner == "runpy" and node.func.attr in {"run_module", "run_path"}):
                callable_name = node.func.attr
        if callable_name is None:
            continue
        if (source.module, id(node)) in audit.managed_calls:
            audit.dynamic_covered += 1
            continue
        first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in {"name", "mod_name"}), None)
        target = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
        if target and target.startswith(".") and callable_name == "import_module":
            package = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "package"), None)
            package_name = source.package if is_name(package, "__package__") else package.value if isinstance(package, ast.Constant) and isinstance(package.value, str) else None
            try:
                target = importlib.util.resolve_name(target, package_name) if package_name else None
            except (ImportError, ValueError):
                target = None
        if callable_name == "run_path":
            path = literal_source_path(audit, source, first)
            if path is not None and path.is_relative_to(audit.root / "src/mobe"):
                audit.dynamic_covered += 1
                audit.edge(source, node, module_name(path.relative_to(audit.root).as_posix()), None, "dynamic-source-path")
                continue
        if target is None or callable_name == "run_path":
            audit.unknown.append({**audit.location(source, node), "kind": "unresolved-dynamic-call", "callable": callable_name,
                "callSha256": digest(ast.dump(node, include_attributes=False).encode()),
                "detail": "possible internal runtime import requires callsite review; no dynamic-call waiver"})
        else:
            audit.dynamic_covered += 1
            audit.edge(source, node, target, None, "dynamic")
            if callable_name == "__import__" and internal(target):
                fromlist = node.args[3] if len(node.args) > 3 else next((k.value for k in node.keywords if k.arg == "fromlist"), None)
                if fromlist is not None:
                    members = literal_strings(fromlist)
                    if members is None:
                        audit.unknown.append({**audit.location(source, node), "kind": "unresolved-dynamic-fromlist", "callable": callable_name,
                            "callSha256": digest(ast.dump(node, include_attributes=False).encode()), "detail": "computed fromlist can select internal child modules"})
                    else:
                        for member in members:
                            if member == "*":
                                audit.error("star-import", source, node, target=target)
                                continue
                            child = f"{target}.{member}"
                            audit.edge(source, node, child if child in audit.modules else target, None if child in audit.modules else member, "dynamic-fromlist")

def literal_source_path(audit, source, node: ast.AST | None, seen: tuple = ()) -> Path | None:
    """Only __file__ + pathlib parent/with_name/literal joins; no runtime IO."""
    if is_name(node, "__file__"):
        return audit.root / source.path
    if isinstance(node, ast.Name) and node.id not in seen:
        scope = node
        while id(scope) in audit.parents[source.module]:
            scope = audit.parents[source.module][id(scope)]
            if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                parameters = scope.args.posonlyargs + scope.args.args + scope.args.kwonlyargs
                if any(argument.arg == node.id for argument in parameters) or any(isinstance(item, ast.Name) and item.id == node.id and isinstance(item.ctx, ast.Store) for item in ast.walk(scope)):
                    return None
        values = [item.value for item in source.tree.body if isinstance(item, ast.Assign) and len(item.targets) == 1 and is_name(item.targets[0], node.id)]
        if len(values) == 1:
            return literal_source_path(audit, source, values[0], (*seen, node.id))
    if isinstance(node, ast.Call) and not node.keywords:
        path_names = {alias.asname or alias.name for item in source.tree.body if isinstance(item, ast.ImportFrom) and item.module == "pathlib" for alias in item.names if alias.name == "Path"}
        if isinstance(node.func, ast.Name) and node.func.id in path_names | {"str"} and len(node.args) == 1:
            return literal_source_path(audit, source, node.args[0], seen)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "with_name" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            base = literal_source_path(audit, source, node.func.value, seen)
            if base is not None:
                try:
                    return base.with_name(node.args[0].value)
                except ValueError:
                    return None
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = literal_source_path(audit, source, node.value, seen)
        return base.parent if base is not None else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
        base = literal_source_path(audit, source, node.left, seen)
        return (base / node.right.value).resolve() if base is not None else None
    return None
