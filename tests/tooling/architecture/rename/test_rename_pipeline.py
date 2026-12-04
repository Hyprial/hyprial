"""The rename stops on an identifier collision before it writes anything.

Decision record (owner Allen, 2026-12-03, task brief deliverable 1): the old
prefixes ``HYPRIAL_`` and the earlier ``HARNESS_BRIDGE_`` both become ``MOBE_``,
so the script checks constants, environment variables, error codes and file
names for two old names landing on one new name, and stops for a person to
name them.  These tests run the real ``apply`` on a small tree in a temporary
directory.  Every tree here has its counts accepted into a manifest of its own,
so the only thing that can stop the run is the collision check.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / "scripts" / "rename"
sys.path.insert(0, str(TOOL))

import rename  # noqa: E402
from impl import engine, identifiers, manifest, paths, rules  # noqa: E402

MERGING: tuple[tuple[str, dict[str, str], str, tuple[str, ...]], ...] = (
    (
        "environment variables",
        {
            "src/hyprial/a.py": 'TRACK_A = "HYPRIAL_TRACK"\n',
            "src/hyprial/b.py": 'TRACK_B = "HARNESS_BRIDGE_TRACK"\n',
        },
        "MOBE_TRACK",
        ("HARNESS_BRIDGE_TRACK", "HYPRIAL_TRACK"),
    ),
    (
        "error codes",
        {
            "src/hyprial/a.py": 'CODE_A = "HYPRIAL_HOME_NOT_INITIALIZED"\n',
            "src/hyprial/b.py": 'CODE_B = "HARNESS_BRIDGE_HOME_NOT_INITIALIZED"\n',
        },
        "MOBE_HOME_NOT_INITIALIZED",
        ("HARNESS_BRIDGE_HOME_NOT_INITIALIZED", "HYPRIAL_HOME_NOT_INITIALIZED"),
    ),
    (
        "header and route identifiers",
        {
            "src/hyprial/a.py": 'HEADER_A = "X_HYPRIAL_REQUEST_ID"\n',
            "src/hyprial/b.py": 'HEADER_B = "X_HARNESS_BRIDGE_REQUEST_ID"\n',
        },
        "X_MOBE_REQUEST_ID",
        ("X_HARNESS_BRIDGE_REQUEST_ID", "X_HYPRIAL_REQUEST_ID"),
    ),
    (
        "snake case symbols",
        {
            "src/hyprial/a.py": "def hyprial_tailcat():\n    return 1\n",
            "src/hyprial/b.py": "def harness_bridge_tailcat():\n    return 2\n",
        },
        "mobe_tailcat",
        ("harness_bridge_tailcat", "hyprial_tailcat"),
    ),
    (
        "camel case symbols",
        {
            "src/hyprial/a.py": "class HyprialTailcat:\n    pass\n",
            "src/hyprial/b.py": "class HarnessBridgeTailcat:\n    pass\n",
        },
        "MobeTailcat",
        ("HarnessBridgeTailcat", "HyprialTailcat"),
    ),
)

CODE_FILES: tuple[tuple[str, bool], ...] = (
    ("src/mobe/x.py", True),
    ("src/mobe/__init__.py", True),
    ("src/mobe/config.json", True),
    ("gui/package.json", True),
    ("edge/model-gateway/wrangler.toml", True),
    ("src/mobe/x.ts", True),
    ("src/mobe/x.tsx", True),
    ("sidecar/mobe-tailcat/x.go", True),
    ("crates/mobe-core/src/lib.rs", True),
    ("crates/mobe.py/x.py", True),
    ("docs/x.md", False),
    ("docs/x", False),
    ("a.b.hyprial.md", False),
)


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """A git repository holding ``files``, so the tool's tracked-file scan sees them."""

    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for arguments in (
        ("init", "--quiet"),
        ("config", "user.email", "rename@test.invalid"),
        ("config", "user.name", "rename test"),
        ("add", "-A"),
        ("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "tree"),
    ):
        subprocess.run(
            ("git", *arguments), cwd=tmp_path, check=True, capture_output=True
        )
    return tmp_path


def _run(command: str, root: Path, tmp_path: Path, *extra: str) -> tuple[int, str]:
    target = tmp_path / "manifest" / "rename_manifest.json"
    report = tmp_path / "reports" / f"{command}.json"
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = rename.main(
            [
                command,
                "--root",
                str(root),
                "--manifest",
                str(target),
                "--report",
                str(report),
                *extra,
            ]
        )
    return code, output.getvalue()


def _accepted(root: Path, tmp_path: Path) -> Path:
    """A manifest of its own holding the counts ``apply`` measures on ``root``.

    The tool's committed manifest is never touched: a test that pointed at it
    would overwrite the record of the real rename.  The counts are written
    straight from the survey because ``plan --accept-counts`` refuses a tree
    that carries a collision, and these trees are built to carry one.  The
    description of the tool is exported as the real command exports it, so the
    manifest passes the gate that refuses one written by another tool.
    """

    target = tmp_path / "manifest" / "rename_manifest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    data = manifest.describe()
    data["schema_version"] = manifest.SCHEMA_VERSION
    data["expected_counts"] = dict(sorted(engine.survey(root).counts.items()))
    manifest.save(target, data)
    return target


def _apply(root: Path, tmp_path: Path) -> tuple[int, str]:
    return _run("apply", root, tmp_path)


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.parts
    }


