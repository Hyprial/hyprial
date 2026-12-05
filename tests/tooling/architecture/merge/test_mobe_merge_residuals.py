"""The gate against the old product names fails closed on whatever is not allowed.

Decision record (owner Allen, 2026-12-03, scripts/rename/README.md, deliverable 3):
the gate that guarded the h2b -> mobe rename is evolved for the rename that
followed it, not replaced by a second set.  The cases it already had keep their
intent.  Nothing widens the gate except a data entry the base branch already
holds: an allowance names a path, never a shape; a path that is not scanned
holds no allowance; a file nobody tracked is scanned; a file that is gone or
ignored is not; a committed tree is checked on its own.
- Each case runs the real gate on a small Git repository of its own.  A test
  that re-implemented the gate's decision would prove only that two copies
  agree, so the controls run the same command again with one byte changed.
- The layout proof uses the original JSON bytes from #168. Its pre-layout
  allowlist and map come from 8e7a4ea872d98fa5f84cc433f77e3f3ec4b64992. The
  migrated allowlist comes from a399b668e6d303b7d7ede695f0a5914213c36f48.
  Base64-wrapped gzip preserves the historical bytes in UTF-8 test data for
  shallow checkouts and the documentation reference scanner. The live
  allowlist can shrink independently of these snapshots.
- This file spells no old name, for the reason the gate gives in its own
  header.  ``OLD`` and its relatives are assembled here and pinned to the
  gate's spellings by a case of their own, so the two cannot drift apart.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
OLD = "hyp" + "rial"
OLD_UPPER = OLD.upper()
EARLIER_UPPER = "HAR" + "NESS_BRIDGE"
CHECK = ROOT / "scripts" / "verify" / "check_mobe_merge_residuals.py"


def test_the_spellings_of_the_tests_are_the_spellings_of_the_gate() -> None:
    """The cases name the old names through ``OLD``; it must be what the gate matches."""

    guard = _guard_module()

    assert OLD == guard.OLD_PRODUCT
    assert (OLD, OLD_UPPER, EARLIER_UPPER) == (
        guard.OLD_SPELLINGS[0],
        guard.OLD_SPELLINGS[2],
        guard.OLD_SPELLINGS[5],
    )
    assert all(guard.OLD_NAME.fullmatch(spelling) for spelling in guard.OLD_SPELLINGS)
    for spelling in guard.OLD_SPELLINGS:
        assert not guard.OLD_NAME.fullmatch(spelling + "x")


def test_the_repository_has_no_old_name_outside_its_allowlist() -> None:
    completed = subprocess.run(
        [sys.executable, str(CHECK)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    summary = completed.stdout.splitlines()[-1]
    assert "residues=0 failures=0" in summary
    assert "decoded_files=0" not in summary


def _guard_module():
    """The gate as a module, loaded under a private name.

    ``@dataclass(slots=True)`` rebuilds the class and looks itself up in
    ``sys.modules`` to do it, so registering before exec is required, not
    tidiness: without it the import dies with a bare AttributeError from
    dataclasses.py that says nothing about the cause.
    """

    spec = importlib.util.spec_from_file_location("_residual_guard", CHECK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def test_every_allowlisted_path_is_a_file_the_gate_scans() -> None:
    """An allowance for a path that is not scanned would be dead or invisible."""

    guard = _guard_module()
    allowlist = guard.load_allowlist(
        (ROOT / guard.ALLOWLIST_RELATIVE_PATH).read_text(encoding="utf-8")
    )
    scanned, _ = guard._tracked_scope(None)

    for section in ("files", "spans", "released"):
        assert set(allowlist[section]) <= set(scanned), section
        assert all((ROOT / relative).is_file() for relative in allowlist[section])


@pytest.fixture
def reviewed_layout_snapshots() -> dict[str, bytes]:
    fixtures = Path(__file__).with_name("fixtures") / "reviewed-layout"
    filenames = {
        "pre-layout-allowlist": "pre-layout-allowlist.json.gz.b64",
        "core-layout-map": "core-layout-map.json.gz.b64",
        "post-layout-allowlist": "post-layout-allowlist.json.gz.b64",
    }
    return {
        name: gzip.decompress(base64.b64decode((fixtures / filename).read_bytes()))
        for name, filename in filenames.items()
    }


def _assert_reviewed_layout_proof(snapshots: dict[str, bytes]) -> None:
    guard = _guard_module()
    digests = {
        "pre-layout-allowlist": guard.REVIEWED_LAYOUT_ALLOWLIST_SHA256,
        "core-layout-map": guard.REVIEWED_LAYOUT_MAP_SHA256,
        "post-layout-allowlist": "ccdf33b6e440bf473b4b490284d54638b111538fe9afabee43a76aa68fb943df",
    }
    for name, expected in digests.items():
        assert hashlib.sha256(snapshots[name]).hexdigest() == expected, f"snapshot digest mismatch: {name}"

    base = guard.load_allowlist(snapshots["pre-layout-allowlist"].decode("utf-8"))
    mapping = json.loads(snapshots["core-layout-map"])
    migrated = guard.load_allowlist(snapshots["post-layout-allowlist"].decode("utf-8"))
    relocated = guard._relocated_base_allowlist(base, mapping)

    assert len(guard.REVIEWED_LAYOUT_RENAMES) == 18
    for old, new in guard.REVIEWED_LAYOUT_RENAMES.items():
        assert old not in migrated["spans"]
        assert migrated["spans"][new] == base["spans"][old]
    assert relocated == migrated


def test_reviewed_layout_proof_matches_anchored_blobs_and_migrated_ledger(
    reviewed_layout_snapshots: dict[str, bytes],
) -> None:
    """Every one of the 18 entries crosses with its exact spelling, count and categories."""
    _assert_reviewed_layout_proof(reviewed_layout_snapshots)


@pytest.mark.parametrize("snapshot", ["pre-layout-allowlist", "core-layout-map", "post-layout-allowlist"])
def test_reviewed_layout_proof_rejects_tampered_snapshot(
    snapshot: str, reviewed_layout_snapshots: dict[str, bytes],
) -> None:
    reviewed_layout_snapshots[snapshot] += b"\n"

    with pytest.raises(AssertionError, match=f"snapshot digest mismatch: {snapshot}"):
        _assert_reviewed_layout_proof(reviewed_layout_snapshots)


def test_an_allowance_is_an_exact_path_and_spelling_never_a_shape() -> None:
    """A key that could match a family would make the allowlist a pattern table."""

    guard = _guard_module()
    empty = {"schema": guard.SCHEMA, "files": {}, "spans": {}, "released": {}}
    shaped = {
        **empty,
        "spans": {"docs/a.md": {"h.rial": {"count": 1, "categories": ["x"]}}},
    }

    assert guard.shrinkage(empty, empty) == []
    assert guard.OLD_NAME.fullmatch(OLD)
    assert guard.OLD_NAME.fullmatch(EARLIER_UPPER)
    assert not guard.OLD_NAME.fullmatch(f"{OLD}*")
    assert not guard.OLD_NAME.fullmatch("h.rial")
    with pytest.raises(ValueError, match="not an old name"):
        guard.load_allowlist(json.dumps(shaped))


ALLOWLIST_RELATIVE = "scripts/verify/mobe_rename_allowlist.json"


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _workspace_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[object, str]:
    """The gate on a real isolated Git repository that holds no allowlist entry.

    One tracked file with the new name is all the tree starts with, so every
    case adds the one file it is about and the gate has nothing to lean on.
    """

    guard = _guard_module()
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    tracked = "tests/test_clean.py"
    _write(tmp_path, tracked, "import mobe\n")
    subprocess.run(["git", "add", "--", tracked], cwd=tmp_path, check=True)
    _allow(guard, tmp_path)
    return guard, tracked


def _allow(guard: object, root: Path, **sections: dict) -> None:
    """Write an allowlist of ``sections`` where the gate reads its own."""

    data = {"schema": guard.SCHEMA, "files": {}, "spans": {}, "released": {}, **sections}
    _write(root, ALLOWLIST_RELATIVE, json.dumps(data))


def _core_layout(root: Path) -> None:
    """Overlapping prefixes prove that relocation uses the longest module prefix."""

    _write(
        root,
        "scripts/rename/core_layout.json",
        json.dumps(
            {
                "mobe.daemon.impl": "mobe.core.app",
                "mobe.daemon.impl.harnesses": "mobe.core.runtime.harness",
            }
        ),
    )


def test_no_directory_is_outside_the_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The earlier gate left the GUI component out; this one scans the whole tree."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    listed = [
        "gui/src/plugin.ts",
        "docs/x.md",
        "edge/derpmap/test/schema/go.mod",
        "clients/native/src/main.rs",
        ".agents/skills/mobe-e2e/SKILL.md",
    ]
    for relative in listed:
        _write(tmp_path, relative, "mobe\n")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)

    paths, _ = guard._tracked_scope(None)

    assert paths == sorted([*listed, ALLOWLIST_RELATIVE, "tests/test_clean.py"])


def test_unknown_untracked_native_source_is_scanned_and_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    relative = "src/mobe/core/app/new_owner.py"
    _write(tmp_path, relative, f"# {OLD}.never-considered/v1\n")

    assert guard.main([]) == 1
    output = capsys.readouterr().out
    assert f"RESIDUE {relative}:1 {OLD}: not in the allowlist" in output
    assert "scanned_files=3 " in output
    assert "decoded_files=2 " in output
    assert "residues=1" in output


def test_exact_organization_secret_is_classified_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    relative = "ci.yml"
    secret = f"{OLD_UPPER}_DEEPSEEK_API_KEY"
    _write(tmp_path, relative, f"token: ${{{{ secrets.{secret} }}}}\n")

    assert guard.main([]) == 0
    assert "residues=0 failures=0" in capsys.readouterr().out

    lookalikes = (
        f"{OLD_UPPER}_OTHER_API_KEY",
        f"{secret}_OTHER",
        f"PREFIX_{secret}",
        f"{OLD.capitalize()}_DEEPSEEK_API_KEY",
    )
    with (tmp_path / relative).open("a", encoding="utf-8") as stream:
        stream.write("\n".join(lookalikes) + "\n")

    assert guard.main([]) == 1
    output = capsys.readouterr().out
    residues = [line for line in output.splitlines() if line.startswith("RESIDUE ")]
    assert residues == [
        f"RESIDUE {relative}:{line} {spelling}: not in the allowlist"
        for line, spelling in enumerate((OLD_UPPER, OLD_UPPER, OLD_UPPER, OLD.capitalize()), start=2)
    ]


def test_deleted_tracked_source_is_not_worktree_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard, tracked = _workspace_guard(tmp_path, monkeypatch)
    (tmp_path / tracked).unlink()

    paths, _ = guard._tracked_scope(None)

    assert paths == [ALLOWLIST_RELATIVE]


def test_ignored_untracked_source_is_not_worktree_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    guard, tracked = _workspace_guard(tmp_path, monkeypatch)
    _write(tmp_path, ".gitignore", "src/ignored.py\n")
    _write(tmp_path, "src/ignored.py", f"# {OLD}.never-considered/v1\n")

    paths, _ = guard._tracked_scope(None)

    assert paths == sorted([".gitignore", ALLOWLIST_RELATIVE, tracked])
    assert guard.main([]) == 0
    assert "scanned_files=3 " in capsys.readouterr().out


def test_frozen_tree_scan_is_independent_of_worktree_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    guard, tracked = _workspace_guard(tmp_path, monkeypatch)
    tree = subprocess.run(
        ["git", "write-tree"], cwd=tmp_path, text=True, capture_output=True, check=True
    ).stdout.strip()
    (tmp_path / tracked).unlink()
    _write(tmp_path, "src/new.py", f"# {OLD}.never-considered/v1\n")

    paths, label = guard._tracked_scope(tree)

    assert paths == [tracked]
    assert label == tree
    assert guard.main(["--tree", tree]) == 0
    output = capsys.readouterr().out
    assert "scanned_files=1 " in output
    assert "decoded_files=1 " in output
    assert "residues=0 failures=0" in output


def test_a_frozen_tree_holds_an_old_name_the_worktree_no_longer_has(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The control of the case above: the same tree, one byte changed."""

    guard, tracked = _workspace_guard(tmp_path, monkeypatch)
    _write(tmp_path, tracked, f"import {OLD}\n")
    subprocess.run(["git", "add", "--", tracked], cwd=tmp_path, check=True)
    tree = subprocess.run(
        ["git", "write-tree"], cwd=tmp_path, text=True, capture_output=True, check=True
    ).stdout.strip()
    _write(tmp_path, tracked, "import mobe\n")

    assert guard.main(["--tree", tree]) == 1
    assert f"RESIDUE {tracked}:1 {OLD}: not in the allowlist" in capsys.readouterr().out


