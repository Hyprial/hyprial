"""The first-seed ceiling and subsequent comparisons through the real checker."""

import subprocess
from collections import Counter

import pytest

from .test_pending_face_bypass import GATE
from .test_target_rules import path

MRULES = GATE.mrules
SOURCE = "mobe.cli.commands.probe"
TARGET = "mobe.core.domain.cells.kinds.user.store"
KERNEL = "mobe.kernel.impl.probe"
DEBT = "from " + TARGET + " import Token\n"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def commit(root):
    git(root, "add", ".")
    git(root, "-c", "user.name=Boundary Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--no-verify", "-qm", "fixture", "--allow-empty")
    return git(root, "rev-parse", "HEAD")


def write_source(root, module, body):
    source = root / path(module)
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(body)


def write_ledger(root, entries):
    ledger = MRULES.ledger_path(root)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(MRULES.render_ledger(entries))


@pytest.fixture
def seed_repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    unrelated = commit(tmp_path)
    for relative, text in MRULES.SCAFFOLD.items():
        source = tmp_path / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text)
    write_source(tmp_path, SOURCE, DEBT * 2)
    write_source(tmp_path, KERNEL, DEBT)
    write_source(tmp_path, TARGET, "Token = 1\nOther = 2\n")
    moved = "mobe.core.app.probe"
    write_source(tmp_path, moved, DEBT)
    first = commit(tmp_path)
    write_source(tmp_path, SOURCE, "\n" + DEBT * 2)
    write_source(tmp_path, "mobe.core.app.bootstrap.probe", DEBT)
    (tmp_path / path(moved)).unlink()
    integration = commit(tmp_path)
    monkeypatch.setattr(MRULES, "SEED_COMMIT", first)
    monkeypatch.setattr(MRULES, "SEED_BASE", integration)
    entries = MRULES.seed_entries(GATE.Audit(tmp_path).report())
    write_ledger(tmp_path, entries)
    return first, integration, unrelated, entries


def test_first_seed_uses_commit_contents_and_counts_duplicate_edges(tmp_path, seed_repo):
    first, integration, _, entries = seed_repo
    assert sum(row["count"] for row in entries if row["rule"] == "public-face-bypass") == 4
    assert MRULES.seed_moves(tmp_path) == {"mobe.core.app.probe": "mobe.core.app.bootstrap.probe"}
    assert sum(row.get("count", 1) for row in entries if row["rule"] == "reverse-domain") == 1
    assert any(row["rule"] == "M1/client-core" for row in entries)
    assert GATE.scan(tmp_path, integration)["status"] == "PASS"
    shallow = tmp_path.parent / "shallow"
    git(tmp_path, "clone", "-q", "--depth=1", tmp_path.as_uri(), str(shallow))
    git(shallow, "fetch", "-q", "--depth=1", "origin", first)
    write_ledger(shallow, entries)
    assert GATE.scan(shallow, integration)["status"] == "PASS"


@pytest.mark.parametrize("mutation", ["remove", "add", "selector", "multiplicity", "reason"])
def test_first_seed_rejects_ledger_mutations(tmp_path, seed_repo, mutation):
    _, integration, _, entries = seed_repo
    edge = next(row for row in entries if row["rule"] == "public-face-bypass" and row["source"] == SOURCE)
    if mutation == "remove":
        entries.remove(edge)
    elif mutation == "add":
        entries.append({**edge, "source": SOURCE + "_new"})
    elif mutation == "selector":
        edge["forbidden"] = edge["forbidden"].replace("Token", "Other")
    elif mutation == "multiplicity":
        edge["count"] += 1
    else:
        edge["reason"] = "fixture changed the authorization"
    write_ledger(tmp_path, entries)
    assert GATE.scan(tmp_path, integration)["status"] == "FAIL"


def test_first_seed_rejects_live_and_ledger_deletion_together(tmp_path, seed_repo):
    _, integration, _, _ = seed_repo
    write_source(tmp_path, SOURCE, DEBT)
    write_ledger(tmp_path, MRULES.seed_entries(GATE.Audit(tmp_path).report()))
    missing, = GATE.scan(tmp_path, integration)["violations"]
    assert (missing["kind"], missing["rule"], missing["count"]) == ("seed-missing", "public-face-bypass", 1)


def test_first_seed_rejects_later_edges_even_when_added_to_ledger(tmp_path, seed_repo):
    _, integration, _, _ = seed_repo
    write_source(tmp_path, SOURCE, DEBT * 2 + DEBT.replace("Token", "Other"))
    report = GATE.scan(tmp_path, integration)
    assert [row["kind"] for row in report["violations"]] == ["public-face-bypass"]
    write_ledger(tmp_path, MRULES.seed_entries(GATE.Audit(tmp_path).report()))
    assert [row["kind"] for row in GATE.scan(tmp_path, integration)["violations"]] == ["ledger-growth"]


def test_normal_base_reports_stale_multiplicity_and_reviewed_decrease(tmp_path, seed_repo):
    seeded = commit(tmp_path)
    write_source(tmp_path, SOURCE, DEBT)
    assert [row["kind"] for row in GATE.scan(tmp_path, seeded)["violations"]] == ["stale-module-boundary"]
    write_ledger(tmp_path, MRULES.seed_entries(GATE.Audit(tmp_path).report()))
    report = GATE.scan(tmp_path, seeded)
    assert report["status"] == "PASS"
    assert report["baseline"]["removed"] == {"public-face-bypass": 1}


@pytest.mark.parametrize("rule", ["public-face-bypass", "reverse-domain"])
def test_normal_base_rejects_growth_even_when_ledger_matches_scan(tmp_path, seed_repo, rule):
    seeded = commit(tmp_path)
    module = SOURCE if rule == "public-face-bypass" else KERNEL
    existing = (tmp_path / path(module)).read_text()
    write_source(tmp_path, module, existing + DEBT)
    write_ledger(tmp_path, MRULES.seed_entries(GATE.Audit(tmp_path).report()))
    kinds = Counter(row["rule"] for row in GATE.scan(tmp_path, seeded)["violations"] if row["kind"] == "ledger-growth")
    assert kinds[rule] == 1


def test_invalid_or_absent_base_fails_closed(tmp_path, seed_repo):
    first, _, unrelated, entries = seed_repo
    for bad in (first[:12], "HEAD", "0" * 40, "f" * 40, unrelated):
        assert GATE.scan(tmp_path, bad)["violations"][0]["kind"] == MRULES.INVALID_LEDGER
    MRULES.ledger_path(tmp_path).write_text("{}")
    malformed = commit(tmp_path)
    write_ledger(tmp_path, entries)
    assert GATE.scan(tmp_path, malformed)["violations"][0]["kind"] == MRULES.INVALID_LEDGER
    MRULES.ledger_path(tmp_path).unlink()
    assert GATE.scan(tmp_path, first)["violations"][0]["kind"] == MRULES.INVALID_LEDGER


def test_empty_product_and_unknown_module_are_rejected(tmp_path, seed_repo):
    _, integration, _, _ = seed_repo
    write_source(tmp_path, "mobe.core.unknown", "")
    assert "unmapped-logical-module" in {row["kind"] for row in GATE.scan(tmp_path, integration)["violations"]}
    (tmp_path / "src/mobe").rename(tmp_path / "moved")
    assert "missing-product-root" in {row["kind"] for row in GATE.scan(tmp_path, integration)["violations"]}