def test_rename_token_reads_the_rule_table() -> None:
    assert rules.rename_token("HYPRIAL_HOME") == "MOBE_HOME"
    assert rules.rename_token("HARNESS_BRIDGE_TRACK") == "MOBE_TRACK"
    assert rules.rename_token("X_HYPRIAL_REQUEST_ID") == "X_MOBE_REQUEST_ID"
    assert rules.rename_token("X-Hyprial-Request-Id") == "X-Mobe-Request-Id"
    assert rules.rename_token("HyprialMCPClient") == "MobeMCPClient"
    assert rules.rename_token("MOBE_HOME") == "MOBE_HOME"
    assert rules.rename_token("FORGEJO_OWNER") == "FORGEJO_OWNER"


@pytest.mark.parametrize(
    "piece",
    (
        "hyprial",
        "Hyprial",
        "HYPRIAL",
        "HyprialOS",
        "hyprialos",
        "harness-bridge",
        "harness_bridge",
        "HARNESS_BRIDGE",
        "Harness Bridge",
        "HarnessBridge",
    ),
)
def test_a_spelling_the_rules_name_is_renamed_and_leaves_no_residue(piece: str) -> None:
    renamed, replaced = rules.apply_rules(f"X-{piece}-Y", relative="src/x.py")

    assert replaced > 0
    assert rules.residual_hits(renamed, relative="src/x.py") == []


@pytest.mark.parametrize("piece", ("HARNESS-BRIDGE", "Harness_Bridge"))
def test_a_spelling_the_rules_do_not_name_is_reported_as_residue(piece: str) -> None:
    """The rules name the spellings the repository holds, and none other.

    A spelling outside them is left as it is, and it must then be reported as
    residue: it may never pass for a name that was never there.
    """

    renamed, replaced = rules.apply_rules(f"X-{piece}-Y", relative="src/x.py")

    assert (renamed, replaced) == (f"X-{piece}-Y", 0)
    assert rules.residual_hits(renamed, relative="src/x.py") != []


@pytest.mark.parametrize(
    ("files", "new", "olds"),
    [case[1:] for case in MERGING],
    ids=[case[0] for case in MERGING],
)
def test_two_old_names_on_one_new_name_is_a_collision(
    tmp_path: Path, files: dict[str, str], new: str, olds: tuple[str, ...]
) -> None:
    root = _tree(tmp_path / "tree", files)

    found = identifiers.tree_clashes(root)

    assert [(clash.new, clash.olds) for clash in found] == [(new, olds)]