def _kept(root: Path, text: str) -> str:
    """A file whose old names sit in company identifiers."""

    _write(root, "docs/kept.md", text)
    subprocess.run(["git", "add", "docs/kept.md"], cwd=root, check=True)
    return "docs/kept.md"


def _counted(guard: object, root: Path, relative: str, spelling: str, count: int) -> None:
    _allow(
        guard,
        root,
        spans={relative: {spelling: {"count": count, "categories": ["company_domain"]}}},
    )


def test_the_recorded_count_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Above fails as residue; below fails as stale, because the slack would hide one."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    kept = _kept(tmp_path, f"see {OLD}.ai and {OLD}.com\n")
    _counted(guard, tmp_path, kept, OLD, 2)

    assert guard.main([]) == 0

    _kept(tmp_path, f"see {OLD}.ai and {OLD}.com and mail@{OLD}.ai\n")

    assert guard.main([]) == 1
    output = capsys.readouterr().out
    assert f"RESIDUE {kept}:1 {OLD}: above the allowed count of 2" in output

    _kept(tmp_path, f"see {OLD}.ai only\n")

    assert guard.main([]) == 1
    assert f"RESIDUE {kept}:0 {OLD}: spans: the allowlist records 2, the file holds 1" in (
        capsys.readouterr().out
    )


