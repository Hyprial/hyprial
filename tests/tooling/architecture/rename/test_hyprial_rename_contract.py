"""Repository-level contract for the code and CLI rename."""

from __future__ import annotations

import re
import shutil
import tempfile
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest



ROOT = Path(__file__).resolve().parents[4]
OLD_LOWER = "h2" + "b"
OLD_ENV_PREFIX = "H2" + "B_"
NEW_LOWER = "hyprial"
NEW_ENV_PREFIX = "HYPRIAL_"
CONTRACT_HISTORY = {
    "e2e/e2e-014-real-env-evidence.md",
    "e2e/feishu-live-roundtrip-evidence.md",
    "rename/contract-align-report.md",
}
ALLOWED_CONTRACT_OLD_NAMES = (
    "alicesmith-" + OLD_LOWER + "-e2e",
)

def _scrub_allowed(relative: str, line: str) -> str:
    """Remove every allowed name from ``line``, longest first.

    Longest first matters: a shorter scrub run first would leave a fragment
    of a longer name behind -- which then reads as an unallowed occurrence.
    """
    allowed = ALLOWED_CONTRACT_OLD_NAMES
    for name in sorted(allowed, key=len, reverse=True):
        line = line.replace(name, "")
    return line


def _has_unallowed_old_name(relative: str, line: str) -> bool:
    """The guard's per-line decision, as one callable.

    Extracted so the negative control below exercises the code the guard
    actually runs. A control that re-implements the decision proves only that
    two copies agree.
    """
    return OLD_LOWER in _scrub_allowed(relative, line).lower()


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
        test_files.append(path)
    return sorted((ROOT / "src").rglob("*.py")) + sorted(test_files)


def test_python_package_and_imports_are_renamed() -> None:
    assert (ROOT / "src" / NEW_LOWER).is_dir()
    assert not (ROOT / "src" / OLD_LOWER).exists()

    old_import = re.compile(
        rf"^\s*(?:from\s+{OLD_LOWER}(?:\.|\s)|import\s+{OLD_LOWER}(?:\.|\s|$))",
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


# No live file may name the retired prefix any more.
_ENV_PREFIX_ALLOWANCES: dict[str, str] = {}


def test_live_python_uses_only_the_new_environment_prefix() -> None:
    offenders: list[str] = []
    allowed_seen: list[str] = []
    positive_controls = 0
    for path in _live_python_files():
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if OLD_ENV_PREFIX in text:
            if relative in _ENV_PREFIX_ALLOWANCES:
                allowed_seen.append(relative)
            else:
                offenders.append(relative)
        positive_controls += text.count(NEW_ENV_PREFIX)
    assert offenders == []
    assert positive_controls > 0
    # ⭐ An allowance that no longer matches anything is a stale exemption: it
    #   would keep a future offender invisible.  ⇒ Every entry must still be
    #   earning its keep.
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
        (test_live_python_uses_only_the_new_environment_prefix, f"VALUE = {OLD_ENV_PREFIX!r}\n"),
    ],
    ids=["imports", "environment-prefix"],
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


def test_code_paths_and_sidecar_module_are_renamed() -> None:
    code_roots = (
        ".github",
        "contract",
        "docker",
        "scripts",
        "sidecar",
        "spikes",
        "src",
        "tests",
    )
    code_paths = [
        path.relative_to(ROOT).as_posix()
        for root in code_roots
        for path in (ROOT / root).rglob("*")
        if path.is_file()
    ]
    offenders = [
        path for path in code_paths if OLD_LOWER in path and not path.startswith("src/gui/")
    ]
    assert offenders == []

    sidecar = ROOT / "sidecar" / f"{NEW_LOWER}-tailcat"
    assert (sidecar / "cmd" / f"{NEW_LOWER}-tailcat").is_dir()
    module = (sidecar / "go.mod").read_text(encoding="utf-8").splitlines()[0]
    assert module.endswith(f"/sidecar/{NEW_LOWER}-tailcat")


def test_live_contract_has_no_unclassified_old_product_names() -> None:
    contract = ROOT / "contract"
    offenders: list[str] = []
    positive_controls = 0
    texts, parse_errors = _contract_texts()
    for path, text in texts:
        relative = path.relative_to(contract).as_posix()
        if relative in CONTRACT_HISTORY:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            positive_controls += line.lower().count(NEW_LOWER)
            if _has_unallowed_old_name(relative, line):
                offenders.append(f"{relative}:{number}:{line}")
    assert parse_errors == []
    assert len(texts) > 0
    assert positive_controls > 0
    assert offenders == []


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
    report = (ROOT / "contract" / "rename" / "contract-align-report.md").read_text(
        encoding="utf-8"
    )
    for heading in ("## 已换", "## 改名单漏项", "## 已删死指令", "## 需要人点"):
        assert heading in report
    assert "+" + OLD_LOWER + "/ack" in report
    assert "python-sdk/" + OLD_LOWER in report
    assert "属 adapter 改名迁移单,不在本单射程" in report
