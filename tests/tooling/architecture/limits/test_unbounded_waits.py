"""Executable contract for the unbounded blocking-call CI gate."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch


SCRIPT = Path(__file__).resolve().parents[4] / "scripts/ci/check_unbounded_waits.py"
SPEC = importlib.util.spec_from_file_location("unbounded_waits", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)

ENGINE = "src/mobe/core/engine/backends/_reference_engine.py"
POOLS = "src/mobe/core/engine/backends/_reference_pools.py"
EFFECTS = "src/mobe/core/engine/effects.py"

ENGINE_SURFACE = [
    ("ask", "reply.done.wait(max(0.0, float(timeout)))"),
    ("stop", "record.confirmed.wait(max(0.0, float(timeout)))"),
    ("drain", "target.confirmed.wait(max(0.0, deadline - time.monotonic()))"),
    ("shutdown", "r.confirmed.wait(max(0.0, deadline - time.monotonic()))"),
    ("shutdown", "r.confirmed.wait(max(0.0, deadline - time.monotonic()))"),
    ("shutdown", "thread.join(max(0.0, deadline - time.monotonic()))"),
    ("_next_action", "cell.cv.wait(wait)"),
    ("_next_action", "cell.cv.wait()"),
    ("_next_timer", "self._timer_cv.wait(self._heap[0][0] - now if self._heap else None)"),
]
POOLS_SURFACE = [
    ("reap_started", "thread.join(max(0.0, deadline - time.monotonic()))"),
    ("_work", "self.work_cv.wait()"),
    ("_due_or_wait", "self.courier_cv.wait(None if wake is None else max(0.0, wake - now))"),
]
EFFECTS_SURFACE = [
    ("__init__", "thread.join(max(0.0, deadline - time.monotonic()))"),
    ("_take_request", "self._condition.wait()"),
    ("_deliver", "receipt.wait(self._retry)"),
    ("close", "thread.join(max(0.0, deadline - time.monotonic()))"),
]
IDLE_WAITS = {
    ENGINE: [("_next_action", "cell.cv.wait()")],
    POOLS: [("_work", "self.work_cv.wait()")],
    EFFECTS: [("_take_request", "self._condition.wait()")],
}


def _wait_join_surface(text: str) -> list[tuple[str, str]]:
    """Every wait/join call as (enclosing function, exact call), by line."""

    rows = []
    for func in ast.walk(ast.parse(text)):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(func):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"wait", "join"}
            ):
                rows.append((node.lineno, func.name, ast.unparse(node)))
    return [(name, call) for _, name, call in sorted(rows)]


class UnboundedWaitGateTests(unittest.TestCase):
    def tree(self) -> Path:
        directory = tempfile.TemporaryDirectory(prefix="mobe-unbounded-waits-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        for relative in GATE.SCAN_ROOTS:
            (root / relative).mkdir(parents=True)
        return root

    def source(self, root: Path, body: str, name: str = "probe.py") -> Path:
        path = root / GATE.SCAN_ROOTS[0] / name
        path.write_text(body, encoding="utf-8")
        return path

    def baseline(self, root: Path, entries: list[dict[str, object]]) -> Path:
        path = root / GATE.BASELINE_RELATIVE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": GATE.BASELINE_VERSION, "entries": entries}, indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    @staticmethod
    def entry(row: dict[str, object]) -> dict[str, object]:
        return {
            "path": row["path"],
            "line": row["line"],
            "method": row["method"],
            "call": row["call"],
            "reason": "existing debt recorded when the gate was introduced",
        }

    def test_flags_unbounded_blocking_calls(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
def blocked(event, queue, future, thread, lock, condition):
    event.wait()
    queue.get()
    future.result()
    thread.join()
    lock.acquire()
    condition.wait()
    queue.get(block=True)
    queue.get(True)
""",
        )
        report = GATE.scan(root)
        self.assertEqual(
            [row["method"] for row in report["violations"]],
            ["wait", "get", "result", "join", "acquire", "wait", "get", "get"],
            report,
        )
        self.assertEqual(report["status"], "FAIL")

    def test_flags_new_waits_in_the_moved_source_tree(self) -> None:
        root = self.tree()
        paths = [
            f"src/mobe/core/{layer}/probe.py"
            for layer in ("app", "domain", "edge", "engine", "runtime")
        ] + ["src/mobe/kernel/impl/sealed_envelope/probe.py"]
        for relative in paths:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("def blocked(event):\n    event.wait()\n", encoding="utf-8")

        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual([row["path"] for row in report["violations"]], sorted(paths))
        self.assertTrue(all(row["call"] == "event.wait()" for row in report["violations"]))
        self.assertEqual(report["summary"]["errors"], 0)

    def test_checked_in_baseline_matches_every_moved_call(self) -> None:
        root = SCRIPT.parents[2]
        baseline = GATE.load_baseline(root / GATE.BASELINE_RELATIVE_PATH)
        report = GATE.scan(root)

        self.assertGreater(len(baseline), 0)
        self.assertEqual(report["staleBaseline"], [])
        self.assertEqual(report["summary"]["grandfathered"], len(baseline))
        self.assertEqual(report["summary"]["errors"], 0)

    def test_bounded_or_nonblocking_calls_pass(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
def bounded(event, queue, future, thread, lock, condition, timeout):
    event.wait(timeout)
    queue.get(timeout=timeout)
    queue.get(block=False)
    queue.get(False)
    queue.get(True, timeout)
    future.result(timeout=timeout)
    thread.join(timeout=timeout)
    lock.acquire(timeout=timeout)
    lock.acquire(blocking=False)
    condition.wait(timeout=timeout)
""",
        )
        report = GATE.scan(root)
        self.assertEqual(report["status"], "PASS", report)

    def test_resolves_bounded_lock_receivers_and_timeouts(self) -> None:
        root = self.tree()
        path = root / "src/mobe/core/edge/api/request_http/probe.py"
        path.parent.mkdir(parents=True)
        path.write_text(
            """\
from mobe.kernel import ProcessFileLock as FileLock
from .config import RuntimeLock as ListenerLock

def login(home):
    from mobe.identity import IdentityTransactionLock as Transaction
    Transaction.acquire(home)

def lock_file(path):
    lock = FileLock(path)
    lock.acquire(0.0)
    lock.acquire(2.5)
    lock.acquire(timeout=0.0)

class Server:
    def __init__(self, directory):
        self.listener_lock = ListenerLock(directory)

    def start(self):
        self.listener_lock.acquire()
""",
            encoding="utf-8",
        )

        report = GATE.scan(root)

        self.assertEqual(report["status"], "PASS", report)

    def test_recognized_lock_apis_pass_bounded_arguments_to_the_file_lock(self) -> None:
        from mobe.core.edge.api.request_http.config import RuntimeLock
        from mobe.identity import IdentityTransactionLock
        from mobe.kernel import ProcessFileLock

        root = self.tree()
        with (
            patch(f"{ProcessFileLock.__module__}.FileLock") as file_lock,
            patch(f"{IdentityTransactionLock.__module__}.harden_private_path"),
        ):
            IdentityTransactionLock.acquire(root).close()
            direct = ProcessFileLock(root / "direct.lock")
            direct.acquire(0.0)
            direct.release()
            direct.acquire(2.5)
            direct.release()
            listener = RuntimeLock(root)
            listener.acquire()
            listener.release()

        self.assertEqual(
            file_lock.return_value.acquire.call_args_list,
            [
                call(timeout=15.0, poll_interval=0.05, blocking=True),
                call(timeout=0.0, poll_interval=0.05, blocking=False),
                call(timeout=2.5, poll_interval=0.05, blocking=True),
                call(timeout=0.0, poll_interval=0.05, blocking=False),
            ],
        )

    def test_acquire_does_not_exempt_unknown_receivers_or_unbounded_arguments(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
from mobe.kernel import ProcessFileLock
from mobe.identity import IdentityTransactionLock
from mobe.core.edge.api.request_http.config import RuntimeLock

def blocked(path, unknown):
    from mobe.identity import IdentityTransactionLock as Transaction
    lock = ProcessFileLock(path)
    lock.acquire()
    lock.acquire(None)
    lock.acquire(-1)
    lock.acquire(timeout=None)
    lock.acquire(timeout=-1)
    Transaction.acquire(path, timeout=None)
    Transaction.acquire(path, timeout=-1)
    unknown.acquire()
    unknown.acquire(0.0)
    unknown.acquire(True, 2.5)
    unknown.acquire(timeout=2.5)

def reassigned(path, unknown):
    lock = ProcessFileLock(path)
    lock = unknown
    lock.acquire(0.0)

def shadowed(path, IdentityTransactionLock):
    IdentityTransactionLock.acquire(path)

def unrelated(path):
    from other import IdentityTransactionLock
    IdentityTransactionLock.acquire(path)

class Server:
    def __init__(self, directory):
        self.lock = RuntimeLock(directory)

    def replace(self, unknown):
        self.lock = unknown

    def start(self):
        self.lock.acquire()
""",
        )

        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual(
            [row["call"] for row in report["violations"]],
            [
                "lock.acquire()",
                "lock.acquire(None)",
                "lock.acquire(-1)",
                "lock.acquire(timeout=None)",
                "lock.acquire(timeout=-1)",
                "Transaction.acquire(path, timeout=None)",
                "Transaction.acquire(path, timeout=-1)",
                "unknown.acquire()",
                "unknown.acquire(0.0)",
                "lock.acquire(0.0)",
                "IdentityTransactionLock.acquire(path)",
                "IdentityTransactionLock.acquire(path)",
                "self.lock.acquire()",
            ],
        )

    def test_runtime_lock_attribute_with_dynamic_assignment_stays_unresolved(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
from mobe.core.edge.api.request_http.config import RuntimeLock

class Server:
    def __init__(self, directory):
        self.lock = RuntimeLock(directory)

    def replace(self, name, other):
        setattr(self, name, other)

    def start(self):
        self.lock.acquire()
""",
        )

        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual([row["call"] for row in report["violations"]], ["self.lock.acquire()"])

    def test_notified_condition_wait_still_requires_review(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
from threading import Condition

class Worker:
    def __init__(self):
        self.condition = Condition()

    def take(self):
        with self.condition:
            self.condition.wait()

    def wake(self):
        with self.condition:
            self.condition.notify_all()
""",
        )

        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual([row["call"] for row in report["violations"]], ["self.condition.wait()"])

    def test_none_and_block_true_are_still_unbounded(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
def blocked(queue, future, thread, lock):
    queue.get(timeout=None)
    queue.get(block=True, timeout=None)
    future.result(None)
    thread.join(None)
    lock.acquire(True, -1)
""",
        )
        report = GATE.scan(root)
        self.assertEqual(len(report["violations"]), 5, report)

    def test_mapping_get_with_a_key_is_not_a_queue_wait(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
def lookup(mapping, key):
    return mapping.get(key), mapping.get(key, -1)
""",
        )
        self.assertEqual(GATE.scan(root)["status"], "PASS")

    def test_header_allowlist_requires_a_reason_and_lives_at_file_top(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
# mobe-unbounded-wait-allow: join - interpreter shutdown happens after every worker received stop
import threading

def shutdown(thread):
    thread.join()
""",
        )
        report = GATE.scan(root)
        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["headerAllowed"][0]["method"], "join")

    def test_inline_or_reasonless_allowlist_cannot_hide_a_wait(self) -> None:
        for body in (
            "def blocked(event):\n    event.wait()  # mobe-unbounded-wait-allow: wait - late\n",
            "# mobe-unbounded-wait-allow: wait\ndef blocked(event):\n    event.wait()\n",
        ):
            with self.subTest(body=body):
                root = self.tree()
                self.source(root, body)
                report = GATE.scan(root)
                self.assertEqual(report["status"], "FAIL", report)
                self.assertTrue(report["violations"] or report["headerErrors"], report)

    def test_baseline_ignores_line_shifts_for_the_same_call(self) -> None:
        root = self.tree()
        self.source(root, "def blocked(event):\n    event.wait()\n")
        raw = GATE.scan(root, baseline=False)
        self.baseline(root, [self.entry(raw["violations"][0])])

        self.source(root, "\ndef blocked(event):\n    event.wait()\n")
        moved = GATE.scan(root)

        self.assertEqual(moved["status"], "PASS", moved)
        self.assertEqual(moved["violations"], [])
        self.assertEqual(len(moved["grandfathered"]), 1)
        self.assertEqual(moved["grandfathered"][0]["line"], 3)

    def test_new_matching_call_beyond_baseline_count_is_red(self) -> None:
        root = self.tree()
        self.source(root, "def blocked(event):\n    event.wait()\n")
        raw = GATE.scan(root, baseline=False)
        self.baseline(root, [self.entry(raw["violations"][0])])

        self.source(
            root,
            "def blocked(event):\n    event.wait()\n    event.wait()\n",
        )
        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual(len(report["grandfathered"]), 1)
        self.assertEqual(len(report["violations"]), 1)
        self.assertEqual(report["violations"][0]["line"], 3)
        self.assertEqual(report["staleBaseline"], [])

    def test_repaired_baseline_row_is_red_until_removed(self) -> None:
        root = self.tree()
        self.source(root, "def blocked(event):\n    event.wait()\n")
        raw = GATE.scan(root, baseline=False)
        self.baseline(root, [self.entry(raw["violations"][0])])
        self.source(root, "def bounded(event):\n    event.wait(1)\n")
        report = GATE.scan(root)
        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual(len(report["staleBaseline"]), 1)

    def test_unused_header_allowlist_is_red(self) -> None:
        root = self.tree()
        self.source(
            root,
            "# mobe-unbounded-wait-allow: wait - legacy ownership protocol\n"
            "def bounded(event):\n    event.wait(1)\n",
        )
        report = GATE.scan(root)
        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual(len(report["staleHeaderAllowlist"]), 1)

    def test_syntax_errors_fail_closed(self) -> None:
        root = self.tree()
        self.source(root, "def broken(:\n")
        report = GATE.scan(root)
        self.assertEqual(report["status"], "FAIL", report)
        self.assertTrue(report["parseErrors"])

    def test_ci_runs_the_gate_before_dependency_install(self) -> None:
        workflow = (SCRIPT.parents[2] / ".github/workflows/gate.yml").read_text(
            encoding="utf-8"
        )
        block = workflow.split("- name: Additional static gates", 1)[1].split("- name:", 1)[0]
        self.assertIn("check_unbounded_waits", block.split("do", 1)[0])
        self.assertIn('python "scripts/ci/${gate}.py"', block)
        self.assertLess(
            workflow.index("Additional static gates"),
            workflow.index("Install the locked environment"),
        )

    def test_lock_attribute_replaced_outside_the_class_is_not_exempt(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
import threading
from mobe.core.edge.api.request_http.config import RuntimeLock

class Server:
    def __init__(self, directory):
        self.lock = RuntimeLock(directory)

    def start(self):
        self.lock.acquire()

def replace(server):
    server.lock = threading.Lock()
""",
        )

        report = GATE.scan(root)

        self.assertEqual(report["status"], "FAIL", report)
        self.assertEqual([row["call"] for row in report["violations"]], ["self.lock.acquire()"])

    def test_lock_attribute_written_only_inside_the_class_stays_exempt(self) -> None:
        root = self.tree()
        self.source(
            root,
            """\
from mobe.core.edge.api.request_http.config import RuntimeLock

class Server:
    def __init__(self, directory):
        self.lock = RuntimeLock(directory)

    def start(self):
        self.lock.acquire()

def read(server):
    return server.lock
""",
        )

        self.assertEqual(GATE.scan(root)["status"], "PASS")

    def test_declared_idle_wait_files_pin_their_exact_wait_and_join_surface(self) -> None:
        expected = {ENGINE: ENGINE_SURFACE, POOLS: POOLS_SURFACE, EFFECTS: EFFECTS_SURFACE}
        for relative, surface in expected.items():
            with self.subTest(file=relative):
                text = (SCRIPT.parents[2] / relative).read_text(encoding="utf-8")
                actual = _wait_join_surface(text)
                self.assertEqual(actual, surface)
                unbounded = [row for row in actual if row[1].endswith("wait()")]
                self.assertEqual(unbounded, IDLE_WAITS[relative])

    def test_file_wide_header_alone_would_hide_a_new_wait_the_surface_test_rejects(self) -> None:
        text = (SCRIPT.parents[2] / ENGINE).read_text(encoding="utf-8")
        self.assertIn("# mobe-unbounded-wait-allow: wait - ", text)
        mutated = text.replace(
            "            cell.cv.wait()\n",
            "            cell.cv.wait()\n            cell.cv.wait()\n",
            1,
        )
        self.assertNotEqual(mutated, text)
        self.assertNotEqual(_wait_join_surface(mutated), ENGINE_SURFACE)

        root = self.tree()
        path = root / ENGINE
        path.parent.mkdir(parents=True)
        path.write_text(mutated, encoding="utf-8")
        report = GATE.scan(root, baseline=False)
        self.assertEqual(
            report["status"], "PASS",
            "the file-wide header hides the extra wait; only the exact surface pins it",
        )

    def test_checked_in_tree_passes_with_only_the_declared_idle_wait_headers(self) -> None:
        report = GATE.scan(SCRIPT.parents[2])

        self.assertEqual(report["status"], "PASS", report["violations"])
        self.assertEqual(report["violations"], [])
        self.assertEqual(report["staleBaseline"], [])
        self.assertEqual(len(report["grandfathered"]), 56)
        headers = {(row["path"], row["method"]): row["matches"] for row in report["headerAllowed"]}
        self.assertEqual(headers[(ENGINE, "wait")], 1)
        self.assertEqual(headers[(POOLS, "wait")], 1)
        self.assertEqual(headers[(EFFECTS, "wait")], 1)
        self.assertEqual(len(headers), 14)
        self.assertEqual(sum(headers.values()), 19)


if __name__ == "__main__":
    unittest.main()