CHANGELOG = "CHANGELOG.md"
PREAMBLE = "# Changelog\n\nAll notable changes to mobe.\n"
RELEASED = f"## [0.5.5] - 2026-11-08\n\n- the {OLD} daemon and {OLD_UPPER}_HOME\n"
LIVE = "## [Unreleased]\n\n### Changed\n\n- the mobe CLI\n"


def _changelog(root: Path, text: str) -> str:
    _write(root, CHANGELOG, text)
    subprocess.run(["git", "add", "--", CHANGELOG], cwd=root, check=True)
    return CHANGELOG


def test_released_changelog_sections_are_kept_by_position_and_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    _changelog(tmp_path, PREAMBLE + RELEASED + LIVE)
    _allow(guard, tmp_path, released={CHANGELOG: {OLD: 1, OLD_UPPER: 1}})

    assert guard.main([]) == 0

    _allow(guard, tmp_path, released={CHANGELOG: {OLD: 1}})

    assert guard.main([]) == 1
    assert f"RESIDUE {CHANGELOG}:6 {OLD_UPPER}: in a released section the allowlist does not record" in (
        capsys.readouterr().out
    )


def test_the_live_part_of_the_changelog_is_scanned_like_any_other_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A released entry elsewhere in the file does not cover a name in the live part."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    _changelog(tmp_path, PREAMBLE + f"### Changed\n\n- back to {OLD}\n" + RELEASED)
    _allow(guard, tmp_path, released={CHANGELOG: {OLD: 1}})

    assert guard.main([]) == 1
    assert f"RESIDUE {CHANGELOG}:6 {OLD}: not in the allowlist" in capsys.readouterr().out


