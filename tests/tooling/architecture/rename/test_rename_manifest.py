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
from impl import engine, manifest, paths, rules  # noqa: E402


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