def test_apply_stops_on_two_old_names_before_writing(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'TRACK_A = "HYPRIAL_TRACK"\n',
            "src/hyprial/b.py": 'TRACK_B = "HARNESS_BRIDGE_TRACK"\n',
        },
    )
    _accepted(root, tmp_path)
    before = _snapshot(root)

    code, output = _apply(root, tmp_path)

    assert code == 4
    assert "COLLISION MOBE_TRACK" in output
    assert "nothing was written" in output
    assert _snapshot(root) == before
    assert not (tmp_path / "reports" / "apply.json").exists()


def test_apply_stops_when_the_new_name_is_already_taken_in_code(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'TRACK = "HYPRIAL_TRACK"\n',
            "src/other/config.py": 'MOBE_TRACK = "already here"\n',
        },
    )
    _accepted(root, tmp_path)
    before = _snapshot(root)

    code, output = _apply(root, tmp_path)

    assert code == 4
    assert "already in src/other/config.py" in output
    assert _snapshot(root) == before


def test_plan_reports_the_collision_and_writes_no_manifest(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'TRACK_A = "HYPRIAL_TRACK"\n',
            "src/hyprial/b.py": 'TRACK_B = "HARNESS_BRIDGE_TRACK"\n',
        },
    )
    target = tmp_path / "manifest" / "rename_manifest.json"

    code, output = _run("plan", root, tmp_path, "--accept-counts")

    assert code == 1
    assert "COLLISION MOBE_TRACK" in output
    assert not target.exists()


def test_a_new_name_in_prose_is_not_a_collision(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'TRACK = "HYPRIAL_TRACK"\n',
            "docs/x.md": "The variable becomes MOBE_TRACK.\n",
        },
    )

    assert identifiers.tree_clashes(root) == []


def test_the_bare_product_name_in_a_placeholder_is_not_a_collision(
    tmp_path: Path,
) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/__init__.py": '"""The hyprial package."""\n',
            "packaging/pypi-placeholder/src/mobe/__init__.py": '"""mobe."""\n',
        },
    )

    assert identifiers.tree_clashes(root) == []


def test_a_protected_span_contributes_no_identifier(tmp_path: Path) -> None:
    root = _tree(tmp_path / "tree", {"GLOSSARY.md": "| Hyprial | company |\n"})

    survey = identifiers.survey_tree(root)

    assert survey.moved == {}
    assert survey.clashes() == []


def test_a_renamed_tree_has_no_collision_to_report(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {"src/mobe/a.py": 'TRACK = "MOBE_TRACK"\n', "src/mobe/b.py": 'X = "y"\n'},
    )

    assert identifiers.tree_clashes(root) == []


def test_the_same_old_name_in_many_files_is_not_a_collision(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'X = "HYPRIAL_TRACK"\n',
            "src/hyprial/b.py": 'Y = "HYPRIAL_TRACK"\n',
            "tests/x/test_a.py": 'assert read() == "HYPRIAL_TRACK"\n',
        },
    )

    assert identifiers.tree_clashes(root) == []


def test_a_clash_names_the_first_file_of_each_old_name(tmp_path: Path) -> None:
    root = _tree(
        tmp_path / "tree",
        {
            "src/hyprial/a.py": 'TRACK_A = "HYPRIAL_TRACK"\n',
            "src/hyprial/b.py": 'TRACK_B = "HARNESS_BRIDGE_TRACK"\n',
        },
    )

    (found,) = identifiers.tree_clashes(root)

    assert found.paths == ("src/hyprial/b.py", "src/hyprial/a.py")


@pytest.mark.parametrize(
    ("relative", "code"), CODE_FILES, ids=[case[0] for case in CODE_FILES]
)
def test_code_files_are_told_by_their_own_suffix(relative: str, code: bool) -> None:
    assert identifiers.is_code(relative) is code


CHANGELOG_HEAD = "# Changelog\n\nAll notable changes to hyprial.\n"
RELEASED = "## [0.5.5] - 2026-11-08\n\n- hyprial daemon 1\n"
RELEASED_EARLIER = "## [0.5.4] - 2026-11-01\n\n- HyprialOS\n"
UNRELEASED = "## [Unreleased]\n\n### Changed\n\n- the hyprial CLI\n"
HEAD_RENAMED = "# Changelog\n\nAll notable changes to mobe.\n"
UNRELEASED_RENAMED = UNRELEASED.replace("hyprial", "mobe")


def _renamed_changelog(tmp_path: Path, text: str) -> str:
    """``apply`` on a tree holding only ``text`` as its CHANGELOG; what it became."""

    root = _tree(tmp_path / "tree", {"CHANGELOG.md": text})
    _accepted(root, tmp_path)
    code, _ = _apply(root, tmp_path)
    assert code == 0
    return (root / "CHANGELOG.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("released", "unreleased_first"),
    (
        (RELEASED, False),
        (RELEASED, True),
        (RELEASED_EARLIER + RELEASED, False),
    ),
    ids=("unreleased below released", "unreleased above released", "unreleased last"),
)
def test_the_changelog_renames_its_preamble_and_unreleased_only(
    tmp_path: Path, released: str, unreleased_first: bool
) -> None:
    """The preamble and ``[Unreleased]`` rename wherever each of them sits.

    Found on the real tree 2026-12-03: the first implementation took
    everything above ``[Unreleased]`` as the preamble, and on this repository
    that heading sits below every released section, so 0.5.5.4 and earlier
    were rewritten against R6.  A released section is history (R6) and keeps
    its bytes whatever its position.
    """

    text = CHANGELOG_HEAD + (UNRELEASED + released if unreleased_first else released + UNRELEASED)
    expected = HEAD_RENAMED + (
        UNRELEASED_RENAMED + released if unreleased_first else released + UNRELEASED_RENAMED
    )

    assert _renamed_changelog(tmp_path, text) == expected


def test_a_changelog_without_unreleased_renames_its_preamble_and_keeps_its_sections(
    tmp_path: Path,
) -> None:
    """The preamble describes the file, not a release; it is live on its own."""

    assert _renamed_changelog(tmp_path, CHANGELOG_HEAD + RELEASED) == HEAD_RENAMED + RELEASED


def test_a_nested_unreleased_heading_does_not_start_the_live_section(tmp_path: Path) -> None:
    """``### [Unreleased]`` is section text; only ``## [Unreleased]`` counts."""

    after = _renamed_changelog(
        tmp_path, CHANGELOG_HEAD + "### [Unreleased]\n\n- hyprial\n" + RELEASED
    )

    assert after == HEAD_RENAMED + "### [Unreleased]\n\n- mobe\n" + RELEASED