def test_a_released_count_must_be_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    _changelog(tmp_path, PREAMBLE + RELEASED)
    _allow(guard, tmp_path, released={CHANGELOG: {OLD: 2}})

    assert guard.main([]) == 1
    assert f"RESIDUE {CHANGELOG}:0 {OLD}: released: the allowlist records 2, the file holds 1" in (
        capsys.readouterr().out
    )


def test_only_the_changelog_may_have_released_sections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = _guard_module()

    with pytest.raises(ValueError, match="have released sections"):
        guard.load_allowlist(
            json.dumps(
                {
                    "schema": guard.SCHEMA,
                    "files": {},
                    "spans": {},
                    "released": {"docs/history.md": {OLD: 1}},
                }
            )
        )


def _commit(root: Path, message: str) -> str:
    """One commit of everything in ``root``; returns its hash."""

    for arguments in (
        ("config", "user.email", "gate@test.invalid"),
        ("config", "user.name", "gate test"),
        ("add", "-A"),
    ):
        subprocess.run(["git", *arguments], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", message],
        cwd=root,
        check=True,
    )
    return _head(root)


def _head(root: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True, check=True
    ).stdout.strip()


def test_the_allowlist_only_shrinks_against_the_base_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pull request cannot add a name, or raise a count, by editing the file."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    kept = _kept(tmp_path, f"{OLD}.ai\n")
    _counted(guard, tmp_path, kept, OLD, 1)
    base = _commit(tmp_path, "base")

    _counted(guard, tmp_path, kept, OLD, 1)
    _write(tmp_path, "docs/new.md", f"{OLD}.ai\n")
    subprocess.run(["git", "add", "docs/new.md"], cwd=tmp_path, check=True)
    grown = {"docs/new.md": {OLD: {"count": 1, "categories": ["company_domain"]}}}
    _allow(guard, tmp_path, spans={kept: {OLD: {"count": 1, "categories": ["c"]}}, **grown})

    assert guard.main(["--base-ref", base]) == 1
    assert f"GROWTH spans['docs/new.md']['{OLD}'] is not in the base allowlist" in (
        capsys.readouterr().out
    )

    _counted(guard, tmp_path, kept, OLD, 1)
    (tmp_path / "docs/new.md").unlink()
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)

    assert guard.main(["--base-ref", base]) == 0


