"""Executable contract for the Node net-API gate.

The gate is ``scripts/ci/check_node_net_apis.py``: outside the one shared
local-IPC module, no ``.ts`` / ``.mjs`` / ``.js`` / ``.cjs`` file under
``src/mobe`` may call ``net.createConnection`` / ``net.connect`` /
``net.createServer`` through any binding of ``node:net``.  There is no
baseline -- a hit is always red -- so the live tree must scan clean.

The exemption is one exact path, never a directory, a basename or a relaxed
rule.  ``ab4907dfe7`` moved the shared module into the core layout (R100,
same blob) and rewrote this file's paths, but the gate's own
``SHARED_MODULE`` kept the pre-move path: the exemption matched no scanned
file, and the moved module's four ``net.*`` usages (three in its header
comment, one real call) went red.  The tests below pin the exempt path to
the real file on disk, keep exactly those four usages exempt there, and
keep every other location -- the pre-move path included -- red.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "check_node_net_apis.py"
SPEC = importlib.util.spec_from_file_location("check_node_net_apis", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)

SHARED_MODULE = "src/mobe/core/edge/adapters/harness/pi/resources/pi_local_ipc.ts"
PRE_MOVE_MODULE = "src/mobe/daemon/impl/harnesses/pi/resources/pi_local_ipc.ts"
OTHER_FILE = "src/mobe/core/edge/adapters/harness/pi/resources/pi_mobe.ts"
SHARED_DIR = SHARED_MODULE.rpartition("/")[0]
THREE_NET_CALLS = (
    'import * as net from "node:net";\n'
    "net.createConnection(path);\n"
    "net.connect(path);\n"
    "net.createServer(handler);\n"
)
THREE_NET_SYMBOLS = ["net.createConnection", "net.connect", "net.createServer"]
FOUR_SHARED_SYMBOLS = ["net.createConnection", "net.connect", "net.createServer", "net.createConnection"]
LOOK_ALIKE_PATHS = {
    "pre-move-path": PRE_MOVE_MODULE,
    "same-directory-longer-name": f"{SHARED_DIR}/pi_local_ipc_extra.ts",
    "same-directory-prefix-name": f"{SHARED_DIR}/my_pi_local_ipc.ts",
    "same-basename-in-subdirectory": f"{SHARED_DIR}/nested/pi_local_ipc.ts",
    "same-basename-in-parent-directory": f"{SHARED_DIR.rpartition('/')[0]}/pi_local_ipc.ts",
    "directory-with-shared-string-prefix": f"{SHARED_DIR}x/pi_local_ipc.ts",
    "same-tail-under-another-harness": "src/mobe/core/edge/adapters/harness/codex/resources/pi_local_ipc.ts",
    "uppercase-basename": f"{SHARED_DIR}/PI_LOCAL_IPC.ts",
}


def findings(source: str, path: str = OTHER_FILE) -> list[str]:
    return [row["symbol"] for row in GATE.scan_source(source, path)]


def scanned_files(root: Path) -> list[str]:
    return [path.relative_to(root).as_posix() for path in GATE._script_files(root)]


def overlay_tree(tmp_path: Path, offenders: dict[str, str]) -> Path:
    """A copy of the real scanned tree, plus extra first-party offenders."""

    root = tmp_path / "tree"
    for path in GATE._script_files(ROOT):
        target = root / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for relative, text in offenders.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "source",
    [
        'import * as net from "node:net";\nnet.createConnection(path);\n',
        'import * as net from "node:net";\nnet.connect(path);\n',
        'import * as net from "node:net";\nnet.createServer(handler);\n',
        'import net from "node:net";\nnet.createConnection(path);\n',
        'import * as pipe from "node:net";\npipe.createConnection(name);\n',
        'import { createConnection } from "node:net";\ncreateConnection(name);\n',
        'import { connect as dial } from "node:net";\ndial(name);\n',
        'import { createServer } from "node:net";\n',
        'const net = require("node:net");\nnet.createConnection(name);\n',
        'const net = require("node:net");\nnet . createServer(h);\n',
        'const net = await import("node:net");\nnet.connect(name);\n',
        'const socket = require("node:net").createConnection(name);\n',
    ],
    ids=[
        "namespace-createConnection",
        "namespace-connect",
        "namespace-createServer",
        "default-import",
        "aliased-namespace",
        "from-import-bare-call",
        "from-import-renamed-call",
        "from-import-unused-still-red",
        "require-binding",
        "whitespace-member-access",
        "dynamic-import",
        "inline-require-chain",
    ],
)
def test_every_binding_and_member_is_red_outside_the_shared_module(source: str) -> None:
    assert findings(source)


def test_net_usage_inside_the_shared_module_is_not_reported() -> None:
    assert GATE.scan_source(THREE_NET_CALLS, SHARED_MODULE) == []


def test_unrelated_createConnection_calls_are_not_reported() -> None:
    assert findings("const pool = makePool();\npool.createConnection(url);\n") == []


def test_files_without_node_net_are_never_reported() -> None:
    assert findings("const socket = connectLocalIpc(endpoint);\n") == []


def test_the_exempt_path_is_the_real_shared_module_and_it_is_scanned() -> None:
    """The exemption must name a file the gate actually scans, not a moved-away path."""

    assert GATE.SHARED_MODULE == SHARED_MODULE
    assert (ROOT / GATE.SHARED_MODULE).is_file()
    scanned = scanned_files(ROOT)
    assert GATE.SHARED_MODULE in scanned
    assert PRE_MOVE_MODULE not in scanned


def test_the_real_shared_module_is_the_only_node_net_user_in_the_tree() -> None:
    """Identity of the exempt file: it is the single ``node:net`` importer."""

    users = {
        relative
        for path in GATE._script_files(ROOT)
        for relative in [path.relative_to(ROOT).as_posix()]
        if '"node:net"' in path.read_text(encoding="utf-8") or "'node:net'" in path.read_text(encoding="utf-8")
    }
    assert users == {SHARED_MODULE}


def test_the_real_module_is_exempt_at_its_path_and_has_exactly_four_net_usages() -> None:
    """The four usages the base gate reported are the four the exemption covers."""

    text = (ROOT / SHARED_MODULE).read_text(encoding="utf-8")
    assert GATE.scan_source(text, SHARED_MODULE) == []
    rows = GATE.scan_source(text, OTHER_FILE)
    assert [row["symbol"] for row in rows] == FOUR_SHARED_SYMBOLS
    assert {row["path"] for row in rows} == {OTHER_FILE}


@pytest.mark.parametrize("path", list(LOOK_ALIKE_PATHS.values()), ids=list(LOOK_ALIKE_PATHS))
def test_only_the_exact_shared_module_path_is_exempt(path: str) -> None:
    assert findings(THREE_NET_CALLS, path) == THREE_NET_SYMBOLS


def test_no_neighbour_of_the_shared_module_is_exempt() -> None:
    neighbours = [
        path.relative_to(ROOT).as_posix()
        for path in GATE._script_files(ROOT)
        if path.parent == (ROOT / SHARED_DIR) and path.name != SHARED_MODULE.rpartition("/")[2]
    ]
    assert neighbours
    for relative in neighbours:
        assert findings(THREE_NET_CALLS, relative) == THREE_NET_SYMBOLS, relative


def test_the_rule_and_its_documentation_still_describe_the_same_gate() -> None:
    """No widening through scan roots, excluded parts, member list or baseline."""

    assert GATE.SCAN_ROOTS == ("src/mobe",)
    assert GATE.SUFFIXES == frozenset({".ts", ".mjs", ".js", ".cjs"})
    assert GATE.EXCLUDED_PARTS == frozenset({"_gui", "__pycache__", "node_modules"})
    assert GATE.FORBIDDEN_MEMBERS == ("createConnection", "connect", "createServer")
    assert "There is no baseline" in (GATE.__doc__ or "")
    assert GATE.SHARED_MODULE in (GATE.__doc__ or "")
    assert PRE_MOVE_MODULE not in (GATE.__doc__ or "")


@pytest.mark.parametrize("path", list(LOOK_ALIKE_PATHS.values()), ids=list(LOOK_ALIKE_PATHS))
def test_an_intruder_overlaid_on_the_real_tree_is_the_only_red_file(tmp_path: Path, path: str) -> None:
    """Real command semantics on a faithful copy: only the intruder is red."""

    root = overlay_tree(tmp_path, {path: THREE_NET_CALLS})
    report = GATE.scan(root)
    assert report["errors"] == []
    assert report["filesChecked"] == len(scanned_files(ROOT)) + 1
    assert report["status"] == "FAIL"
    assert report["summary"]["byFile"] == {path: len(THREE_NET_SYMBOLS)}
    assert [row["symbol"] for row in report["findings"]] == THREE_NET_SYMBOLS


def test_the_real_command_names_the_intruder_and_the_real_shared_module(tmp_path: Path) -> None:
    intruder = f"{SHARED_DIR}/intruder.ts"
    root = overlay_tree(tmp_path, {intruder: THREE_NET_CALLS})
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.startswith("node-net-apis gate: FAIL")
    assert f"  {intruder}:2 net.createConnection" in done.stdout
    assert f"use the shared module {SHARED_MODULE} (connect)" in done.stdout
    assert PRE_MOVE_MODULE not in done.stdout
    assert not any(line.startswith(f"  {SHARED_MODULE}:") for line in done.stdout.splitlines())

    done_json = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json"], capture_output=True, text=True, check=False
    )
    assert done_json.returncode == 1, done_json.stdout + done_json.stderr
    report = json.loads(done_json.stdout)
    assert report["status"] == "FAIL"
    assert report["summary"]["byFile"] == {intruder: len(THREE_NET_SYMBOLS)}


def test_the_live_tree_scans_clean() -> None:
    report = GATE.scan(ROOT)
    assert report["errors"] == []
    assert report["findings"] == []
    assert report["status"] == "PASS"


def test_the_gate_script_exit_code_matches_the_report(capsys: pytest.CaptureFixture[str]) -> None:
    assert GATE.main(["--root", str(ROOT)]) == 0
    assert "node-net-apis gate: PASS" in capsys.readouterr().out


def test_the_real_command_passes_on_the_live_tree() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ROOT)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.startswith("node-net-apis gate: PASS")
    assert done.stdout.strip().endswith("findings=0")
