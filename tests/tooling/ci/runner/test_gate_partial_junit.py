"""Exercise the shard's actual wrapper and inspect its uploadable JUnit, without a hosted job."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest


WRAPPER = Path(__file__).resolve().parents[4] / "scripts/ci/gate_shard.py"


@pytest.mark.parametrize("mode", ["deadline", "keyboard-interrupt", "ordinary-failure"])
def test_shard_preserves_completed_cases_and_fails_closed(tmp_path, mode):
    suite = tmp_path / "test_sample.py"
    suite.write_text(
        "import time\nimport pytest\n"
        "def test_pass(): pass\n"
        "def test_fail(): assert False\n"
        "@pytest.fixture\ndef resource():\n"
        "    yield\n"
        + {"deadline": "    time.sleep(90)\n", "keyboard-interrupt": "    raise KeyboardInterrupt\n",
           "ordinary-failure": "    assert False\n"}[mode]
        + "def test_in_teardown(resource): pass\n"
        "def test_later(): pass\n",
        encoding="utf-8",
    )
    xml = tmp_path / "upload" / "shard-1.xml"
    xml.parent.mkdir()
    result = subprocess.run(
        [sys.executable, str(WRAPPER), "12" if mode == "deadline" else "45", str(xml),
         "-q", "-n", "0" if mode == "keyboard-interrupt" else "1", "--dist=loadfile", str(suite)],
        cwd=tmp_path, env={**os.environ, "PYTEST_ADDOPTS": ""},
        capture_output=True, text=True, timeout=55,
    )
    assert result.returncode == {"deadline": 124, "keyboard-interrupt": 2, "ordinary-failure": 1}[mode], result.stdout + result.stderr
    cases = {case.get("name"): case for case in ET.parse(xml).iter("testcase")}
    assert cases["test_pass"].attrib["classname"].endswith("test_sample")
    assert not list(cases["test_pass"])
    assert cases["test_fail"].find("failure") is not None
    if mode != "ordinary-failure":
        assert set(cases) == {"test_pass", "test_fail", "shard_interrupted"}
        assert cases["shard_interrupted"].find("error") is not None
    else:
        assert cases["test_in_teardown"].find("error") is not None
        assert "test_later" in cases