def test_a_count_may_not_rise_against_the_base_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    kept = _kept(tmp_path, f"{OLD}.ai\n")
    _counted(guard, tmp_path, kept, OLD, 1)
    base = _commit(tmp_path, "base")

    _kept(tmp_path, f"{OLD}.ai and {OLD}.com\n")
    _counted(guard, tmp_path, kept, OLD, 2)

    assert guard.main(["--base-ref", base]) == 1
    assert f"GROWTH spans['docs/kept.md']['{OLD}'] rose from 1 to 2" in (
        capsys.readouterr().out
    )


def _post_layout_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, str, str, str]:
    """Commit A with old paths, B after the move, then anchor B's reviewed proof."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    old = "src/mobe/daemon/impl/harnesses/model_provider.py"
    new = "src/mobe/core/runtime/harness/model_provider.py"
    _core_layout(tmp_path)
    _write(tmp_path, old, f"company = {OLD!r}\n")
    _counted(guard, tmp_path, old, OLD, 1)
    _commit(tmp_path, "A: old layout and ledger")

    (tmp_path / new).parent.mkdir(parents=True)
    subprocess.run(["git", "mv", old, new], cwd=tmp_path, check=True)
    base = _commit(tmp_path, "B: moved file with the old ledger")
    monkeypatch.setattr(
        guard,
        "REVIEWED_LAYOUT_ALLOWLIST_SHA256",
        hashlib.sha256((tmp_path / ALLOWLIST_RELATIVE).read_bytes()).hexdigest(),
    )
    monkeypatch.setattr(
        guard,
        "REVIEWED_LAYOUT_MAP_SHA256",
        hashlib.sha256((tmp_path / guard.CORE_LAYOUT_RELATIVE_PATH).read_bytes()).hexdigest(),
    )
    monkeypatch.setattr(guard, "REVIEWED_LAYOUT_RENAMES", {old: new})
    _counted(guard, tmp_path, new, OLD, 1)
    return guard, old, new, base


def test_a_post_layout_base_inherits_only_the_reviewed_allowance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """C changes only the ledger; B has no rename left for the candidate diff."""

    guard, _old, new, base = _post_layout_base(tmp_path, monkeypatch)

    assert guard.main(["--base-ref", base]) == 0
    assert "base_allowlist=present" in capsys.readouterr().out

    _write(tmp_path, new, f"replacement = 'changed'\none = {OLD!r}\ntwo = {OLD!r}\n")
    _counted(guard, tmp_path, new, OLD, 2)

    assert guard.main(["--base-ref", base]) == 1
    assert f"GROWTH spans[{new!r}][{OLD!r}] rose from 1 to 2" in capsys.readouterr().out


def test_candidate_prefix_copy_and_same_named_replacement_stay_new_growth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The candidate map is not authority; copies and replacements cannot inherit."""

    guard, _old, new, base = _post_layout_base(tmp_path, monkeypatch)
    copied = new.replace("model_provider.py", "copied_provider.py")
    replacement = new.replace("model_provider.py", "replacement.py")
    _write(tmp_path, copied, f"company = {OLD!r}\n")
    _write(tmp_path, replacement, f"entirely = 'different'\ncompany = {OLD!r}\n")
    subprocess.run(["git", "add", copied, replacement], cwd=tmp_path, check=True)
    mapping_path = tmp_path / guard.CORE_LAYOUT_RELATIVE_PATH
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["mobe.daemon.impl.harnesses.model_provider"] = (
        "mobe.core.runtime.harness.copied_provider"
    )
    mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
    _allow(
        guard,
        tmp_path,
        spans={
            new: {OLD: {"count": 1, "categories": ["company_domain"]}},
            copied: {OLD: {"count": 1, "categories": ["company_domain"]}},
            replacement: {OLD: {"count": 1, "categories": ["company_domain"]}},
        },
    )

    assert guard.main(["--base-ref", base]) == 1
    output = capsys.readouterr().out
    assert f"GROWTH spans[{copied!r}][{OLD!r}] is not in the base allowlist" in output
    assert f"GROWTH spans[{replacement!r}][{OLD!r}] is not in the base allowlist" in output
    assert "BASE " not in output