def test_live_spans_of_another_file_are_the_whole_file() -> None:
    text = "## [Unreleased]\nhyprial"

    assert paths.live_spans(text, "docs/x.md") == [(0, len(text))]
    assert paths.live_spans("", "docs/x.md") == []


ALLOWLIST_DATA = (
    '{"schema": 1, "files": {}, "spans": {"docs/history.md": '
    '{"hyprial": {"count": 2, "categories": ["forgejo_hosts"]}}}, "released": {}}\n'
)
FORGEJO_HISTORY = {
    "docs/history.md": {
        "Hyprial": {"count": 1, "categories": ["forgejo_hosts"]},
        "hyprial": {"count": 2, "categories": ["forgejo_hosts"]},
    }
}
RENAMED_FILES: dict[str, str] = {
    "src/mobe/a.py": 'TRACK = "MOBE_TRACK"\n',
    "docs/history.md": "see code.hyprial.com/HyprialOS/hyprial/pull/1\n",
    paths.ALLOWLIST: ALLOWLIST_DATA,
}


def test_a_second_apply_on_a_renamed_tree_that_carries_its_allowlist_writes_nothing(
    tmp_path: Path,
) -> None:
    """Decision (2026-12-03): the allowlist is data about the rename and is excluded.

    The tool promises that a rerun on a renamed tree is a no-op. The allowlist
    spells the old names in its keys, so for the text rules it is a file that
    still holds them: on the real tree a second ``apply`` wanted to rewrite it
    and ``check`` reported its 443 names as residues (found 2026-12-03 when the
    re-measured manifest was tried on the renamed tree). Rewriting it would
    have left the gate with an allowlist that allows nothing.
    """

    root = _tree(tmp_path / "tree", RENAMED_FILES)
    before = _snapshot(root)

    code, output = _apply(root, tmp_path)
    checked, report = _run("check", root, tmp_path)

    assert (code, checked) == (0, 0), (output, report)
    assert "already carries the new name" in output
    assert "pending moves 0, pending rewrites 0, residues 0" in report
    assert _snapshot(root) == before


