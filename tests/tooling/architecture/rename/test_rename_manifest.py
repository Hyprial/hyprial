"""The rename manifest describes the tool that will run, and carries its evidence.

Decision record (owner Allen, 2026-12-03, task brief deliverable 1): the
manifest is machine readable and holds the rules, each rule's expected match
count, the excluded paths, the protected patterns and the human judgements.
- The description of the tool is exported from the code, so it cannot drift
  from what ``apply`` runs.  A manifest written by another version of the tool
  is refused before anything is written.
- The judgements are the one part no code derives.  Every category a judgement
  names must exist in the rule table, or the judgement would silently keep
  nothing; and what it keeps is measured, never asserted.
- The allowlist (task brief deliverable 3) is the residue report of the
  finished rename in the form the anti-regression gate reads.  It is written
  by the same tool from the same protections, so the gate cannot disagree with
  what the rename kept.  The gate is loaded here as a module of its own and
  run on what the tool wrote: the two are proved to agree, in both directions.
"""

from __future__ import annotations

import contextlib
import importlib.util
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
from impl import allowlist, engine, manifest, paths, rules  # noqa: E402

GATE = ROOT / "scripts" / "verify" / "check_mobe_merge_residuals.py"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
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


def test_every_rule_is_in_the_manifest_in_order() -> None:
    described = manifest.describe()["rules"]

    assert [(item["name"], item["replacement"]) for item in described] == [
        (name, replacement) for name, _, replacement in rules.RULES
    ]
    assert [item["pattern"] for item in described] == [
        pattern.pattern for _, pattern, _ in rules.RULES
    ]


def test_every_protection_and_exclusion_is_in_the_manifest() -> None:
    described = manifest.describe()

    patterns = described["protected_patterns"]
    file_scoped = [item for item in patterns if "file" in item]

    assert [item["category"] for item in patterns[: len(rules._PROTECTED)]] == [
        category for category, _ in rules._PROTECTED
    ]
    assert {item["file"]: item["category"] for item in file_scoped} == {
        relative: category for relative, (category, _) in rules.FILE_PROTECTED.items()
    }
    assert described["excluded_paths"]["files"] == sorted(paths.EXCLUDED_FILES)
    assert described["excluded_paths"]["tool_tests"] == sorted(paths.TOOL_TESTS)
    assert described["excluded_paths"]["roots"] == list(
        paths.EXCLUDED_ROOTS + paths.SHA_PINNED_SNAPSHOTS
    )
    assert described["excluded_paths"]["lock_files"] == sorted(engine.LOCK_FILES)
    assert described["directory_moves"] == [
        {"from": old, "to": new} for old, new in paths.DIRECTORY_MOVES
    ]
    assert described["pre_rules"][1]["scope"] == sorted(rules.ISSUER_FILES)


def test_a_manifest_of_the_current_tool_is_not_stale() -> None:
    assert manifest.stale(manifest.describe()) == []


@pytest.mark.parametrize("section", manifest.TOOL_SECTIONS)
def test_a_changed_section_is_reported_as_stale(section: str) -> None:
    data = json.loads(json.dumps(manifest.describe()))
    data[section] = {} if isinstance(data[section], dict) else []

    assert manifest.stale(data) == [section]


def test_every_category_a_judgement_names_exists() -> None:
    """A judgement that names a category the rule table lacks keeps nothing, silently."""

    categories = (
        {category for category, _ in rules._PROTECTED}
        | {category for category, _ in rules.FILE_PROTECTED.values()}
        | {manifest.NAMESPACE_VIEW}
    )
    entries = [*manifest.JUDGEMENTS, *manifest.RULE_DECISIONS]

    for entry in entries:
        unknown = set(entry["kept_by"]) - categories
        assert not unknown, (entry["id"], unknown)
    ids = [entry["id"] for entry in entries]
    assert len(ids) == len(set(ids))
    assert {entry["kind"] for entry in manifest.judgements({})} == {
        "human_judgement",
        "rule_decision",
    }


def test_judgements_are_told_apart_from_rule_decisions() -> None:
    entries = manifest.judgements({})

    assert {entry["kind"] for entry in entries} == {"human_judgement", "rule_decision"}
    assert all(entry["kept"] == {} for entry in entries)
    assert all(
        {"id", "question", "authority", "result"} <= set(entry) for entry in entries
    )


