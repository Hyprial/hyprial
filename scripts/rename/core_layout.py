"""Plan or replay the core directory migration against Git-tracked files."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from importlib.util import resolve_name
from itertools import groupby
from pathlib import Path, PurePosixPath

import libcst as cst
from libcst.helpers import get_full_name_for_node

from impl import engine, paths


MANIFEST = Path(__file__).with_name("core_layout.json")
SOURCE = "src/"
ORIGINAL_CLI_ENTRY = "src/mobe/cli.py"
CLI_ENTRY = "src/mobe/cli/__main__.py"
RESOURCE_REFERENCES = {
    "src/mobe/gui_build_hook.py": {
        "shell/impl/packaging/": "cli/packaging/",
        "shell/impl/gui/": "gui/",
    },
    "src/mobe/daemon/impl/network/tailcat/binary.py": {
        "Path(__file__).resolve().parents[4]": "Path(__file__).resolve().parents[6]",
    },
}
KEEP = {
    "docs/design/module-structure-target-2026-12-03.md",
    "scripts/ci/import-ratchet-exceptions.json",
    "scripts/refactor/integration-contract.python.json",
    "tests/tooling/architecture/rename/test_core_layout.py",
}


def prefix_expression(keys: list[str], *, path: bool = False) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(key) for key in sorted(keys, key=len, reverse=True))
    end = r"(?=\/|\.py\b|[^a-zA-Z0-9_./-]|$)" if path else r"(?![a-zA-Z0-9_])"
    return re.compile(r"(?<![a-zA-Z0-9_./-])(?:" + alternatives + ")" + end)


class Layout:
    def __init__(self, mapping: dict[str, str], tracked: list[str]) -> None:
        self.mapping = mapping
        self.modules = {
            module_name(path)
            for path in tracked
            if path.startswith("src/mobe/") and path.endswith(".py")
        }
        self.modules |= {
            ".".join(module.split(".")[:end])
            for module in self.modules
            for end in range(1, len(module.split(".")))
        }
        self.module_pattern = prefix_expression(list(mapping))
        self.source_paths = {
            old.replace(".", "/"): new.replace(".", "/") for old, new in mapping.items()
        }
        self.source_paths.update({f"src/{old}": f"src/{new}" for old, new in list(self.source_paths.items())})
        self.source_paths[ORIGINAL_CLI_ENTRY] = CLI_ENTRY
        self.path_pattern = prefix_expression(list(self.source_paths), path=True)

    def module(self, name: str) -> str:
        return self.module_pattern.sub(lambda match: self.mapping[match[0]], name, count=1)

    def destination(self, path: str) -> str:
        if not path.startswith("src/mobe/"):
            return path
        return self.path_pattern.sub(lambda match: self.source_paths[match[0]], path, count=1)

    def references(self, text: str) -> str:
        text = self.path_pattern.sub(lambda match: self.source_paths[match[0]], text)
        return self.module_pattern.sub(lambda match: self.mapping[match[0]], text)

    def import_destination(self, base: str, name: str) -> tuple[str, str]:
        child = f"{base}.{name}"
        if child not in self.modules:
            return self.module(base), name
        parent, _, leaf = self.module(child).rpartition(".")
        return parent, leaf


def module_name(path: str) -> str:
    return path.removeprefix(SOURCE).removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def package_name(path: str) -> str:
    module = module_name(path)
    return module if path.endswith("/__init__.py") else module.rpartition(".")[0]


def to_relative(base: str, package: str) -> str:
    base_parts = base.split(".")
    package_parts = package.split(".")
    common = 0
    for left, right in zip(base_parts, package_parts):
        if left != right:
            break
        common += 1
    if not common:
        return base
    return "." * (1 + len(package_parts) - common) + ".".join(base_parts[common:])


class RebaseImports(cst.CSTTransformer):
    def __init__(self, layout: Layout, old: str, new: str) -> None:
        self.layout = layout
        self.old = package_name(old)
        self.new = package_name(new)

    def leave_ImportFrom(self, original: cst.ImportFrom, updated: cst.ImportFrom):
        module = get_full_name_for_node(updated.module) if updated.module else ""
        relative = len(updated.relative)
        before = "." * relative + module
        base = resolve_name(before, self.old) if relative else module
        if not base.startswith("mobe.") and base != "mobe":
            return updated
        if isinstance(updated.names, cst.ImportStar):
            target = self.layout.module(base)
            return self.rebase(updated, before, target)

        destinations = [self.layout.import_destination(base, alias.name.value) for alias in updated.names]
        if all(target == self.layout.module(base) and name == alias.name.value
               for (target, name), alias in zip(destinations, updated.names)):
            return self.rebase(updated, before, self.layout.module(base))

        statements = []
        for target, group in groupby(zip(destinations, updated.names), key=lambda item: item[0][0]):
            aliases = []
            for (_, name), alias in group:
                if name != alias.name.value:
                    alias = alias.with_changes(name=cst.Name(name), asname=alias.asname or cst.AsName(alias.name))
                aliases.append(alias)
            if updated.lpar is None:
                aliases[-1] = aliases[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
            statements.append(self.rebase(updated.with_changes(names=tuple(aliases)), before, target))
        return cst.FlattenSentinel(statements)

    def rebase(self, stmt: cst.ImportFrom, before: str, target: str) -> cst.ImportFrom:
        after = to_relative(target, self.new) if stmt.relative else target
        if after == before:
            return stmt
        module = after.lstrip(".")
        dots = tuple(cst.Dot() for _ in range(len(after) - len(module)))
        return stmt.with_changes(relative=dots, module=cst.parse_expression(module) if module else None)

    def leave_SimpleStatementLine(self, original: cst.SimpleStatementLine, updated: cst.SimpleStatementLine):
        if len(original.body) == len(updated.body) or len(original.body) != 1:
            return updated
        return cst.FlattenSentinel([
            updated.with_changes(
                body=(statement,),
                leading_lines=updated.leading_lines if index == 0 else (),
                trailing_whitespace=updated.trailing_whitespace if index == len(updated.body) - 1 else cst.TrailingWhitespace(),
            )
            for index, statement in enumerate(updated.body)
        ])


def rewrite(root: Path, source: str, destination: str, layout: Layout) -> engine.Change | None:
    if paths.is_excluded(source) or engine.is_locked(source) or source in KEEP:
        return None
    if source.startswith("scripts/ci/") and (
        PurePosixPath(source).name.startswith("check_") or "baseline" in PurePosixPath(source).name
    ):
        return None
    old = engine._read(root, source)
    if old is None:
        return None
    text = old
    if source.endswith(".py") and (layout.module_pattern.search(text) or source != destination):
        try:
            text = cst.parse_module(text).visit(RebaseImports(layout, source, destination)).code
        except Exception as error:
            raise RuntimeError(f"{source}: {error}") from error
    changes = [(start, end, layout.references(text[start:end])) for start, end in paths.live_spans(text, source)]
    for start, end, replacement in reversed(changes):
        text = text[:start] + replacement + text[end:]
    for before, after in RESOURCE_REFERENCES.get(source, {}).items():
        text = text.replace(before, after)
    if source == "src/mobe/shell/impl/cli/__init__.py":
        text += '''
__all__ = ["main"]


def __getattr__(name: str):
    if name != "main":
        raise AttributeError(name)
    from .runtime.entry import main

    return main
'''
    return engine.Change(source, old, text) if text != old else None


def execute(root: Path, action: str) -> dict:
    tracked = engine.tracked(root)
    layout = Layout(json.loads(MANIFEST.read_text(encoding="utf-8")), tracked)
    destinations = {path: layout.destination(path) for path in tracked}
    moves = [(old, new) for old, new in destinations.items() if old != new]
    if collisions := engine.collisions(root, moves):
        raise RuntimeError(f"destination collisions: {collisions}")
    changes = [change for old, new in destinations.items() if (change := rewrite(root, old, new, layout))]
    if action == "apply":
        engine.write_changes(root, changes)
        engine.do_moves(root, moves)
    return {"moves": moves, "rewrites": [change.relative for change in changes]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply"))
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    root = args.root or Path(subprocess.check_output(("git", "rev-parse", "--show-toplevel"), text=True).strip())
    print(json.dumps(execute(root.resolve(), args.action), indent=2))


if __name__ == "__main__":
    main()
