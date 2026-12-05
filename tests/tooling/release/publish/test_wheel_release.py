"""Check the provenance boundary between native builds and the stable writer."""
from __future__ import annotations

import json
import re
import runpy
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
SHA = "a" * 40
REPO = "owner/mobe"


def run_receipt():
    return {
        "id": 271,
        "path": ".github/workflows/wheel-release.yml",
        "head_branch": "dev",
        "head_sha": SHA,
        "event": "workflow_dispatch",
        "head_repository": {"full_name": REPO},
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 3,
        "display_title": f"wheel-release stable {SHA} dry_run=true",
    }


def checked_attempt(document):
    code = runpy.run_path(str(ROOT / "scripts/ci/wheel_release_run.py"))
    return code["staged_attempt"](document, 271, REPO, "stable", SHA)


def test_accepted_candidate_names_the_exact_run_attempt():
    assert checked_attempt(run_receipt()) == 3


def test_manylinux_builder_copies_uv_from_the_pinned_upstream_image():
    flow = yaml.safe_load((ROOT / ".github/workflows/wheel-release.yml").read_text())
    version = re.escape(flow["env"]["UV_VERSION"])
    dockerfile = (ROOT / "scripts/build/wheel-manylinux.Dockerfile").read_text()
    assert re.search(rf"^FROM ghcr\.io/astral-sh/uv:{version}@sha256:[0-9a-f]{{64}} AS uv$", dockerfile, re.M)
    assert "COPY --from=uv /uv /opt/uv/bin/uv" in dockerfile
    assert 'ENV PATH="/opt/uv/bin:' in dockerfile


def test_manylinux_uses_the_container_uv_instead_of_the_host_binary():
    command = (ROOT / "scripts/build/wheel-manylinux.sh").read_text()
    assert "command -v uv" not in command
    assert not re.search(r"-v[^\n]*:/usr/local/bin/uv", command)
    assert 'test "$(getconf GNU_LIBC_VERSION)" = "glibc 2.17"' in command
    assert '''test "$(uv --version | cut -d" " -f2)" = "$UV_VERSION"''' in command


@pytest.mark.parametrize(("field", "wrong"), [
    ("path", ".github/workflows/gate.yml"),
    ("head_branch", "test/branch"),
    ("event", "pull_request"),
    ("head_repository", {"full_name": "fork/mobe"}),
    ("conclusion", "failure"),
    ("status", "in_progress"),
    ("display_title", f"wheel-release nightly {SHA} dry_run=true"),
    ("display_title", f"wheel-release stable {SHA} dry_run=false"),
    ("display_title", f"wheel-release stable {'b' * 40} dry_run=true"),
    ("id", 272),
    ("run_attempt", 0),
])
def test_other_run_cannot_supply_stable_bytes(field, wrong):
    with pytest.raises(ValueError):
        checked_attempt({**run_receipt(), field: wrong})


def test_release_builds_five_native_platforms_and_promotes_verified_artifact():
    jobs = yaml.safe_load((ROOT / ".github/workflows/wheel-release.yml").read_text())["jobs"]
    rows = jobs["build"]["strategy"]["matrix"]["include"]
    assert {(r["runner"], r["target"]) for r in rows} == {
        ("macos-15", "darwin/arm64"), ("macos-15-intel", "darwin/amd64"),
        ("ubuntu-24.04", "linux/amd64"), ("ubuntu-24.04-arm", "linux/arm64"),
        ("windows-2025", "windows/amd64"),
    }
    assert len(rows) == 5
    assert all("@sha256:" in r["image"] for r in rows if r["target"].startswith("linux/"))
    assert jobs["publish"]["concurrency"]["group"] == "mobe-r2-publication"
    assert jobs["publish"]["concurrency"]["queue"] == "max"
    assert not jobs["publish"]["concurrency"]["cancel-in-progress"]
    steps = jobs["publish"]["steps"]
    download, = (s for s in steps if "actions/download-artifact@" in s.get("uses", ""))
    assert download["with"]["run-id"] == "${{ inputs.staged_run_id }}"
    assert "inputs.dry_run" in jobs["build"]["if"] and "!inputs.dry_run" in jobs["publish"]["if"]
    assert not any("build-wheel.sh" in s.get("run", "") for s in steps)


@pytest.fixture
def wheel_set(tmp_path, monkeypatch):
    from tests.shell.packaging.native_engine.test_stage import _elf

    version = "0.5.5.5"
    monkeypatch.setenv("SOURCE_SHA", SHA)
    monkeypatch.setenv("MOBE_TAILCAT_WHEEL_VERSION", version)
    targets = runpy.run_path(str(ROOT / "scripts/ci/verify_tailcat_wheels.py"))["TARGETS"]

    def create(source=SHA, needed=("libc.so.6",), symbols=("GLIBC_2.17",)):
        for target, (tag, tailcat, *_rest) in targets.items():
            path = tmp_path / f"mobe-{version}-cp312-abi3-{tag}.whl"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("mobe/_gui/release.json", json.dumps({"sourceCommit": source}))
                if target.startswith("linux/"):
                    data = _elf(list(needed), list(symbols))
                    archive.writestr("mobe/_core/actors.abi3.so", data)
                    archive.writestr(tailcat, data)
        return runpy.run_path(str(ROOT / "scripts/ci/wheel_release_run.py"))["manifest"]
    return create


def test_staged_manifest_detects_changed_wheel_bytes(tmp_path, wheel_set):
    verify = wheel_set()
    verify(tmp_path, True)
    verify(tmp_path, False)
    with next(tmp_path.glob("*.whl")).open("ab") as wheel:
        wheel.write(b"changed")
    with pytest.raises(ValueError, match="SHA256SUMS"):
        verify(tmp_path, False)


@pytest.mark.parametrize(("inputs", "reason"), [
    ({"source": "b" * 40}, "sourceCommit"),
    ({"needed": ["libpython3.12.so"]}, "links libpython"),
    ({"symbols": ["GLIBC_2.28"]}, "needs GLIBC_2.28"),
])
def test_candidate_rejects_mixed_source_or_linux_abi(tmp_path, wheel_set, inputs, reason):
    verify = wheel_set(**inputs)
    with pytest.raises((ValueError, RuntimeError), match=reason):
        verify(tmp_path, True)