KEPT_TREE: dict[str, str] = {
    "README.md": "Built by [Hyprial](https://www.hyprial.com/)\n",
    "edge/hyprial-dl/wrangler.toml": 'name = "hyprial-dl"\nbucket_name = "hyprial-releases"\n',
    "GLOSSARY.md": "| Hyprial | company | not the product |\n| run | hyprial doctor |\n",
    "src/hyprial/identity/impl/device/binding/profile.py": 'NS = "https://auth.hyprial.com/transport/binding/"\n',
    "docs/x.md": "issuer https://auth.hyprial.com/transport/tailnet-association/v1/sha256/x\n",
    "src/hyprial/daemon/impl/configuration/jobs.py": 'LABEL = "com.hyprial.daemon"\n',
}


def test_kept_counts_what_each_protection_holds_on_the_tree(tmp_path: Path) -> None:
    root = _tree(tmp_path / "tree", KEPT_TREE)

    kept = manifest.kept(root)

    assert kept["deployed_infrastructure"]["spans"] == 2
    assert kept["deployed_infrastructure"]["files"] == 1
    assert kept["glossary_company_entry"]["spans"] == 1
    assert kept["historical_label"]["spellings"] == {"com.hyprial.daemon": 1}
    assert kept["company_byline"]["spans"] == 1
    assert kept[manifest.NAMESPACE_VIEW]["spans"] == 2
    assert kept[manifest.NAMESPACE_VIEW]["files"] == 2
    assert kept[manifest.NAMESPACE_VIEW]["spellings"] == {"auth.hyprial.com": 2}


def test_kept_counts_the_same_before_the_moves_as_after_them(tmp_path: Path) -> None:
    """A protection listed by the path a file takes after the moves must already
    hold on the unrenamed tree, where the file still sits under its old path.

    ``plan`` measures before the moves; if the protection only held after
    them, the manifest would record the two deployed lines as renamed.
    """

    moved_tree = dict(KEPT_TREE)
    moved_tree["edge/mobe-dl/wrangler.toml"] = moved_tree.pop(
        "edge/hyprial-dl/wrangler.toml"
    )
    moved_tree["src/mobe/identity/impl/device/binding/profile.py"] = moved_tree.pop(
        "src/hyprial/identity/impl/device/binding/profile.py"
    )
    moved_tree["src/mobe/daemon/impl/configuration/jobs.py"] = moved_tree.pop(
        "src/hyprial/daemon/impl/configuration/jobs.py"
    )
    before = manifest.kept(_tree(tmp_path / "before", KEPT_TREE))
    after = manifest.kept(_tree(tmp_path / "after", moved_tree))

    assert before == after
    assert before["deployed_infrastructure"]["spans"] == 2
    assert before[manifest.NAMESPACE_VIEW]["spans"] == 2


def test_a_judgement_keeps_nothing_on_a_tree_that_no_longer_holds_it(
    tmp_path: Path,
) -> None:
    root = _tree(tmp_path / "tree", {"README.md": "no old name here\n"})

    entries = manifest.judgements(manifest.kept(root))

    assert {entry["id"]: entry["kept"] for entry in entries} == {
        entry["id"]: {} for entry in entries
    }


def test_apply_refuses_a_manifest_written_by_another_tool(tmp_path: Path) -> None:
    root = _tree(tmp_path / "tree", {"src/hyprial/a.py": 'X = "hyprial"\n'})
    target = tmp_path / "manifest" / "rename_manifest.json"
    target.parent.mkdir(parents=True)
    data = manifest.describe()
    data["schema_version"] = manifest.SCHEMA_VERSION
    data["expected_counts"] = dict(engine.survey(root).counts)
    data["rules"] = data["rules"][:1]
    manifest.save(target, data)
    before = (root / "src/hyprial/a.py").read_bytes()

    with contextlib.redirect_stdout(io.StringIO()) as output:
        code = rename.main(
            [
                "apply",
                "--root",
                str(root),
                "--manifest",
                str(target),
                "--report",
                str(tmp_path / "r.json"),
            ]
        )

    assert code == 5
    assert "STALE rules" in output.getvalue()
    assert "nothing was written" in output.getvalue()
    assert (root / "src/hyprial/a.py").read_bytes() == before


