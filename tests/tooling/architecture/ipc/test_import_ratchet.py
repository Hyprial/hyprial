"""Synthetic positive/negative controls for the A-03 exact import ratchet.

Decision (2026-12-03, product rename): the gate maps a base ledger through
the rename's rules when that ledger is the last one written under the previous
name.  The tests at the end of this file cover that path with the repository's
real rule table, its growth ceiling over a mapped base, and the paired anchors.
``PRE_RENAME_REFS`` names the refs that may hold the last pre-rename ledger, in
the order they are tried: the first parent of a pull-request merge commit on a
shallow CI runner, the base branch on a full clone, and the merge parent of the
rename in history.  A ref whose ledger is not the anchored blob is passed over,
so the list stops matching by itself once the rename has reached the base
branch. The #163 replay is anchored to the ledger immediately before the CLI
move. The repository checks recover that ledger and exception manifest by
reversing only the reviewed consumer path change.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / "scripts/ci/check_import_ratchet.py"
SPEC = importlib.util.spec_from_file_location("import_ratchet", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = GATE
SPEC.loader.exec_module(GATE)

ROOT = Path(__file__).resolve().parents[4]
BASELINE = ROOT / "scripts/ci/import-ratchet-baseline.json"


class ImportRatchetTests(unittest.TestCase):
    def setUp(self):
        self._original_exception_digest = GATE.REVIEWED_EXCEPTION_DIGEST
        self.addCleanup(setattr, GATE, "REVIEWED_EXCEPTION_DIGEST", self._original_exception_digest)
        directory = tempfile.TemporaryDirectory(prefix="mobe-import-ratchet-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cli = self.write(
            "src/mobe/cli/commands/demo.py",
            """
            from __future__ import annotations

            from mobe.daemon import BusinessStore
            """,
        )
        self.write("src/mobe/core/app/thing.py", "class Thing:\n    pass\n")
        self.baseline = self.root / GATE.BASELINE_RELATIVE_PATH

    def write(self, path, source):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(source).lstrip())
        return target

    def kinds(self, report):
        return [row["kind"] for row in report["violations"]]

    def test_repository_baseline_matches(self):
        report = GATE.check(ROOT, BASELINE)
        self.assertEqual(report["status"], "PASS", report)
        self.assertGreater(report["cliEdges"], 0)

    def test_kernel_import_passes_current_and_exact_base(self):
        git = self._rename_git()
        git("init", "-q")
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        before = self.baseline.read_text().replace(
            '"symbol":"BusinessStore","count":1}\n',
            '"symbol":"BusinessStore","count":1},\n'
            '    {"path":"src/mobe/cli/commands/demo.py","module":"mobe.kernel",'
            '"symbol":"apply_private_umask","count":1}\n',
        )
        self.baseline.write_text(before)
        git("add", ".")
        git("commit", "-q", "-m", "base")
        base = git("rev-parse", "HEAD").stdout.strip()
        self.cli.write_text(
            self.cli.read_text()
            + "\ndef main():\n    from mobe.kernel import apply_private_umask, parse_duration\n"
            + "    from mobe.kernel import apply_private_umask as reset\n"
        )
        for base_ref in (None, base):
            with self.subTest(base_ref=base_ref):
                report = GATE.check(self.root, self.baseline, base_ref=base_ref)
                assert report["status"] == "PASS", report
        written = GATE.write_baseline(self.root, self.baseline)
        assert written["status"] == "PASS", written
        assert written["edges"] == written["occurrences"] == 2, written
        assert self.baseline.read_bytes() == before.encode()

    def test_new_core_import_fails_current_and_exact_base(self):
        git = self._rename_git()
        git("init", "-q")
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        git("add", ".")
        git("commit", "-q", "-m", "base")
        base = git("rev-parse", "HEAD").stdout.strip()
        source = self.cli.read_text()
        for statement, module in (
            ("import mobe.core as backend", "mobe.core"),
            ("from mobe import core", "mobe.core"),
            ("from mobe.core.app.thing import Thing", "mobe.core.app.thing"),
            ('from importlib import import_module\nimport_module("mobe.core.app")', "mobe.core.app"),
        ):
            with self.subTest(statement=statement):
                self.cli.write_text(source + "\n" + statement + "\n")
                current = GATE.check(self.root, self.baseline)
                assert self.kinds(current) == ["new-cli-backend-import"], current
                exact = GATE.check(self.root, self.baseline, base_ref=base)
                assert self.kinds(exact) == ["base-import-edge-growth", "new-cli-backend-import"], exact
                assert all(row["module"] == module for row in exact["violations"])
                refused = GATE.write_baseline(self.root, self.baseline)
                assert self.kinds(refused) == ["new-cli-backend-import"], refused

    def test_core_debt_keeps_its_existing_identity_and_count(self):
        git = self._rename_git()
        git("init", "-q")
        entry = {
            "rule": "public-face-bypass",
            "source": "mobe.cli.commands.demo",
            "forbidden": "mobe.core.app.thing:Thing [from]",
            "target": "mobe.core.app.thing",
            "witness": [],
            "reason": "synthetic boundary debt",
            "count": 1,
        }
        m1 = {
            "rule": "M1/client-core",
            "source": entry["source"],
            "forbidden": "app",
            "target": "mobe.core.app.thing",
            "witness": [],
            "reason": "synthetic boundary debt",
        }
        ledger = self.write(GATE.BOUNDARY_LEDGER_PATH, json.dumps({"version": 1, "entries": [m1, entry]}))
        source = self.cli.read_text() + "\nfrom mobe.core.app.thing import Thing\n"
        self.cli.write_text(source)
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        git("add", ".")
        git("commit", "-q", "-m", "base")
        base = git("rev-parse", "HEAD").stdout.strip()
        for base_ref in (None, base):
            report = GATE.check(self.root, self.baseline, base_ref=base_ref)
            assert report["status"] == "PASS", report

        added = {**entry, "forbidden": "mobe.core.app.thing:NewThing [from]"}
        self.cli.write_text(source + "from mobe.core.app.thing import NewThing\n")
        report = GATE.check(self.root, self.baseline)
        assert self.kinds(report) == ["new-cli-backend-import"], report
        ledger.write_text(json.dumps({"version": 1, "entries": [m1, entry, added]}))
        report = GATE.check(self.root, self.baseline, base_ref=base)
        assert self.kinds(report) == ["base-import-edge-growth"], report
        assert report["violations"][0]["symbol"] == "NewThing", report

        ledger.write_text(json.dumps({"version": 1, "entries": [m1, entry]}))
        self.cli.write_text(source + "from mobe.core.app.thing import Thing as Alias\n")
        report = GATE.check(self.root, self.baseline, base_ref=base)
        assert self.kinds(report) == ["base-import-edge-growth", "cli-backend-import-grew"], report
        assert all(row["count"] == 2 for row in report["violations"]), report

    def test_new_edge_grows_and_shrink_requires_a_ledger_update(self):
        first = GATE.write_baseline(self.root, self.baseline)
        self.assertEqual(first["status"], "PASS", first)
        self.assertEqual(GATE.check(self.root, self.baseline)["status"], "PASS")

        self.cli.write_text(
            self.cli.read_text()
            + "\nfrom mobe.identity import UserStore\n"
        )
        grown = GATE.check(self.root, self.baseline)
        self.assertIn("new-cli-backend-import", self.kinds(grown))
        refused = GATE.write_baseline(self.root, self.baseline)
        self.assertEqual(refused["status"], "FAIL", refused)

        self.cli.write_text("from __future__ import annotations\n")
        stale = GATE.check(self.root, self.baseline)
        self.assertIn("stale-baseline-entry", self.kinds(stale))
        shrink = GATE.write_baseline(self.root, self.baseline)
        self.assertEqual(shrink["status"], "PASS", shrink)
        self.assertEqual(GATE.check(self.root, self.baseline)["status"], "PASS")

    def test_alias_function_import_and_literal_dynamic_import_are_recorded(self):
        self.cli.write_text(
            textwrap.dedent(
                """
                from __future__ import annotations

                import importlib

                def load():
                    from mobe.identity import AgentStore as Store
                    return Store, importlib.import_module("mobe.biz.routines")
                """
            ).lstrip()
        )
        GATE.write_baseline(self.root, self.baseline)
        document = json.loads(self.baseline.read_text())
        edges = {(row["path"], row["module"], row["symbol"]) for row in document["edges"]}
        self.assertIn(
            ("src/mobe/cli/commands/demo.py", "mobe.identity", "AgentStore"),
            edges,
        )
        self.assertIn(
            ("src/mobe/cli/commands/demo.py", "mobe.biz.routines", None),
            edges,
        )

    def test_backend_importing_the_cli_is_refused(self):
        GATE.write_baseline(self.root, self.baseline)
        self.write(
            "src/mobe/core/app/reverse.py",
            "from mobe.cli.commands.common.root import app\n",
        )
        report = GATE.check(self.root, self.baseline)
        self.assertIn("reverse-backend-import", self.kinds(report), report)
        refused = GATE.write_baseline(self.root, self.baseline)
        self.assertEqual(refused["status"], "FAIL", refused)

    def test_increasing_a_count_is_not_a_shrink(self):
        GATE.write_baseline(self.root, self.baseline)
        self.cli.write_text(
            "from mobe.daemon import BusinessStore\nfrom mobe.daemon import BusinessStore\n"
        )
        report = GATE.check(self.root, self.baseline)
        self.assertIn("cli-backend-import-grew", self.kinds(report), report)

    def test_shell_reexport_and_internal_impl_are_not_laundered(self):
        GATE.write_baseline(self.root, self.baseline)
        self.write(
            "src/mobe/core/app/helpers.py",
            "from mobe.identity import UserStore as Store\n",
        )
        self.cli.write_text(
            "from mobe.core.app.helpers import Store\n"
        )
        report = GATE.check(self.root, self.baseline)
        self.assertIn("cli-reexport-bypass", self.kinds(report), report)
        self.assertEqual(GATE.write_baseline(self.root, self.baseline)["status"], "FAIL")

        self.cli.write_text(
            "from mobe.identity.impl.registry import UserStore\n"
        )
        report = GATE.check(self.root, self.baseline)
        self.assertIn("new-cli-backend-import", self.kinds(report), report)

    def test_builtin_and_relative_dynamic_imports_are_recorded(self):
        self.cli.write_text(
            textwrap.dedent(
                """
                import importlib

                __import__("mobe.daemon")
                importlib.import_module(".impl", package="mobe.identity")
                """
            ).lstrip()
        )
        GATE.write_baseline(self.root, self.baseline)
        document = json.loads(self.baseline.read_text())
        edges = {(row["module"], row["symbol"]) for row in document["edges"]}
        self.assertIn(("mobe.daemon", None), edges)
        self.assertIn(("mobe.identity.impl", None), edges)

        self.cli.write_text(
            "import importlib\nname = 'mobe.daemon'\nimportlib.import_module(name)\n"
        )
        report = GATE.check(self.root, self.baseline)
        self.assertIn("unresolved-dynamic-import", self.kinds(report), report)
        self.assertEqual(GATE.write_baseline(self.root, self.baseline)["status"], "FAIL")

    def test_run_path_resolves_only_a_literal_python_sibling(self):
        source = (
            'import runpy\nfrom pathlib import Path\n'
            'runpy.run_path(str(Path(__file__).with_name("helper.py")))\n'
        )
        path = "src/mobe/kernel/source.py"
        self.write(path, source)
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        imports, unresolved = GATE._scan_imports(path, ast.parse(source))
        assert ("mobe.kernel.helper", None, "dynamic") in imports
        assert not unresolved

        for replacement in ('filename', '"../cli/helper.py"', '"/tmp/helper.py"'):
            with self.subTest(replacement=replacement):
                self.write(path, source.replace('"helper.py"', replacement))
                report = GATE.check(self.root, self.baseline)
                assert self.kinds(report) == ["unresolved-dynamic-import"], report

        self.write(path, source.replace('runpy.run_path', 'Path = make_path()\nrunpy.run_path'))
        report = GATE.check(self.root, self.baseline)
        assert self.kinds(report) == ["unresolved-dynamic-import"], report

    def test_only_reviewed_facade_paths_accept_lazy_imports(self):
        source = """
            _EXPORTS = {"Thing": ("mobe.core.app.implementation", "Thing")}

            def __getattr__(name):
                module, symbol = _EXPORTS[name]
                from importlib import import_module
                return getattr(import_module(module), symbol)
            """
        self.write("src/mobe/core/app/__init__.py", source)
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"

        path = "src/mobe/core/app/unreviewed/__init__.py"
        self.write(path, source)
        report = GATE.check(self.root, self.baseline)
        assert report["violations"] == [
            {"kind": "unresolved-dynamic-import", "path": path, "target": "<non-literal>"}
        ]

    def _write_exceptions(self, entries: list[dict[str, object]]) -> Path:
        path = self.root / GATE.EXCEPTIONS_RELATIVE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "policy": "synthetic exact exception manifest",
                    "entries": entries,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        GATE.REVIEWED_EXCEPTION_DIGEST = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    def _exception(self, symbol: str, count: int = 1) -> dict[str, object]:
        return {
            "path": "src/mobe/cli/commands/demo.py",
            "module": "mobe.identity",
            "symbol": symbol,
            "count": count,
            "category": "protocol",
            "condition": "synthetic exact review condition",
        }

    def test_exception_manifest_is_exact_and_digest_anchored(self):
        GATE.write_baseline(self.root, self.baseline)
        self.cli.write_text(
            "from mobe.daemon import BusinessStore\n"
            "from mobe.identity import UserStore\n"
        )
        self._write_exceptions([self._exception("UserStore")])
        self.assertEqual(GATE.check(self.root, self.baseline)["status"], "PASS")

        self.cli.write_text(
            self.cli.read_text() + "from mobe.biz import RoutineStore\n"
        )
        extra = GATE.check(self.root, self.baseline)
        self.assertIn("new-cli-backend-import", self.kinds(extra), extra)

        self._write_exceptions([self._exception("UserStore", count=2)])
        mismatch = GATE.check(self.root, self.baseline)
        self.assertIn("exception-count-mismatch", self.kinds(mismatch), mismatch)

        self.cli.write_text("from mobe.daemon import BusinessStore\n")
        self._write_exceptions([
            {
                "path": "src/mobe/cli/commands/demo.py",
                "module": "mobe.daemon",
                "symbol": "BusinessStore",
                "count": 1,
                "category": "protocol",
                "condition": "synthetic exact review condition",
            }
        ])
        overlap = GATE.check(self.root, self.baseline)
        self.assertIn("exception-overlaps-baseline", self.kinds(overlap), overlap)

        self._write_exceptions([self._exception("MissingStore")])
        unused = GATE.check(self.root, self.baseline)
        self.assertIn("exception-unused", self.kinds(unused), unused)

        self._write_exceptions([self._exception("UserStore")])
        path = self.root / GATE.EXCEPTIONS_RELATIVE_PATH
        path.write_text(path.read_text() + "\n", encoding="utf-8")
        digest = GATE.check(self.root, self.baseline)
        self.assertIn("exception-digest-mismatch", self.kinds(digest), digest)

    def test_cli_input_output_exception_remains_exact(self):
        GATE.write_baseline(self.root, self.baseline)
        self.cli.write_text(
            "from mobe.daemon import BusinessStore\n"
            "from mobe.biz import template_text\n"
        )
        entry = {
            "path": "src/mobe/cli/commands/demo.py",
            "module": "mobe.biz",
            "symbol": "template_text",
            "count": 1,
            "category": "cli-input-output",
            "condition": "synthetic packaged template display only",
        }
        self._write_exceptions([entry])
        self.assertEqual(GATE.check(self.root, self.baseline)["status"], "PASS")

        self.cli.write_text(self.cli.read_text() + "from mobe.biz import render_template\n")
        self.assertIn("new-cli-backend-import", self.kinds(GATE.check(self.root, self.baseline)))
        self.cli.write_text(self.cli.read_text() + "from mobe.biz import template_text\n")
        self.assertIn("exception-count-mismatch", self.kinds(GATE.check(self.root, self.baseline)))

        self.cli.write_text("from mobe.daemon import BusinessStore\nfrom mobe.biz import template_text\n")
        entry["path"] = "src/mobe/cli/commands/other.py"
        self._write_exceptions([entry])
        self.assertIn("exception-unused", self.kinds(GATE.check(self.root, self.baseline)))
        self.assertIn("new-cli-backend-import", self.kinds(GATE.check(self.root, self.baseline)))

        entry["path"] = "src/mobe/cli/commands/demo.py"
        path = self._write_exceptions([entry])
        document = json.loads(path.read_text())
        document["entries"].append({**entry, "symbol": "render_template"})
        path.write_text(json.dumps(document) + "\n")
        self.assertIn("exception-digest-mismatch", self.kinds(GATE.check(self.root, self.baseline)))

    def test_base_growth_still_fails_with_an_exact_exception(self):
        def git(*args):
            return subprocess.run(
                ["git", "-C", str(self.root), *args],
                capture_output=True,
                text=True,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "ratchet",
                    "GIT_AUTHOR_EMAIL": "ratchet@example.invalid",
                    "GIT_COMMITTER_NAME": "ratchet",
                    "GIT_COMMITTER_EMAIL": "ratchet@example.invalid",
                },
            )

        git("init", "-q")
        GATE.write_baseline(self.root, self.baseline)
        git("add", ".")
        git("commit", "-q", "-m", "base")

        self.cli.write_text(
            "from mobe.daemon import BusinessStore\n"
            "from mobe.identity import UserStore\n"
        )
        self._write_exceptions([self._exception("UserStore")])
        covered = GATE.check(self.root, self.baseline, base_ref="HEAD")
        self.assertEqual(covered["status"], "PASS", covered)

        self.cli.write_text(
            self.cli.read_text() + "from mobe.biz import RoutineStore\n"
        )
        grown = GATE.check(self.root, self.baseline, base_ref="HEAD")
        self.assertIn("base-import-edge-growth", self.kinds(grown), grown)

    def test_exception_manifest_rejects_an_unknown_category(self):
        GATE.write_baseline(self.root, self.baseline)
        self._write_exceptions([self._exception("UserStore")])
        path = self.root / GATE.EXCEPTIONS_RELATIVE_PATH
        document = json.loads(path.read_text())
        document["entries"][0]["category"] = "wildcard"
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")
        GATE.REVIEWED_EXCEPTION_DIGEST = hashlib.sha256(path.read_bytes()).hexdigest()
        report = GATE.check(self.root, self.baseline)
        self.assertIn("invalid-exceptions", self.kinds(report), report)

    def test_base_ref_is_the_growth_ceiling_and_missing_base_fails_closed(self):
        def git(*args):
            return subprocess.run(
                ["git", "-C", str(self.root), *args],
                capture_output=True,
                text=True,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "ratchet",
                    "GIT_AUTHOR_EMAIL": "ratchet@example.invalid",
                    "GIT_COMMITTER_NAME": "ratchet",
                    "GIT_COMMITTER_EMAIL": "ratchet@example.invalid",
                },
            )

        git("init", "-q")
        GATE.write_baseline(self.root, self.baseline)
        git("add", ".")
        git("commit", "-q", "-m", "base")

        self.cli.write_text(
            "from mobe.daemon import BusinessStore\nfrom mobe.identity import UserStore\n"
        )
        report = GATE.check(self.root, self.baseline, base_ref="HEAD")
        self.assertIn("base-import-edge-growth", self.kinds(report), report)

        missing = GATE.check(self.root, self.baseline, base_ref="no-such-base")
        self.assertIn("missing-base-ledger", self.kinds(missing), missing)

    def test_two_hop_shell_reexport_is_still_a_backend_edge(self):
        self.write(
            "src/mobe/core/app/helpers/a.py",
            "from mobe.daemon import BusinessStore as Thing\n",
        )
        self.write(
            "src/mobe/cli/helpers/b.py",
            "from mobe.core.app.helpers.a import Thing\n",
        )
        self.cli.write_text("from mobe.cli.helpers.b import Thing\n")
        current, _reverse, reexported, unresolved, _direct = GATE.scan(self.root)
        assert not unresolved
        edge = GATE.Edge(
            "src/mobe/cli/commands/demo.py",
            "mobe.daemon",
            "BusinessStore",
        )
        assert current[edge] == 1
        assert edge in reexported

    def _rename_git(self):
        def git(*args):
            return subprocess.run(
                ["git", "-C", str(self.root), *args],
                capture_output=True,
                text=True,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "ratchet",
                    "GIT_AUTHOR_EMAIL": "ratchet@example.invalid",
                    "GIT_COMMITTER_NAME": "ratchet",
                    "GIT_COMMITTER_EMAIL": "ratchet@example.invalid",
                },
            )

        return git

    def _copy_rename_rules(self) -> Path:
        """The repository's real rule table, at the path the gate loads it from."""

        target = self.root / GATE.RENAME_RULES_RELATIVE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / GATE.RENAME_RULES_RELATIVE_PATH, target)
        return target

    def _pre_rename_repository(self) -> tuple[bytes, Path]:
        """A renamed tree whose committed base ledger is spelled under the previous name.

        The gate writes the current ledger for the renamed tree.  The base
        ledger is that text with the two package tokens spelled under the
        previous name, committed as the base.  This control is about the
        gate's behaviour around the mapping; that the rules map the real
        ledger byte for byte is the repository-level test below.
        """

        git = self._rename_git()
        git("init", "-q")
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        current = self.baseline.read_text()
        assert '"path":"src/mobe/cli/commands/demo.py"' in current
        assert '"module":"mobe.daemon","symbol":"BusinessStore","count":1' in current
        previous = "hyp" + "rial"
        pre_rename_ledger = current.replace("mobe", previous).encode("utf-8")
        assert pre_rename_ledger != current.encode("utf-8")
        self.baseline.write_bytes(pre_rename_ledger)
        git("add", ".")
        git("commit", "-q", "-m", "pre-rename")
        self.baseline.write_text(current)
        rules = self._copy_rename_rules()
        self._anchor_pre_rename_ledger(pre_rename_ledger)
        return pre_rename_ledger, rules

    def _anchor_pre_rename_ledger(self, pre_rename_ledger: bytes) -> None:
        original = GATE.PRE_RENAME_BASE_LEDGER_SHA256
        self.addCleanup(setattr, GATE, "PRE_RENAME_BASE_LEDGER_SHA256", original)
        GATE.PRE_RENAME_BASE_LEDGER_SHA256 = hashlib.sha256(pre_rename_ledger).hexdigest()

    def test_a_pre_rename_base_ledger_is_mapped_through_the_rename_rules(self):
        """Decision (2026-12-03, product rename): the base ledger is read under the new name.

        The gate maps a base ledger through ``scripts/rename/impl/rules.py``
        and only when the blob is anchored as the last pre-rename ledger.  The
        control uses the repository's real rule table on a ledger whose paths
        carry the previous package name; without the anchor the same text is
        returned as it is and the renamed tree reads as growth.
        """

        pre_rename_ledger, rules = self._pre_rename_repository()
        anchored = GATE.PRE_RENAME_BASE_LEDGER_SHA256
        GATE.PRE_RENAME_BASE_LEDGER_SHA256 = "0" * 64

        assert GATE._base_ledger_text(pre_rename_ledger, self.root) == (
            pre_rename_ledger.decode("utf-8"), False
        )
        unanchored = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert sorted(self.kinds(unanchored)) == [
            "base-import-edge-growth",
            "ledger-growth",
        ], unanchored

        GATE.PRE_RENAME_BASE_LEDGER_SHA256 = anchored
        text, mapped = GATE._base_ledger_text(pre_rename_ledger, self.root)
        assert mapped is True
        assert text == self.baseline.read_text()
        base, _projected = GATE.load_git_baseline(self.root, "HEAD")
        assert base == GATE.load_baseline(self.baseline)
        self.cli.write_text(self.cli.read_text() + "\nfrom mobe import kernel\n")
        report = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert report["status"] == "PASS", report

        rules.unlink()
        missing = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert self.kinds(missing) == ["missing-base-ledger"], missing

    def test_core_layout_replays_only_the_anchored_base_and_keeps_its_ceiling(self):
        git = self._rename_git()
        git("init", "-q")
        assert GATE.write_baseline(self.root, self.baseline)["status"] == "PASS"
        current = self.baseline.read_bytes()
        assert b'"path":"src/mobe/cli/commands/demo.py"' in current
        previous = current.replace(b'"path":"src/mobe/cli/', b'"path":"src/mobe/shell/impl/cli/')
        self.baseline.write_bytes(previous)
        git("add", ".")
        git("commit", "-q", "-m", "before core layout")
        self.baseline.write_bytes(current)

        self.addCleanup(
            setattr, GATE, "PRE_LAYOUT_BASE_LEDGER_SHA256", GATE.PRE_LAYOUT_BASE_LEDGER_SHA256
        )
        GATE.PRE_LAYOUT_BASE_LEDGER_SHA256 = "0" * 64
        report = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert self.kinds(report) == ["base-import-edge-growth", "ledger-growth"], report

        GATE.PRE_LAYOUT_BASE_LEDGER_SHA256 = hashlib.sha256(previous).hexdigest()
        self.cli.write_text(self.cli.read_text() + "\nimport mobe.kernel\n")
        report = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert report["status"] == "PASS", report

        self.cli.write_text(
            self.cli.read_text()
            + "\nfrom mobe.daemon import BusinessStore\n"
            + "from mobe.daemon import NewStore\n"
            + "from mobe.core.app.thing import Thing\n"
        )
        report = GATE.check(self.root, self.baseline, base_ref="HEAD")
        assert report["status"] == "FAIL", report
        assert [(row["kind"], row["symbol"], row["count"]) for row in report["violations"]] == [
            ("base-import-edge-growth", "BusinessStore", 2),
            ("base-import-edge-growth", "NewStore", 1),
            ("base-import-edge-growth", "Thing", 1),
            ("new-cli-backend-import", "Thing", 1),
            ("cli-backend-import-grew", "BusinessStore", 2),
            ("new-cli-backend-import", "NewStore", 1),
        ]

    def test_growth_over_a_mapped_base_ledger_still_fails(self):
        """The mapping renames the base; it does not loosen the ceiling."""

        self._pre_rename_repository()
        base, _projected = GATE.load_git_baseline(self.root, "HEAD")
        ledger = GATE.load_baseline(self.baseline)
        assert base == ledger and len(base) == 1
        assert GATE._base_growth(ledger, ledger, base) == []

        edge, count = next(iter(base.items()))
        grown = {edge: count + 1}
        kinds = [row["kind"] for row in GATE._base_growth(grown, grown, base)]
        assert sorted(kinds) == ["base-import-edge-growth", "ledger-growth"], kinds

        new_edge = GATE.Edge(
            "src/mobe/cli/commands/other.py", "mobe.daemon", "Thing"
        )
        kinds = [row["kind"] for row in GATE._base_growth({**ledger, new_edge: 1}, ledger, base)]
        assert kinds == ["base-import-edge-growth"], kinds
        kinds = [row["kind"] for row in GATE._base_growth(ledger, {**ledger, new_edge: 1}, base)]
        assert kinds == ["ledger-growth"], kinds


