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
