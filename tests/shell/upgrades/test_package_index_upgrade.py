"""Upgrade entry points respect the installer that owns the active distribution."""

from __future__ import annotations

import json
from importlib.metadata import PathDistribution
from pathlib import Path

import pytest
from typer.testing import CliRunner

import mobe.cli.runtime.entry  # noqa: F401
from mobe.cli.commands.common.root import app
from mobe.cli.commands.upgrade import commands
from mobe.cli.commands.common.services import get_services
from mobe.core.app import updates


@pytest.fixture
def dist_info(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    info = tmp_path / "mobe-0.5.5.5.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: mobe\nVersion: 0.5.5.5\n")
    monkeypatch.setattr(
        updates.installation,
        "package_distribution",
        lambda name: PathDistribution(info),
    )
    monkeypatch.setenv("MOBE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return info


def forbid_upgrade(*args: object, **kwargs: object) -> None:
    pytest.fail("an index-managed install must return before entering the update path")


@pytest.mark.parametrize("stale_receipt", [False, True])
def test_index_install_prints_upgrade_command_before_init_or_resolution(
    dist_info, tmp_path, monkeypatch, stale_receipt
):
    if stale_receipt:
        receipt = tmp_path / "config/mobe/install.json"
        receipt.parent.mkdir(parents=True)
        receipt.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "install": {"method": "wheel", "installed_version": "0.5.5.5"},
                }
            )
        )
    monkeypatch.setattr(get_services(), "require_initialized_mobe_home", forbid_upgrade)
    monkeypatch.setattr(commands, "_resolve_upgrade_target", forbid_upgrade)
    monkeypatch.setattr(commands, "_run_upgrade_steps", forbid_upgrade)
    result = CliRunner().invoke(app, ["daemon", "upgrade", "--force"])
    assert result.exit_code == 0, result.exception
    assert result.stdout.strip() == "uv tool upgrade mobe"
    assert not (tmp_path / "home").exists()


def test_daemon_scheduler_child_records_index_upgrade_hint(
    dist_info, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "settings.json").write_text('{"autoUpgrade":true}')
    monkeypatch.setenv("MOBE_AUTOUPDATE_IN_PROCESS_CHILD", "1")
    monkeypatch.setattr(get_services(), "_perform_upgrade_and_report", forbid_upgrade)
    monkeypatch.setattr(get_services(), "_lark_auth_timer_check", forbid_upgrade)
    result = CliRunner().invoke(app, ["daemon", "upgrade", "run", "--json"])
    assert result.exit_code == 0, result.exception
    record = json.loads(result.stdout)
    assert record["ok"] and record["skipped"] and not record["upgraded"]
    assert record["skipReason"] == "uv tool upgrade mobe"
    assert record == json.loads((tmp_path / "state/autoupdate-last.json").read_text())


@pytest.mark.parametrize(
    "origin",
    [
        {
            "url": "file:///build/mobe-0.5.5.5-cp312-abi3-win_amd64.whl",
            "archive_info": {},
        },
        {"url": "file:///src/mobe", "dir_info": {"editable": True}},
        {
            "url": updates.OFFICIAL_GIT_URL,
            "vcs_info": {"vcs": "git", "commit_id": "1" * 40},
        },
    ],
)
def test_direct_wheel_editable_and_git_provenance_preserved(dist_info, origin):
    (dist_info / "direct_url.json").write_text(json.dumps(origin))
    installed = updates.read_installation()
    assert not installed.from_package_index
    assert installed.url == origin["url"]
