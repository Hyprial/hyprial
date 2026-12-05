"""Repository-level contract for the rename of the product and its command line tool.

Decision record (owner Allen, 2026-12-03, scripts/rename/README.md, deliverable 3):
the contract of the h2b -> mobe rename is evolved for the rename that followed
it.  It still holds the product to its new name in the Python package, the
distribution entry points, the environment prefix, the code paths, the sidecar
module and the contract directory, and it still proves each check on a real
Windows suite probe directory rather than by argument.
- The old names are assembled here, never spelled: the rename rewrites every
  file, and a literal would have turned each check into a check for the new
  name.  The earlier contract did the same for its own old name.
- The rename tool and its tests are not product code.  Each case there names
  the old spelling next to the new one on purpose, so the live-Python checks
  leave them out, by exact path and not by directory, exactly as the rename
  does.
- The anti-regression gate (``scripts/verify/check_mobe_merge_residuals.py``)
  is run here on the real repository.  Whether a kept name is allowed is the
  gate's question; that the gate passes, with an allowlist of a size that
  says it scanned, is this one's.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from scripts.verify import check_mobe_merge_residuals as rename_gate
from scripts.verify.check_mobe_merge_residuals import is_organization_shared_secret_at

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / "scripts" / "rename"
sys.path.insert(0, str(TOOL))

from impl import paths  # noqa: E402

OLD_LOWER = "hyp" + "rial"
OLD_EARLIER = "harness" + "_" + "bridge"
OLD_ENV_PREFIX = OLD_LOWER.upper() + "_"
OLD_EARLIER_ENV_PREFIX = "HARNESS" + "_" + "BRIDGE_"
NEW_LOWER = "mobe"
NEW_ENV_PREFIX = "MOBE_"
GATE = ROOT / "scripts" / "verify" / "check_mobe_merge_residuals.py"
CONTRACT_HISTORY = {
    "e2e/feishu-live-roundtrip-evidence.md",
    "rename/contract-align-report.md",
}
FIRST_NAME = "h2" + "b"

def _gate(*arguments: str) -> tuple[int, str]:
    """Run the anti-regression gate on the real repository; its exit code and output."""

    completed = subprocess.run(
        [sys.executable, str(GATE), *arguments],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return completed.returncode, completed.stdout + completed.stderr


def _contract_texts() -> tuple[list[tuple[Path, str]], list[str]]:
    contract = ROOT / "contract"
    texts: list[tuple[Path, str]] = []
    parse_errors: list[str] = []
    for path in sorted(contract.rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        try:
            texts.append((path, data.decode("utf-8")))
        except UnicodeDecodeError as error:
            parse_errors.append(f"{path.relative_to(contract)}:{error}")
    return texts, parse_errors


def _live_python_files() -> list[Path]:
    tests_root = ROOT / "tests"
    test_files = []
    for path in tests_root.rglob("*.py"):
        relative = path.relative_to(tests_root)
        if len(relative.parts) > 1 and relative.parts[0].startswith("windows-suite-probe-"):
            continue
        if path.relative_to(ROOT).as_posix() in paths.TOOL_TESTS:
            continue
        test_files.append(path)
    return sorted((ROOT / "src").rglob("*.py")) + sorted(test_files)


def test_live_python_leaves_out_exactly_the_tests_of_the_rename_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Those tests spell the old names on purpose.  The check reads the list the
    rename excludes, so the two cannot disagree about which files those are."""

    source, regular, nested = _make_live_root(tmp_path)
    tool_test = tmp_path / "tests" / "tooling" / "architecture" / "rename" / "test_x.py"
    tool_test.parent.mkdir(parents=True)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    monkeypatch.setattr(paths, "TOOL_TESTS", {tool_test.relative_to(tmp_path).as_posix()})
    tool_test.write_text(f"import {OLD_LOWER}\nVALUE = {OLD_ENV_PREFIX!r}\n", encoding="utf-8")

    assert _live_python_files() == sorted([source, regular, nested])