def test_a_mapped_destination_without_a_git_rename_is_still_new_growth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A layout prefix alone never turns an unrelated new allowance into an old one."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    old = "src/mobe/daemon/impl/harnesses/model_provider.py"
    new = "src/mobe/core/runtime/harness/model_provider.py"
    _core_layout(tmp_path)
    _write(tmp_path, old, f"company = {OLD!r}\n")
    _counted(guard, tmp_path, old, OLD, 1)
    base = _commit(tmp_path, "base with the old layout")

    _write(tmp_path, new, f"company = {OLD!r}\n")
    subprocess.run(["git", "add", new], cwd=tmp_path, check=True)
    _allow(
        guard,
        tmp_path,
        spans={
            old: {OLD: {"count": 1, "categories": ["company_domain"]}},
            new: {OLD: {"count": 1, "categories": ["company_domain"]}},
        },
    )

    assert guard.main(["--base-ref", base]) == 1
    assert f"GROWTH spans[{new!r}][{OLD!r}] is not in the base allowlist" in (
        capsys.readouterr().out
    )


def test_a_lock_file_is_never_allowed_an_old_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lock says the name of what is installed; it cannot hold a kept company name."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    _write(tmp_path, "uv.lock", f'name = "{OLD}"\n')
    subprocess.run(["git", "add", "uv.lock"], cwd=tmp_path, check=True)

    assert guard.main([]) == 1

    with pytest.raises(ValueError, match="a lock file is never allowed"):
        guard.load_allowlist(
            json.dumps(
                {
                    "schema": guard.SCHEMA,
                    "files": {"uv.lock": "a lock"},
                    "spans": {},
                    "released": {},
                }
            )
        )


def test_an_excluded_file_is_exempt_in_full_and_needs_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two files are exempt here: the archived one, and the allowlist the gate never scans."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    _write(tmp_path, "scripts/archived/old.sh", f"mv {OLD} mobe\n")
    subprocess.run(["git", "add", "scripts/archived/old.sh"], cwd=tmp_path, check=True)
    _allow(guard, tmp_path, files={"scripts/archived/old.sh": "archived material (R6)"})

    assert guard.main([]) == 0
    assert "scanned_files=3 exempt_files=2 " in capsys.readouterr().out

    with pytest.raises(ValueError, match=r"files\['scripts/archived/old.sh'\] has no reason"):
        guard.load_allowlist(
            json.dumps(
                {
                    "schema": guard.SCHEMA,
                    "files": {"scripts/archived/old.sh": " "},
                    "spans": {},
                    "released": {},
                }
            )
        )


