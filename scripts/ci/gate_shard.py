"""Keep completed pytest results if the Linux Gate shard outlives its budget.

Only the xdist controller journals reports. Publish pytest's own JUnit for a
normal finish. On interruption, publish only teardown-complete cases plus an
explicit infrastructure error. Never expose the private working files.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


class CompletedCases:
    def __init__(self, stream):
        self.stream = stream
        self.pending = {}

    def pytest_runtest_logreport(self, report):
        phases = self.pending.setdefault(report.nodeid, {})
        phases[report.when] = report.outcome
        if report.when != "teardown":
            return
        del self.pending[report.nodeid]
        if phases.get("setup") == "failed" or report.failed:
            outcome = "error"
        elif phases.get("call") == "failed":
            outcome = "failure"
        elif "skipped" in phases.values():
            outcome = "skipped"
        elif phases == dict.fromkeys(("setup", "call", "teardown"), "passed"):
            outcome = "passed"
        else:
            outcome = "error"
        print(json.dumps([report.nodeid, outcome]), file=self.stream, flush=True)


def partial(journal, destination, reason):
    from _pytest.junitxml import bin_xml_escape, mangle_test_address

    suite = ET.Element("testsuite", name="interrupted pytest shard")
    counts = {"error": 1, "failure": 0, "skipped": 0}
    with journal.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.endswith("\n"):
                break
            nodeid, outcome = json.loads(line)
            *parents, name = mangle_test_address(nodeid)
            case = ET.SubElement(suite, "testcase", classname=bin_xml_escape(".".join(parents)), name=bin_xml_escape(name))
            if outcome != "passed":
                ET.SubElement(case, outcome, message=f"pytest reported {outcome}")
                counts[outcome] += 1
    case = ET.SubElement(suite, "testcase", classname="ci.gate", name="shard_interrupted")
    ET.SubElement(case, "error", message=reason)
    suite.attrib.update(tests=str(len(suite)), errors=str(counts["error"]), failures=str(counts["failure"]), skipped=str(counts["skipped"]))
    ET.ElementTree(suite).write(destination, encoding="utf-8", xml_declaration=True)


def run(seconds, destination, args):
    with tempfile.TemporaryDirectory(dir=destination.parent.parent) as raw:
        work = Path(raw)
        journal = work / "completed.jsonl"
        journal.touch()
        native = work / "complete.xml"
        command = [sys.executable, __file__, "--controller", str(journal), f"--junitxml={native}", *args]
        process = subprocess.Popen(command, start_new_session=os.name == "posix")
        try:
            rc = process.wait(timeout=seconds)
            reason = f"pytest interrupted or missing JUnit (exit {rc})"
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            rc = 124 if isinstance(exc, subprocess.TimeoutExpired) else 130
            reason = f"pytest shard exceeded {seconds}s" if rc == 124 else "pytest shard interrupted"
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            else:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                print("pytest did not exit during the shutdown grace period", file=sys.stderr)
        if rc in (0, 1) and native.is_file():
            native.replace(destination)
            return rc
        print(reason, file=sys.stderr)
        partial(journal, destination, reason)
        return rc or 1


if __name__ == "__main__":
    if sys.argv[1] == "--controller":
        import pytest

        with Path(sys.argv[2]).open("a", encoding="utf-8") as stream:
            sys.exit(pytest.main(sys.argv[3:], plugins=[CompletedCases(stream)]))
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    sys.exit(run(int(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]))