def test_the_allowlist_is_an_excluded_path_and_is_never_listed_as_exempt(
    tmp_path: Path,
) -> None:
    assert paths.is_excluded(paths.ALLOWLIST) is True

    root = _tree(tmp_path / "tree", RENAMED_FILES)
    target = tmp_path / "out" / "allowlist.json"
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = rename.main(
            ["allowlist", "--root", str(root), "--allowlist", str(target)]
        )

    assert code == 0, output.getvalue()
    listed = json.loads(target.read_text(encoding="utf-8"))
    assert paths.ALLOWLIST not in listed["files"]
    assert paths.ALLOWLIST not in listed["spans"]
    assert listed["spans"] == FORGEJO_HISTORY


MOVED_OUT = {
    "src/hyprial/a.py": 'X = "HYPRIAL_TRACK"\n',
    "src/hyprial/deep/b.py": 'Y = "HYPRIAL_HOME"\n',
    "docs/x.md": "run `hyprial agent list`\n",
}


def test_apply_removes_the_old_directories_that_its_moves_emptied(
    tmp_path: Path,
) -> None:
    """Decision (2026-12-03): a moved directory does not stay behind as a shell.

    ``git mv`` moves the files and leaves the directory. On an in-flight branch
    that runs the rename in place, ``src/hyprial`` stayed on disk with nothing
    in it: untracked, so no commit shows it, and in the way of import
    discovery, packaging and editors. The tool removes a directory only when
    the moves made it empty and it is empty now, walking up from the moved
    path and never past the repository root.
    """

    root = _tree(tmp_path / "tree", MOVED_OUT)
    _accepted(root, tmp_path)
    assert (root / "src" / "hyprial" / "deep").is_dir()

    code, output = _apply(root, tmp_path)

    assert code == 0, output
    assert (root / "src" / "mobe" / "a.py").is_file()
    assert (root / "src" / "mobe" / "deep" / "b.py").is_file()
    assert not (root / "src" / "hyprial").exists()
    assert (root / "src").is_dir()


def test_apply_leaves_an_old_directory_that_still_holds_something(
    tmp_path: Path,
) -> None:
    """An untracked file is never removed, so its directory stays.

    The shell that is left behind is then not empty and it is not the tool's
    to empty: the user sees it and decides.
    """

    root = _tree(tmp_path / "tree", MOVED_OUT)
    _accepted(root, tmp_path)
    untracked = root / "src" / "hyprial" / "__pycache__" / "a.cpython-312.pyc"
    untracked.parent.mkdir(parents=True)
    untracked.write_bytes(b"\x00untracked")
    tracked_kept = root / "src" / "hyprial" / "kept.txt"
    tracked_kept.write_text("excluded by nothing, but not moved\n", encoding="utf-8")
    subprocess.run(("git", "add", str(tracked_kept)), cwd=root, check=True, capture_output=True)

    code, output = _apply(root, tmp_path)

    assert code == 0, output
    assert untracked.read_bytes() == b"\x00untracked"
    assert (root / "src" / "hyprial").is_dir()


def test_a_directory_emptied_by_the_moves_is_removed_up_to_the_root_only(
    tmp_path: Path,
) -> None:
    """The walk stops at the repository root: the parent of the root is not ours."""

    root = _tree(tmp_path / "tree", {"hyprial/a.py": 'X = "HYPRIAL_TRACK"\n'})
    _accepted(root, tmp_path)
    outside = tmp_path / "hyprial"

    code, output = _apply(root, tmp_path)

    assert code == 0, output
    assert not (root / "hyprial").exists()
    assert root.is_dir()
    assert not outside.exists()
