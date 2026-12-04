"""Face judgement at the border between the old five-domain tree and the new ``mobe.core`` tree.

Regression for two silent allowances of the step 0 gate:

- ``core_edge`` returned early for a PENDING target, so ``mobe.core.domain.pac.impl.x``
  could import ``mobe.daemon.impl.orgfs.state.layout`` silently, while the same import
  from an old identity module was a ``public-face-bypass``. Pending means "the design has
  not named its logical owner", not "its impl may be entered".
- The face-bypass check ran only for a source in the new tree, so an old daemon module
  could import ``mobe.core.domain.pac.impl.y`` (an implementation of the new tree)
  silently. An old module is never inside a new-tree logical module, so every such
  import is a bypass.

Old rules that must not change: an old public face, the kernel and the shared error
vocabulary stay allowed for a new-tree module, pending targets stay neutral for the M
rows, and an old module may still take a listed symbol from a new-tree face.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[5] / "scripts/ci/check_module_boundaries.py"
SPEC = importlib.util.spec_from_file_location("module_boundaries_pending_face", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = GATE
SPEC.loader.exec_module(GATE)

rules = GATE.rules
NEW = "src/mobe/core/domain/pac/impl/x.py"
OLD_PENDING = ("mobe.daemon.impl.a", "mobe.identity.impl.a", "mobe.biz.impl.a", "mobe.shell.impl.a")


def package_tree(target: str) -> dict[str, str]:
    """The package ``__init__`` files on the way to ``target`` and a module that defines ``X``."""

    parts = target.split(".")
    files = {"src/" + "/".join(parts) + ".py": "X = 1\n"}
    for index in range(2, len(parts)):
        files["src/" + "/".join(parts[:index]) + "/__init__.py"] = ""
    return files


def old_pending() -> tuple:
    return tuple(rules.Pending(path, True, "synthetic") for path in OLD_PENDING)


def new_pac_tree(interface: str = "__all__ = []\n") -> dict[str, str]:
    """The new tree down to ``core/domain/pac``, with an implementation module ``impl/y``.

    A package entry forwards the names its ``interface.py`` exports, as the checker's
    ``missing-export-provider`` rule requires.
    """

    files = {
        "src/mobe/core/interface.py": "__all__ = []\n",
        "src/mobe/core/domain/interface.py": "__all__ = []\n",
        "src/mobe/core/domain/pac/interface.py": interface,
        "src/mobe/core/domain/pac/impl/__init__.py": "",
        "src/mobe/core/domain/pac/impl/y.py": "Y = 1\n",
    }
    for package in ("mobe.core", "mobe.core.domain", "mobe.core.domain.pac"):
        folder = package.replace(".", "/")
        files[f"src/{folder}/__init__.py"] = f"from {package}.interface import __all__ as __all__\n"
    names = [line.split("=")[1].strip() for line in interface.splitlines() if line.startswith("__all__")]
    if names and names[0] != "[]":
        files["src/mobe/core/domain/pac/__init__.py"] = f"from mobe.core.domain.pac.interface import {names[0][2:-2]}, __all__ as __all__\n"
    return files


class PendingTargetFaceBypassTests(unittest.TestCase):
    def bypasses(self, files: dict[str, str]) -> list[str]:
        verdict = GATE.judge(files)
        return sorted(row["target"] for row in verdict["others"] if row["kind"] == "public-face-bypass")

    def test_new_half_of_a_logical_module_may_enter_its_old_implementation(self):
        target = "mobe.daemon.impl.pac.b"
        files = {NEW: f"from {target} import X\n", **package_tree(target)}
        self.assertEqual(self.bypasses(files), [])

    def test_owned_old_implementation_is_a_face_bypass(self):
        files = {NEW: "from mobe.daemon.impl.cells.model import X\n", **package_tree("mobe.daemon.impl.cells.model")}
        self.assertEqual(self.bypasses(files), ["mobe.daemon.impl.cells.model"])

    def test_pending_old_implementation_is_a_face_bypass_too(self):
        for target in ("mobe.daemon.impl.orgfs.state.layout", "mobe.daemon.impl.application.startup",
                       "mobe.daemon.impl.adapters.spec", "mobe.biz.impl.usage.quota"):
            with self.subTest(target=target):
                files = {NEW: f"from {target} import X\n", **package_tree(target)}
                self.assertEqual(self.bypasses(files), [target])

    def test_old_public_face_stays_allowed_for_a_new_tree_module(self):
        files = {NEW: "from mobe.daemon.interface import Thing\n"}
        self.assertEqual(self.bypasses(files), [])

    def test_kernel_and_shared_stay_allowed_for_a_new_tree_module(self):
        files = {NEW: "from mobe.kernel import Thing\nfrom mobe.error import codes\n",
                 "src/mobe/error/__init__.py": "", "src/mobe/error/codes.py": "X = 'x'\n"}
        self.assertEqual(self.bypasses(files), [])

    def test_pending_target_is_still_neutral_for_the_m_rules(self):
        """Pending stays neutral for M rows: importing a pending module is not an M violation by itself."""

        files = {NEW: "from mobe.daemon.impl.orgfs import Y\n", **package_tree("mobe.daemon.impl.orgfs")}
        self.assertEqual(GATE.judge(files, "M2/domain-edge-app")["hits"], [])


class OldSourceNewTreeTargetTests(unittest.TestCase):
    def kinds(self, files: dict[str, str]) -> list[str]:
        verdict = GATE.judge(files, pending=old_pending())
        return sorted(row["kind"] for row in verdict["others"])

    def test_old_module_may_not_reach_a_new_tree_implementation(self):
        for source in ("daemon", "identity", "biz"):
            for target in ("mobe.core.domain.pac.impl.y", "mobe.core.domain.pac.impl"):
                with self.subTest(source=source, target=target):
                    files = {**new_pac_tree(), f"src/mobe/{source}/impl/a.py": f"from {target} import Y\n"}
                    self.assertEqual(self.kinds(files), ["public-face-bypass"])

    def test_old_module_may_still_take_a_listed_symbol_of_a_new_tree_face(self):
        interface = "from mobe.core.domain.pac.impl.y import Y\n__all__ = ['Y']\n"
        for source in ("daemon", "identity", "biz", "shell"):
            with self.subTest(source=source):
                files = {**new_pac_tree(interface), f"src/mobe/{source}/impl/a.py": "from mobe.core.domain.pac import Y\n"}
                self.assertEqual(self.kinds(files), [])

    def test_half_moved_logical_module_may_stay_whole(self):
        """While a logical module is half moved, its old files may still import its new implementation."""

        for source in ("src/mobe/daemon/impl/pac/x.py", "src/mobe/biz/impl/routine/x.py", "src/mobe/biz/impl/workflow/x.py"):
            with self.subTest(source=source):
                files = {**new_pac_tree(), source: "from mobe.core.domain.pac.impl.y import Y\n"}
                self.assertEqual(self.kinds(files), [])

    def test_old_module_of_another_logical_module_may_not_reach_the_new_implementation(self):
        for source in ("src/mobe/daemon/impl/cells/x.py", "src/mobe/daemon/impl/orgfs/x.py"):
            with self.subTest(source=source):
                files = {**new_pac_tree(), source: "from mobe.core.domain.pac.impl.y import Y\n"}
                self.assertEqual(self.kinds(files), ["public-face-bypass"])


class FaceAboveSubmoduleTests(unittest.TestCase):
    """A face of the tree root or of a circle is not part of a sub-module and may not enter its implementation."""

    def test_circle_and_root_faces_may_not_enter_a_submodule_implementation(self):
        for face, entry in (("src/mobe/core/interface.py", "src/mobe/core/__init__.py"),
                            ("src/mobe/core/domain/interface.py", "src/mobe/core/domain/__init__.py")):
            with self.subTest(face=face):
                files = new_pac_tree()
                files[face] = "from mobe.core.domain.pac.impl.y import Y\n__all__ = ['Y']\n"
                files[entry] = f"from {face[4:-3].replace('/', '.')} import Y, __all__ as __all__\n"
                verdict = GATE.judge(files)
                self.assertEqual([row["kind"] for row in verdict["others"]], ["public-face-bypass"])

    def test_a_face_above_may_re_export_through_the_submodule_face(self):
        files = new_pac_tree("from mobe.core.domain.pac.impl.y import Y\n__all__ = ['Y']\n")
        files["src/mobe/core/domain/interface.py"] = "from mobe.core.domain.pac import Y\n__all__ = ['Y']\n"
        files["src/mobe/core/domain/__init__.py"] = "from mobe.core.domain.interface import Y, __all__ as __all__\n"
        self.assertEqual([row["kind"] for row in GATE.judge(files)["others"]], [])


if __name__ == "__main__":
    unittest.main()