def test_plan_accept_counts_writes_the_whole_manifest(tmp_path: Path) -> None:
    root = _tree(tmp_path / "tree", {"src/hyprial/a.py": 'X = "HYPRIAL_HOME"\n'})
    target = tmp_path / "manifest" / "rename_manifest.json"

    with contextlib.redirect_stdout(io.StringIO()):
        code = rename.main(
            [
                "plan",
                "--root",
                str(root),
                "--manifest",
                str(target),
                "--report",
                str(tmp_path / "r.json"),
                "--accept-counts",
            ]
        )

    assert code == 0
    written = manifest.load(target)
    assert manifest.stale(written) == []
    assert written["expected_counts"]["env_upper"] == 1
    assert (
        written["measured_on"]["head"] == engine._git(root, "rev-parse", "HEAD").strip()
    )
    assert {entry["id"] for entry in written["judgements"]} == {
        entry["id"] for entry in (*manifest.JUDGEMENTS, *manifest.RULE_DECISIONS)
    }
    assert all(entry["kept"] == {} for entry in written["judgements"])


RENAMED = {
    "src/mobe/a.py": "HOME = 'mobe'\n",
    "GLOSSARY.md": "| Hyprial | the company |\n| mobe | the product |\n",
    "docs/x.md": "see https://auth.hyprial.com and Hyprial/mobe\n",
    "gui/evidence/run/1.log": "hyprial started\n",
    "src/mobe/uv.lock": 'name = "mobe"\n',
}


def _renamed(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    return _tree(tmp_path, {**RENAMED, **(extra or {})})


def test_the_allowlist_lists_what_is_kept_and_where(tmp_path: Path) -> None:
    """Exempt files with a reason, protected files by spelling, nothing else."""

    data = allowlist.build(_renamed(tmp_path))

    assert data["schema"] == allowlist.SCHEMA
    assert data["files"] == {
        "gui/evidence/run/1.log": "append-only evidence (R6)",
    }
    assert data["spans"] == {
        "GLOSSARY.md": {"Hyprial": {"count": 1, "categories": ["glossary_company_entry"]}},
        "docs/x.md": {
            "hyprial": {"count": 1, "categories": ["company_domain"]},
            "Hyprial": {"count": 1, "categories": ["github_org"]},
        },
    }
    assert data["released"] == {}


def test_an_old_name_nothing_protects_stops_the_allowlist(tmp_path: Path) -> None:
    """The allowlist never records what the rename missed."""

    with pytest.raises(ValueError, match=r"b\.py holds 'HYPRIAL' outside every"):
        allowlist.build(_renamed(tmp_path, {"src/mobe/b.py": "X = 'HYPRIAL_HOME'\n"}))


def test_a_lock_file_with_an_old_name_stops_the_allowlist(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="lock file src/mobe/uv.lock still holds"):
        allowlist.build(_renamed(tmp_path, {"src/mobe/uv.lock": 'name = "hyprial"\n'}))


def test_the_allowlist_never_lists_itself(tmp_path: Path) -> None:
    """A rerun on a tree that already carries the file does not read it as content."""

    root = _renamed(tmp_path)
    written = allowlist.write(root)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)

    assert written == root / allowlist.ALLOWLIST_PATH

    again = allowlist.build(root)

    assert again == allowlist.build(_renamed(tmp_path / "fresh"))
    assert allowlist.ALLOWLIST_PATH not in again["files"]
    assert allowlist.ALLOWLIST_PATH not in again["spans"]


