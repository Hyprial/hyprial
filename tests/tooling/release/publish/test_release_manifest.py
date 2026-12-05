import hashlib
from pathlib import Path

import pytest


@pytest.fixture
def verify_manifest(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts/ci"))
    from stable_release import verify_manifest
    return verify_manifest


def test_manifest_is_bound_to_each_filename_and_exact_bytes(tmp_path, verify_manifest):
    wheel = tmp_path / "mobe-1-cp312-abi3-win_amd64.whl"
    wheel.write_bytes(b"wheel")
    row = f"{hashlib.sha256(b'wheel').hexdigest()}  {wheel.name}\n"
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(row)
    verify_manifest(sums, [wheel])
    for bad in (row * 2, row.replace(wheel.name, "../other.whl"), "", row.replace(row[:64], "0" * 64)):
        sums.write_text(bad)
        with pytest.raises(ValueError):
            verify_manifest(sums, [wheel])


@pytest.mark.parametrize("failure", ["none", "sdist", "moving-tag"])
def test_complete_stage_is_verified_again_after_approval(tmp_path, monkeypatch, failure):
    from tests.tooling.ci.tailcat_wheel.test_verify import TARGETS, write_wheel

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts/ci"))
    import stable_release

    version, sha = "0.5.5.5", "a" * 40
    resolved = iter([sha, "b" * 40 if failure == "moving-tag" else sha])
    monkeypatch.setattr(stable_release, "resolve", lambda tag: next(resolved))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    wheels = [write_wheel(tmp_path, target, version=version, commit=sha, abi="cp312-abi3") for target in TARGETS]
    rows = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in wheels]
    (tmp_path / "SHA256SUMS").write_text("".join(rows))
    if failure == "sdist":
        (tmp_path / "mobe-0.5.5.5.tar.gz").touch()
    if failure == "none":
        assert stable_release.verify_release("v" + version, tmp_path, False) == sha
    else:
        with pytest.raises(ValueError, match="unexpected file|stable moved"):
            stable_release.verify_release("v" + version, tmp_path, False)