def test_a_file_that_is_both_exempt_and_counted_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two sections disagree about whether the gate reads the file at all."""

    guard = _guard_module()

    with pytest.raises(ValueError, match="exempt in full and also listed"):
        guard.load_allowlist(
            json.dumps(
                {
                    "schema": guard.SCHEMA,
                    "files": {"docs/a.md": "a reason"},
                    "spans": {"docs/a.md": {OLD: {"count": 1, "categories": ["c"]}}},
                    "released": {},
                }
            )
        )


def test_binary_is_skipped_and_counted_and_never_matched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    image = tmp_path / f"docs/assets/brand/{OLD}-lockup.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(f"\x89PNG {OLD}\n\x00\x01".encode())

    assert guard.main([]) == 0
    assert "binary_files=1 " in capsys.readouterr().out


def test_a_file_that_does_not_decode_fails_rather_than_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file the gate cannot read is not a file it has checked."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/latin.md").write_bytes(f"x \xff\xfe {OLD}\n".encode("latin-1"))

    assert guard.main([]) == 1
    assert "UNREADABLE docs/latin.md: " in capsys.readouterr().out


def test_the_allowlist_is_never_scanned_and_never_allows_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its keys spell the old names; exempting it by its own data would empty the gate."""

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    kept = _kept(tmp_path, f"{OLD}.ai\n")
    _counted(guard, tmp_path, kept, OLD, 1)

    assert guard.main([]) == 0

    for section, entry in (
        ("files", "a reason"),
        ("spans", {OLD: {"count": 1, "categories": ["x"]}}),
        ("released", {OLD: 1}),
    ):
        with pytest.raises(ValueError, match="cannot allow an old name in itself"):
            guard.load_allowlist(
                json.dumps(
                    {
                        "schema": guard.SCHEMA,
                        "files": {},
                        "spans": {},
                        "released": {},
                        section: {ALLOWLIST_RELATIVE: entry},
                    }
                )
            )


def test_a_base_that_cannot_be_read_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A ref that does not resolve is not a base that holds no allowlist.

    Found 2026-12-03: a failed ``git show`` and a base that holds no
    allowlist both returned ``None``, so the comparison was skipped.  On a
    checkout too shallow to hold the base, or for a mistyped ref, every
    growth would pass, which is the one thing the comparison exists to stop.
    """

    guard, _ = _workspace_guard(tmp_path, monkeypatch)
    kept = _kept(tmp_path, f"{OLD}.ai\n")
    _counted(guard, tmp_path, kept, OLD, 1)

    assert guard.main(["--base-ref", "no-such-ref"]) == 1
    output = capsys.readouterr().out
    assert "BASE no-such-ref" in output
    assert "residues=0 failures=1" in output


def test_a_first_seed_is_reported_and_never_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The base without an allowlist is the first seed, and the run says so.

    It passes: the file has to be added once, and the pull request that adds
    it is the one every later pull request is compared against.  It is named
    in the summary because a passing run that skipped the comparison and a
    passing run that made it must not read the same.
    """

    guard, tracked = _workspace_guard(tmp_path, monkeypatch)
    seed = tmp_path / "scripts" / "verify" / "mobe_rename_allowlist.json"
    seed.unlink()
    kept = _kept(tmp_path, f"{OLD}.ai\n")
    base = _commit(tmp_path, "base without an allowlist")
    assert sorted(path.name for path in (tmp_path / "scripts").rglob("*")) == ["verify"]

    _counted(guard, tmp_path, kept, OLD, 1)

    assert guard.main(["--base-ref", base]) == 0
    assert "base_allowlist=absent(first seed)" in capsys.readouterr().out

    with_base = _commit(tmp_path, "base with the allowlist")

    assert guard.main(["--base-ref", with_base]) == 0
    assert "base_allowlist=present" in capsys.readouterr().out
    assert tracked