PRE_LAYOUT_EXCEPTION_DIGEST = "de8395c3ed027678b98a52bd08ba250290f4c161c16da2c3405c8ff8ef17d937"
RENAME_MERGE_PARENT = "0ca475467e"
PRE_RENAME_REFS = ("HEAD^1", "origin/dev", RENAME_MERGE_PARENT)


def _pre_rename_blob(refs: tuple[str, ...]) -> bytes | None:
    """The anchored pre-rename ledger blob from the first ref that holds it, or None."""

    for ref in refs:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{GATE.BASELINE_RELATIVE_PATH}"],
            capture_output=True,
            check=False,
        )
        if (
            result.returncode == 0
            and hashlib.sha256(result.stdout).hexdigest() == GATE.PRE_RENAME_BASE_LEDGER_SHA256
        ):
            return result.stdout
    return None


def test_the_repository_replays_the_reviewed_cli_paths_byte_for_byte() -> None:
    """Verify the old anchors through the package rename and the #163 CLI move."""

    layout = json.loads((ROOT / "scripts/rename/core_layout.json").read_bytes())
    old_module = GATE.PRE_LAYOUT_CLI_ROOT.removeprefix("src/").replace("/", ".")
    new_module = layout[old_module]
    assert "src/" + new_module.replace(".", "/") == GATE.CLI_ROOT

    exceptions = (ROOT / GATE.EXCEPTIONS_RELATIVE_PATH).read_bytes()
    ledger = (ROOT / GATE.BASELINE_RELATIVE_PATH).read_bytes()
    old_path = (GATE.PRE_LAYOUT_CLI_ROOT + "/").encode()
    new_path = (GATE.CLI_ROOT + "/").encode()
    pre_layout_exceptions = exceptions.replace(b'"path": "' + new_path, b'"path": "' + old_path)
    pre_layout_ledger = ledger.replace(b'"path":"' + new_path, b'"path":"' + old_path)
    assert hashlib.sha256(exceptions).hexdigest() == GATE.REVIEWED_EXCEPTION_DIGEST
    assert hashlib.sha256(pre_layout_exceptions).hexdigest() == PRE_LAYOUT_EXCEPTION_DIGEST
    assert hashlib.sha256(pre_layout_ledger).hexdigest() == GATE.PRE_LAYOUT_BASE_LEDGER_SHA256
    assert GATE.PRE_RENAME_EXCEPTION_DIGEST != PRE_LAYOUT_EXCEPTION_DIGEST
    assert GATE.PRE_RENAME_BASE_LEDGER_SHA256 != GATE.PRE_LAYOUT_BASE_LEDGER_SHA256

    rules = GATE._rename_rules(ROOT)
    for raw, relative in (
        (ledger, GATE.BASELINE_RELATIVE_PATH),
        (exceptions, GATE.EXCEPTIONS_RELATIVE_PATH),
    ):
        again, replaced = rules.apply_rules(raw.decode("utf-8"), relative=relative)
        assert (replaced, again.encode("utf-8")) == (0, raw)

    pre_rename = _pre_rename_blob(PRE_RENAME_REFS)
    if pre_rename is None:
        report = GATE.check(ROOT, ROOT / GATE.BASELINE_RELATIVE_PATH, base_ref="no-such-base")
        assert [row["kind"] for row in report["violations"]] == ["missing-base-ledger"]
        return
    text, mapped = GATE._base_ledger_text(pre_rename, ROOT)
    assert mapped is True
    assert text.encode("utf-8") == pre_layout_ledger
