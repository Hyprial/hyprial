"""Regression tests for local artifact admission and GitHub manifest replacement."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import zipfile
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "ci" / "attach_wheel_assets.py"


def _module():
    spec = importlib.util.spec_from_file_location("attach_wheel_assets", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env={k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_script_exists_and_compiles() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    compile(source, str(SCRIPT), "exec")


SHA = "1234567" + "0" * 33


def _args(directory, track="stable", version="0.5.5.5"):
    return ["--tag", track, "--source-sha", SHA, "--version", version,
            "--directory", str(directory), "--github-repo", "Hyprial/mobe"]


def test_missing_github_token_is_not_evaluable(tmp_path):
    done = _run(*_args(tmp_path))
    assert done.returncode == 2, done.stderr
    assert "missing GH_TOKEN" in done.stderr


def write_artifacts(directory, version, remote="https://github.com/Hyprial/mobe.git", commit=SHA):
    lines = []
    for platform in _module().PLATFORM_TAGS:
        name = f"mobe-{version}-cp312-abi3-{platform}.whl"
        path = directory / name
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mobe/_gui/release.json", json.dumps({
                "sourceRemote": remote, "sourceCommit": commit, "packageVersion": version,
            }))
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}\n")
    (directory / "SHA256SUMS").write_text("".join(lines))
    return path


@pytest.mark.parametrize(("track", "version"), [("stable", "0.5.5.5"), ("nightly", "0.5.5.5+g1234567")])
def test_dry_run_verifies_local_manifest_without_credentials(tmp_path, track, version):
    write_artifacts(tmp_path, version)
    done = _run(*_args(tmp_path, track, version), "--dry-run")
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("problem", ["source SHA", "remote", "hash", "missing", "unexpected", "sdist", "symlink"])
def test_reject_bad_artifacts_before_upload(monkeypatch, tmp_path, problem):
    module = _module()
    kwargs = {}
    if problem == "source SHA":
        kwargs["commit"] = SHA[:-1] + "f"
    if problem == "remote":
        kwargs["remote"] = "https://example.invalid/private.git"
    path = write_artifacts(tmp_path, "0.5.5.5", **kwargs)
    if problem == "hash":
        path.write_bytes(b"changed")
    if problem == "missing":
        path.unlink()
    if problem == "unexpected":
        (tmp_path / "unexpected.whl").touch()
    if problem == "sdist":
        (tmp_path / "mobe-0.5.5.5.tar.gz").touch()
    if problem == "symlink":
        source = path.rename(path.with_suffix(".source"))
        path.symlink_to(source)
    monkeypatch.setenv("GH_TOKEN", "fixture")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *_args(tmp_path)])
    monkeypatch.setattr(module, "_http", lambda *a, **kw: pytest.fail("GitHub called before validation"))
    assert module.main() == 1


@pytest.mark.parametrize("abi", ["py3-none", "cp312-abi3"])
def test_internal_plan_selects_exactly_five_wheels_and_sums(abi) -> None:
    module = _module()
    version = "0.5.5+g1234567"
    names = [f"mobe-{version}-{abi}-{tag}.whl" for tag in module.PLATFORM_TAGS]
    assert module.asset_plan(names, version) == (*sorted(names), "SHA256SUMS")


@pytest.mark.parametrize("problem", ["mixed", "unsupported", "duplicate", "unsafe"])
def test_asset_plan_refuses_abi_or_name_ambiguity(problem) -> None:
    module = _module()
    version = "0.5.5+g1234567"
    names = [f"mobe-{version}-cp312-abi3-{tag}.whl" for tag in module.PLATFORM_TAGS]
    if problem == "mixed":
        names[0] = names[0].replace("cp312-abi3", "py3-none")
    elif problem == "unsupported":
        names = [name.replace("cp312-abi3", "cp313-abi3") for name in names]
    elif problem == "duplicate":
        names[-1] = names[0]
    else:
        names[0] = "../" + names[0]
    with pytest.raises(module.WheelSetError):
        module.asset_plan(names, version)


def _complete_assets(module, version: str, *, canonical: bool = True, distribution="mobe"):
    import hashlib

    assets = []
    lines = []
    for index, platform in enumerate(module.PLATFORM_TAGS, 1):
        name = f"{distribution}-{version}-py3-none-{platform}.whl"
        body = f"wheel-{index}".encode()
        assets.append({"id": index, "name": name, "body": body})
        lines.append(f"{hashlib.sha256(body).hexdigest()}  {name}")
    manifest = ("\n".join(sorted(lines)) + "\n").encode()
    assets.append(
        {
            "id": 10,
            "name": "SHA256SUMS" if canonical else "SHA256SUMS.previous-10",
            "body": manifest,
        }
    )
    return assets, manifest


def test_second_pointer_rename_exhausts_retries_then_rolls_back(capsys) -> None:
    module = _module()
    assets, manifest = _complete_assets(module, "0.5.4+gold0000")
    old = assets[-1]
    staged = {"id": 20, "name": "SHA256SUMS.0.5.5+gnew0000", "body": manifest}
    attempts: list[tuple[int, str]] = []

    def rename(_repo, asset_id, name, _token, *, dry_run):
        attempts.append((asset_id, name))
        if asset_id == staged["id"]:
            return False
        next(asset for asset in [old, staged] if asset["id"] == asset_id)["name"] = name
        return True

    rc = module._swap_manifest_pointer(
        "Hyprial/mobe", old, staged, "token", dry_run=False,
        repair_command="repair-now", rename=rename, sleep=lambda _delay: None,
    )
    assert rc == 1
    assert old["name"] == "SHA256SUMS"
    assert attempts.count((20, "SHA256SUMS")) == module.NETWORK_RETRY_ATTEMPTS
    assert attempts[-1] == (10, "SHA256SUMS")
    assert "previous complete manifest was restored" in capsys.readouterr().err


def test_pointer_rename_and_rollback_failure_is_loud_and_preserves_assets(capsys) -> None:
    module = _module()
    assets, manifest = _complete_assets(module, "0.5.4+gold0000")
    old = assets[-1]
    staged = {"id": 20, "name": "SHA256SUMS.0.5.5+gnew0000", "body": manifest}
    original_ids = {asset["id"] for asset in [*assets, staged]}
    attempts: list[tuple[int, str]] = []

    def rename(_repo, asset_id, name, _token, *, dry_run):
        attempts.append((asset_id, name))
        if name == "SHA256SUMS.previous-10":
            old["name"] = name
            return True
        return False

    rc = module._swap_manifest_pointer(
        "Hyprial/mobe", old, staged, "token", dry_run=False,
        repair_command="repair-now", rename=rename, sleep=lambda _delay: None,
    )
    assert rc == 4
    assert {asset["id"] for asset in [*assets, staged]} == original_ids
    assert attempts.count((20, "SHA256SUMS")) == module.NETWORK_RETRY_ATTEMPTS
    assert attempts.count((10, "SHA256SUMS")) == module.NETWORK_RETRY_ATTEMPTS
    error = capsys.readouterr().err
    assert "SHA256SUMS.previous-10" in error
    assert "repair-now" in error
    assert "CANONICAL SHA256SUMS IS MISSING" in error


def test_first_pointer_rename_lost_responses_rolls_back_applied_change(capsys) -> None:
    module = _module()
    assets, manifest = _complete_assets(module, "0.5.4+gold0000")
    old = assets[-1]
    staged = {"id": 20, "name": "SHA256SUMS.0.5.5+gnew0000", "body": manifest}
    backup_name = "SHA256SUMS.previous-10"
    remote_old = dict(old)
    attempts: list[tuple[int, str]] = []

    def rename(_repo, asset_id, name, _token, *, dry_run):
        attempts.append((asset_id, name))
        if name == backup_name:
            # GitHub applied every PATCH, but every response was lost.
            remote_old["name"] = name
            return False
        remote_old["name"] = name
        return True

    def release(_repo, _tag, _token, *, dry_run):
        return {"assets": [remote_old, staged]}

    rc = module._swap_manifest_pointer(
        "Hyprial/mobe", old, staged, "token", tag="internal", dry_run=False,
        repair_command="repair-now", rename=rename, release=release,
        sleep=lambda _delay: None,
    )
    assert rc == 1
    assert remote_old["name"] == "SHA256SUMS"
    assert attempts.count((10, backup_name)) == module.NETWORK_RETRY_ATTEMPTS
    assert attempts[-1] == (10, "SHA256SUMS")
    assert not any(asset_id == 20 for asset_id, _name in attempts)
    assert "previous complete manifest was restored" in capsys.readouterr().err


def test_first_pointer_rename_lost_responses_and_rollback_failure_is_loud(capsys) -> None:
    module = _module()
    assets, manifest = _complete_assets(module, "0.5.4+gold0000")
    old = assets[-1]
    staged = {"id": 20, "name": "SHA256SUMS.0.5.5+gnew0000", "body": manifest}
    backup_name = "SHA256SUMS.previous-10"
    remote_old = dict(old)

    def rename(_repo, _asset_id, name, _token, *, dry_run):
        if name == backup_name:
            remote_old["name"] = name
        return False

    rc = module._swap_manifest_pointer(
        "Hyprial/mobe", old, staged, "token", tag="internal", dry_run=False,
        repair_command="repair-now", rename=rename,
        release=lambda *_args, **_kwargs: {"assets": [remote_old, staged]},
        sleep=lambda _delay: None,
    )
    assert rc == 4
    error = capsys.readouterr().err
    assert "CANONICAL SHA256SUMS IS MISSING" in error
    assert backup_name in error
    assert "repair-now" in error


def test_next_run_repairs_missing_canonical_from_newest_complete_manifest() -> None:
    module = _module()
    old_assets, _old_manifest = _complete_assets(
        module, "0.5.4+gold0000", canonical=False
    )
    new_assets, new_manifest = _complete_assets(
        module, "0.5.5+gnew0000", canonical=False
    )
    # Keep both complete wheel sets, but give the staged candidate the newest id.
    staged = {
        "id": 30,
        "name": "SHA256SUMS.0.5.5+gnew0000",
        "body": new_manifest,
    }
    assets = old_assets + new_assets[:-1] + [staged]
    renamed: list[tuple[int, str]] = []

    def body(asset, _token):
        return asset["body"]

    def rename(_repo, asset_id, name, _token, *, dry_run):
        renamed.append((asset_id, name))
        next(asset for asset in assets if asset["id"] == asset_id)["name"] = name
        return True

    assert module._repair_missing_manifest(
        assets, "Hyprial/mobe", "token", dry_run=False,
        repair_command="repair-now", asset_bytes=body, rename=rename,
        sleep=lambda _delay: None,
    )
    assert renamed == [(30, "SHA256SUMS")]
    canonical = next(asset for asset in assets if asset["name"] == "SHA256SUMS")
    assert canonical["body"] == new_manifest


def _asset_api(assets, uploads, renames):
    def http(url, *, method="GET", data=None, headers=None):
        from urllib.parse import parse_qs, urlsplit

        if "/releases/tags/" in url:
            return 200, json.dumps({"upload_url": "https://upload.invalid", "assets": [
                {k: v for k, v in item.items() if k != "body"} for item in assets
            ]}).encode(), {}
        if method == "POST":
            name = parse_qs(urlsplit(url).query)["name"][0]
            uploads.append(name)
            identity = max(item["id"] for item in assets) + 1
            asset = {"id": identity, "name": name, "url": f"https://asset.invalid/{identity}"}
            assets.append(dict(asset, body=data))
            return 201, json.dumps(asset).encode(), {}
        item = next(asset for asset in assets if asset["id"] == int(url.rsplit("/", 1)[-1]))
        if method == "DELETE":
            assets.remove(item)
            return 204, b"", {}
        if method == "PATCH":
            item["name"] = json.loads(data)["name"]
            renames.append((item["id"], item["name"]))
            return 200, b"{}", {}
        return 200, item["body"], {}

    return http


@pytest.mark.parametrize("case", [
    "complete", "missing-wheel", "damaged-wheel", "changed-manifest", "staged", "wrong-backup-id", "nightly",
])
def test_previous_stable_distribution_recovery(monkeypatch, tmp_path, case):
    module = _module()
    track = "nightly" if case == "nightly" else "stable"
    version = "0.5.5.5+g1234567" if track == "nightly" else "0.5.5.5"
    write_artifacts(tmp_path, version)
    remote, body = _complete_assets(module, "0.5.4", canonical=False, distribution="retired")
    backup = remote[-1]
    monkeypatch.setattr(module, "PREVIOUS_STABLE_MANIFEST_SHA256", hashlib.sha256(body).hexdigest())
    if case == "missing-wheel":
        remote.pop(0)
    if case == "damaged-wheel":
        remote[0]["body"] += b"changed"
    if case == "changed-manifest":
        backup["body"] = b"\n".join(reversed(body.splitlines())) + b"\n"
    if case == "staged":
        backup["name"] = "SHA256SUMS.0.5.4"
    if case == "wrong-backup-id":
        backup["name"] = "SHA256SUMS.previous-11"
    for item in remote:
        item["url"] = f"https://api.invalid/assets/{item['id']}"
    renames = []
    uploads = []
    monkeypatch.setenv("GH_TOKEN", "fixture")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *_args(tmp_path, track, version)])
    monkeypatch.setattr(module, "require_current_track", lambda *args: None)
    monkeypatch.setattr(module, "_http", _asset_api(remote, uploads, renames))
    result = module.main()
    if case == "complete":
        assert result == 0
        assert renames[0] == (backup["id"], "SHA256SUMS")
        assert {obj["name"]: obj["body"] for obj in remote} == {
            path.name: path.read_bytes() for path in tmp_path.iterdir()
        }
    else:
        assert result == 4
        assert not renames and not uploads


def test_main_reuses_exact_local_artifacts_on_retry(monkeypatch, tmp_path):
    module = _module()
    write_artifacts(tmp_path, "0.5.5.5")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *_args(tmp_path)])
    monkeypatch.setenv("GH_TOKEN", "fixture")
    monkeypatch.setattr(module, "require_current_track", lambda *args: None)
    assets = [
        {"id": 99, "name": "SHA256SUMS", "body": b"previous", "url": "https://asset.invalid/99"},
        {"id": 98, "name": "SHA256SUMS.0.4.0", "body": b"stale", "url": "https://asset.invalid/98"},
    ]
    uploads = []

    monkeypatch.setattr(module, "_http", _asset_api(assets, uploads, []))
    assert module.main() == 0
    assert "SHA256SUMS.0.4.0" not in {item["name"] for item in assets}
    assets.append({"id": 200, "name": "SHA256SUMS.0.4.1", "body": b"retry", "url": "https://asset.invalid/200"})
    assert module.main() == 0
    assert len(uploads) == 6
    assert {obj["name"]: obj["body"] for obj in assets} == {
        path.name: path.read_bytes() for path in tmp_path.iterdir()
    }