def _gate(root: Path, monkeypatch: pytest.MonkeyPatch) -> object:
    """The anti-regression gate, rooted at ``root`` instead of the repository."""

    spec = importlib.util.spec_from_file_location("_residual_guard", GATE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    monkeypatch.setattr(module, "ROOT", root)
    return module


def test_the_gate_passes_on_what_the_tool_wrote(tmp_path: Path, monkeypatch) -> None:
    """The allowlist is written by the tool and read by the gate, with nothing between."""

    root = _renamed(tmp_path)
    allowlist.write(root)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    gate = _gate(root, monkeypatch)

    assert gate.main([]) == 0


def test_the_gate_fails_on_the_same_tree_with_one_name_added(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """The control of the case above: a residue the tool did not allow fails the gate."""

    root = _renamed(tmp_path)
    allowlist.write(root)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    gate = _gate(root, monkeypatch)
    (root / "src/mobe/new.py").write_text("from hyprial.kernel import listen\n", encoding="utf-8")

    assert gate.main([]) == 1
    assert "RESIDUE src/mobe/new.py:1 hyprial: not in the allowlist" in capsys.readouterr().out


CHANGELOG_LIVE = "# Changelog\n\nAll notable changes to mobe.\n"
CHANGELOG_RELEASED = "## [0.5.5] - 2026-11-08\n\n- the hyprial daemon, HYPRIAL_HOME\n"


def _changelog_tree(tmp_path: Path) -> Path:
    return _renamed(
        tmp_path, {"CHANGELOG.md": CHANGELOG_LIVE + CHANGELOG_RELEASED}
    )


def test_released_changelog_sections_are_counted_apart_and_the_gate_accepts_them(
    tmp_path: Path, monkeypatch
) -> None:
    root = _changelog_tree(tmp_path)

    data = allowlist.build(root)

    assert data["released"] == {"CHANGELOG.md": {"hyprial": 1, "HYPRIAL": 1}}
    assert "CHANGELOG.md" not in data["spans"]
    allowlist.write(root)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    assert _gate(root, monkeypatch).main([]) == 0


def test_an_old_name_in_the_live_part_of_the_changelog_is_not_released(
    tmp_path: Path,
) -> None:
    """The preamble and ``[Unreleased]`` are live; a released count cannot cover them."""

    root = _changelog_tree(tmp_path)
    (root / "CHANGELOG.md").write_text(
        CHANGELOG_LIVE + "### Changed\n\n- back to hyprial\n" + CHANGELOG_RELEASED,
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"CHANGELOG\.md holds 'hyprial' outside every"):
        allowlist.build(root)


def test_the_gate_and_the_tool_match_the_same_old_names() -> None:
    """One token for both, so nothing the tool renames is invisible to the gate."""

    gate = _gate(ROOT, pytest.MonkeyPatch())

    assert gate.OLD_NAME.pattern == rules.OLD_TOKEN.pattern


CHANGELOG_TEXTS = (
    "",
    "# Changelog\n\nAll notable changes.\n",
    "# Changelog\n\n" + CHANGELOG_RELEASED,
    CHANGELOG_LIVE + "## [Unreleased]\n\n- x\n" + CHANGELOG_RELEASED,
    CHANGELOG_LIVE + CHANGELOG_RELEASED + "## [Unreleased]\n\n- x\n",
    "## [Unreleased]\n- x\n",
    "### [Unreleased]\n- x\n## [0.1]\n",
    (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"),
)


@pytest.mark.parametrize("text", CHANGELOG_TEXTS, ids=range(len(CHANGELOG_TEXTS)))
def test_the_gate_splits_the_changelog_where_the_tool_splits_it(text: str) -> None:
    """The gate has a splitter of its own; on every shape it must equal the tool's."""

    gate = _gate(ROOT, pytest.MonkeyPatch())

    assert gate.live_spans(text, "CHANGELOG.md") == paths.live_spans(text, "CHANGELOG.md")
    assert gate.live_spans(text, "docs/x.md") == paths.live_spans(text, "docs/x.md")


def test_the_allowlist_command_writes_the_file_next_to_the_gate(
    tmp_path: Path, capsys
) -> None:
    root = _renamed(tmp_path)
    target = tmp_path / "out" / "mobe_rename_allowlist.json"

    assert rename.main(["allowlist", "--root", str(root), "--allowlist", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == allowlist.render(allowlist.build(root))
    assert "files exempt" in capsys.readouterr().out


def test_the_allowlist_command_refuses_a_tree_that_is_not_ready(
    tmp_path: Path, capsys
) -> None:
    root = _renamed(tmp_path, {"src/mobe/b.py": "X = 'HYPRIAL_HOME'\n"})
    target = tmp_path / "out" / "mobe_rename_allowlist.json"

    assert rename.main(["allowlist", "--root", str(root), "--allowlist", str(target)]) == 1
    assert "is not ready for an allowlist" in capsys.readouterr().out
    assert not target.exists()