def test_python_package_and_imports_are_renamed() -> None:
    assert (ROOT / "src" / NEW_LOWER).is_dir()
    assert not (ROOT / "src" / OLD_LOWER).exists()

    old_import = re.compile(
        rf"^\s*(?:from\s+(?:{OLD_LOWER}|{OLD_EARLIER})(?:\.|\s)|import\s+(?:{OLD_LOWER}|{OLD_EARLIER})(?:\.|\s|$))",
        re.MULTILINE,
    )
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in _live_python_files()
        if old_import.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_distribution_and_cli_entries_are_renamed() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["name"] == NEW_LOWER
    assert project["project"]["scripts"] == {
        NEW_LOWER: f"{NEW_LOWER}.cli:main",
    }
    retired_paths = (
        ROOT / "src" / NEW_LOWER / "migration.py",
        ROOT / "scripts" / "migrate_from_ts.py",
        ROOT / "scripts" / "cleanup-and-migrate-ts.sh",
    )
    assert [
        path.relative_to(ROOT).as_posix()
        for path in retired_paths
        if path.exists()
    ] == []
    assert project["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        f"src/{NEW_LOWER}"
    ]


_ENV_PREFIX_ALLOWANCES: dict[str, str] = {}


OLD_ENV_PREFIXES = (OLD_ENV_PREFIX, OLD_EARLIER_ENV_PREFIX)


def test_live_python_uses_only_the_new_environment_prefix() -> None:
    """No live file names a retired prefix; both old ones land on ``MOBE_``.

    An allowance that no longer matches anything is a stale exemption: it
    would keep a future offender invisible.  There is none, and the empty map
    is asserted against what was seen, so adding one is a change to this file.
    """

    offenders: list[str] = []
    allowed_seen: list[str] = []
    positive_controls = 0
    for path in _live_python_files():
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for prefix in OLD_ENV_PREFIXES:
            if any(
                not is_organization_shared_secret_at(text, match.start())
                for match in re.finditer(re.escape(prefix), text)
            ):
                if relative in _ENV_PREFIX_ALLOWANCES:
                    allowed_seen.append(relative)
                else:
                    offenders.append(f"{relative}: {prefix}")
        positive_controls += text.count(NEW_ENV_PREFIX)
    assert offenders == []
    assert positive_controls > 0
    assert sorted(allowed_seen) == sorted(_ENV_PREFIX_ALLOWANCES)


def _make_live_root(root: Path) -> tuple[Path, Path, Path]:
    source = root / "src" / NEW_LOWER / "live.py"
    regular = root / "tests" / "test_live.py"
    nested = root / "tests" / "nested" / "windows-suite-probe-nested" / "test_nested.py"
    for path in (source, regular, nested):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{NEW_ENV_PREFIX} = "present"\n', encoding="utf-8")
    return source, regular, nested


def _make_windows_suite_probe(root: Path) -> Path:
    probe = Path(tempfile.mkdtemp(prefix="windows-suite-probe-", dir=root / "tests"))
    (probe / "test_probe.py").write_text(
        f"import {OLD_LOWER}\nVALUE = {OLD_ENV_PREFIX!r}\n",
        encoding="utf-8",
    )
    return probe


def test_live_python_files_excludes_only_direct_probe_trees(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, regular, nested = _make_live_root(tmp_path)
    probe = _make_windows_suite_probe(tmp_path)
    prefixed_regular = regular.with_name("windows-suite-probe-regular.py")
    prefixed_regular.write_text(f'{NEW_ENV_PREFIX} = "present"\n', encoding="utf-8")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    assert _live_python_files() == sorted([source, regular, nested, prefixed_regular])
    assert probe / "test_probe.py" not in _live_python_files()


def test_live_python_files_excludes_stale_probe_path_without_stat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, regular, nested = _make_live_root(tmp_path)
    probe = _make_windows_suite_probe(tmp_path)
    stale_probe_file = probe / "test_probe.py"
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    original_rglob = Path.rglob
    tests_root = tmp_path / "tests"

    def remove_probe_during_tests_enumeration(path: Path, pattern: str) -> Iterator[Path]:
        if path == tests_root:
            shutil.rmtree(probe)
            yield stale_probe_file
        yield from original_rglob(path, pattern)

    monkeypatch.setattr(Path, "rglob", remove_probe_during_tests_enumeration)

    assert _live_python_files() == sorted([source, regular, nested])
    assert not probe.exists()


@pytest.mark.parametrize(
    "check",
    [test_python_package_and_imports_are_renamed, test_live_python_uses_only_the_new_environment_prefix],
    ids=["imports", "environment-prefix"],
)
def test_live_python_checks_ignore_real_windows_suite_probes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    check: Callable[[], None],
) -> None:
    _make_live_root(tmp_path)
    _make_windows_suite_probe(tmp_path)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    check()


@pytest.mark.parametrize(
    ("check", "offending_source"),
    [
        (test_python_package_and_imports_are_renamed, f"import {OLD_LOWER}\n"),
        (test_python_package_and_imports_are_renamed, f"from {OLD_EARLIER}.x import y\n"),
        (test_live_python_uses_only_the_new_environment_prefix, f"VALUE = {OLD_ENV_PREFIX!r}\n"),
        (
            test_live_python_uses_only_the_new_environment_prefix,
            f"VALUE = {OLD_EARLIER_ENV_PREFIX!r}\n",
        ),
    ],
    ids=[
        "imports",
        "earlier-imports",
        "environment-prefix",
        "earlier-environment-prefix",
    ],
)
def test_live_python_checks_keep_regular_offenders_visible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    check: Callable[[], None],
    offending_source: str,
) -> None:
    _, regular, _ = _make_live_root(tmp_path)
    regular.write_text(offending_source, encoding="utf-8")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    with pytest.raises(AssertionError) as caught:
        check()
    assert "tests/test_live.py" in str(caught.value)


@pytest.mark.parametrize(
    "check",
    [test_python_package_and_imports_are_renamed, test_live_python_uses_only_the_new_environment_prefix],
    ids=["imports", "environment-prefix"],
)
def test_live_python_checks_preserve_regular_read_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    check: Callable[[], None],
) -> None:
    _, regular, _ = _make_live_root(tmp_path)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    original_read_text = Path.read_text

    def fail_regular_read(
        path: Path,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> str:
        if path == regular:
            raise OSError("ordinary read failure")
        return original_read_text(path, encoding=encoding, errors=errors)

    monkeypatch.setattr(Path, "read_text", fail_regular_read)

    with pytest.raises(OSError, match="ordinary read failure"):
        check()


OLD_IN_PATH = (OLD_LOWER, OLD_LOWER.capitalize(), OLD_LOWER.upper(), OLD_EARLIER, OLD_EARLIER.replace("_", "-"))


def test_code_paths_and_sidecar_module_are_renamed() -> None:
    """No path a code root holds still carries an old name, except where the rename
    keeps bytes for history (R6) or for its own tool: those are ``is_excluded``."""

    code_roots = (".github", "contract", "docker", "scripts", "sidecar", "spikes", "src", "tests")
    code_paths = [
        path.relative_to(ROOT).as_posix()
        for root in code_roots
        for path in (ROOT / root).rglob("*")
        if path.is_file()
    ]
    offenders = [
        path
        for path in code_paths
        if not paths.is_excluded(path) and any(old in path for old in OLD_IN_PATH)
    ]
    assert offenders == []

    sidecar = ROOT / "sidecar" / f"{NEW_LOWER}-tailcat"
    assert (sidecar / "cmd" / f"{NEW_LOWER}-tailcat").is_dir()
    module = (sidecar / "go.mod").read_text(encoding="utf-8").splitlines()[0]
    assert module.endswith(f"/sidecar/{NEW_LOWER}-tailcat")


def test_live_contract_has_no_unclassified_old_product_names() -> None:
    """The contract directory is decided by the gate, on the same allowlist as the rest.

    It used to be decided here by a substring test and a hand-kept list of
    allowed names.  The directory now holds old names that are company
    identifiers and repository history, kept by file and spelling in the
    allowlist; a second decision here would be a second list to keep true.
    """

    code, output = _gate()
    texts, parse_errors = _contract_texts()
    positive_controls = sum(text.lower().count(NEW_LOWER) for _, text in texts)

    assert code == 0, output
    assert parse_errors == []
    assert len(texts) > 0
    assert positive_controls > 0


def test_issuer_device_client_id_is_allowed_only_as_an_exact_identifier(monkeypatch) -> None:
    client_id = f"{OLD_LOWER}-cli"
    samples = [
        f"client_id = '{client_id}'",
        f"client_id = '{client_id}-preview'",
        f"client_id = 'other-{client_id}'",
        f"client_id = '{client_id.upper()}'",
        f"client_id = '{client_id}.example'",
    ]
    monkeypatch.setattr(rename_gate, "_tracked_scope", lambda tree: (["fixture.mjs"], "fixture"))
    monkeypatch.setattr(rename_gate, "_read_bytes", lambda path, tree: "\n".join(samples).encode())
    findings, _ = rename_gate.scan(None, {"files": {}, "spans": {}, "released": {}})
    assert [finding.line for finding in findings] == [2, 3, 4, 5]


def test_skills_add_allows_only_the_exact_public_repository_argument(monkeypatch) -> None:
    org = OLD_LOWER.capitalize()
    repo = f"{org}/mobe"
    samples = [
        f"npx skills add {repo} --skill mobe",
        f'  npx skills add "{repo}"',
        f"npx skills add {org}",
        f"npx skills add {org}/other",
        f"npx skills add {OLD_LOWER}/mobe",
        f"npx skills add {repo}/packages",
        f"npx skills add {repo}-preview",
        f"npx skills add --repo {repo}",
        f"echo npx skills add {repo}",
        f"https://github.com/{repo}",
    ]
    monkeypatch.setattr(rename_gate, "_tracked_scope", lambda tree: (["fixture.md"], "fixture"))
    monkeypatch.setattr(rename_gate, "_read_bytes", lambda path, tree: "\n".join(samples).encode())
    findings, _ = rename_gate.scan(None, {"files": {}, "spans": {}, "released": {}})
    assert [finding.line for finding in findings] == list(range(3, 11))


def test_skills_add_keeps_existing_readme_ledger_counts(monkeypatch) -> None:
    org = OLD_LOWER.capitalize()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    ledger = rename_gate.load_allowlist((ROOT / rename_gate.ALLOWLIST_RELATIVE_PATH).read_text(encoding="utf-8"))
    readme_ledger = {"files": {}, "spans": {"README.md": ledger["spans"]["README.md"]}, "released": {}}
    monkeypatch.setattr(rename_gate, "_tracked_scope", lambda tree: (["README.md"], "fixture"))
    content = f"npx skills add {org}/mobe --skill mobe\n\n{readme}"
    monkeypatch.setattr(rename_gate, "_read_bytes", lambda path, tree: content.encode())

    findings, _ = rename_gate.scan(None, readme_ledger)
    assert findings == []

    content += f"\n{org}\n"
    findings, _ = rename_gate.scan(None, readme_ledger)
    assert [(finding.spelling, finding.reason) for finding in findings] == [
        (org, "above the allowed count of 5"),
        (org, "spans: the allowlist records 5, the file holds 6"),
    ]


def test_the_repository_gate_passes_and_did_scan() -> None:
    """Exit 0 alone would also be the exit of a gate that read nothing."""

    code, output = _gate("--json")

    assert code == 0, output
    report = json.loads(output)
    assert report["ok"] is True
    assert report["findings"] == [] and report["failures"] == []
    assert report["unreadable"] == []
    assert report["decoded"] > 5000
    assert report["exempt"] > 0
    assert report["scanned"] == report["decoded"] + report["exempt"] + report["binary"]


def test_dead_contract_instructions_are_removed() -> None:
    texts, parse_errors = _contract_texts()
    live = "\n".join(
        text
        for path, text in texts
        if path.relative_to(ROOT / "contract").as_posix() not in CONTRACT_HISTORY
    )
    assert parse_errors == []
    assert len(texts) > 0
    assert "python-sdk/" + NEW_LOWER in live
    assert NEW_LOWER + "-e2e019-worker:local" not in live


def test_contract_alignment_report_records_all_three_exits() -> None:
    """The report of the first rename is history; it names that rename's own names."""

    report = (ROOT / "contract" / "rename" / "contract-align-report.md").read_text(
        encoding="utf-8"
    )
    for heading in ("## 已换", "## 改名单漏项", "## 已删死指令", "## 需要人点"):
        assert heading in report
    assert "+" + FIRST_NAME + "/ack" in report
    assert "python-sdk/" + FIRST_NAME in report
    assert "属 adapter 改名迁移单,不在本单射程" in report
