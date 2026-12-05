"""Daemon-owned Claude launch files belong to one member generation."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from mobe.core.edge.adapters.harness import claude
from mobe.kernel import HarnessLaunchSpec, file_modes_are_significant


def prepare(tmp_path, *, member="editor", resume=None, args=(), **options):
    spec = HarnessLaunchSpec("claude", "team", False, member=member, cwd=str(tmp_path),
                             nickname="Editor", args=args, session_ref=resume, model="demo")
    inputs = dict(
        agent_id="agent-a", member=member, session_ref=resume or str(uuid4()),
        mode="resume" if resume else "fresh", config_digest="config-a",
        carrier_endpoint=tmp_path / f"{uuid4()}.sock", executable=tmp_path / "claude",
        cwd=tmp_path, mobe_home=tmp_path, state_dir=tmp_path / "state",
        mcp_module="fixture.channel", turn_pulse_module="fixture.pulse",
        allowed_tools=("mcp__mobe__harness_read",), disallowed_tools=("Bash",),
    )
    if overrides := options.pop("spec_changes", None):
        spec = replace(spec, **overrides)
    return claude.prepare_claude_terminal(spec, **(inputs | options))


def channel(launch):
    config = Path(launch.argv[launch.argv.index("--mcp-config") + 1])
    return json.loads(config.read_bytes())["mcpServers"]["mobe"]


def test_fresh_launch_pins_member_channel_and_authored_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ambient-test-value")
    relay = tmp_path / "editor.sock"
    launch = prepare(tmp_path, args=("--effort", "high"), plugin_dirs=(tmp_path / "plugin",),
                     carrier_endpoint=relay)
    argv = launch.argv
    assert argv[0] == str(tmp_path / "claude")
    assert argv[argv.index("--session-id") + 1] == launch.session_ref
    assert "--resume" not in argv
    assert argv[argv.index("--name") + 1] == "Editor"
    assert argv[argv.index("--model") + 1] == "demo"
    assert argv[argv.index("--effort") + 1] == "high"
    assert argv[argv.index("--plugin-dir") + 1] == str(tmp_path / "plugin")
    assert "--strict-mcp-config" in argv
    assert launch.cwd == tmp_path
    assert (launch.agent_id, launch.member, launch.config_digest) == ("agent-a", "editor", "config-a")
    assert launch.environment["MOBE_WORKER_ACTOR"] == "agent-a"
    ref_file = Path(launch.environment["MOBE_WORKER_SESSION_REF_FILE"])
    assert ref_file.read_text().strip() == launch.session_ref
    mcp = channel(launch)
    args = mcp["args"]
    assert args[args.index("--actor") + 1] == launch.agent_id
    assert args[args.index("--member") + 1] == "editor"
    assert args[args.index("--member-relay") + 1] == str(relay)
    assert args[args.index("--session-ref") + 1] == launch.session_ref
    assert mcp["env"]["MOBE_HOME"] == str(tmp_path)
    import hashlib

    credential = mcp["env"]["MOBE_MEMBER_REPORT_TOKEN"]
    assert len(credential) == 64
    assert (launch.directory / "member-report.sha256").read_bytes() == hashlib.sha256(credential.encode()).digest()
    assert credential not in repr((launch, argv, launch.environment, args))
    assert "--owner-pid" not in args and "--owner-identity" not in args
    settings_file = Path(argv[argv.index("--settings") + 1])
    settings = json.loads(settings_file.read_bytes())
    assert settings["permissions"] == {"allow": ["mcp__mobe__harness_read"], "deny": ["Bash"]}
    assert args[:3] == ["-m", "fixture.channel", "claude-channel"]
    expected_hooks = {
        "SessionStart": "fixture.channel", "StopFailure": "fixture.channel",
        "UserPromptSubmit": "fixture.pulse", "Stop": "fixture.pulse",
    }
    assert {event: groups[0]["hooks"][0]["args"][:2] for event, groups in settings["hooks"].items()} == {
        event: ["-m", module] for event, module in expected_hooks.items()
    }
    assert "ambient-test-value" not in repr((argv, launch.environment, mcp, settings))
    assert str(relay) not in repr((argv, launch.environment, launch))
    assert launch.directory == Path(argv[argv.index("--mcp-config") + 1]).parent
    assert launch.directory == settings_file.parent == ref_file.parent
    if file_modes_are_significant():
        assert launch.directory.stat().st_mode & 0o777 == 0o700
        assert all(path.stat().st_mode & 0o777 == 0o600 for path in launch.directory.iterdir())


def test_resume_keeps_ref_and_cleans_only_its_generation(tmp_path):
    relay = tmp_path / "owned-by-daemon.sock"
    relay.touch()
    first = prepare(tmp_path, carrier_endpoint=relay)
    replacement = prepare(tmp_path, resume=first.session_ref)
    sibling = prepare(tmp_path, member="author")
    assert len({first.directory, replacement.directory, sibling.directory}) == 3
    assert str(relay) not in channel(replacement)["args"]
    assert replacement.argv[replacement.argv.index("--resume") + 1] == first.session_ref
    assert "--session-id" not in replacement.argv
    first.cleanup()
    first.cleanup()
    assert not first.directory.exists()
    assert relay.exists()
    assert all(launch.directory.exists() for launch in (replacement, sibling))


@pytest.mark.parametrize("args", [("--session-id", "foreign"), ("--settings={}",),
    ("--mcp-config", '{"mcpServers":{}}'), ("--allowedTools", "Bash"),
    ("--permission-mode=bypassPermissions",), ("--dangerously-skip-permissions",)])
def test_launch_args_cannot_replace_managed_inputs(tmp_path, args):
    with pytest.raises(ValueError):
        prepare(tmp_path, args=args)
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize("overrides", [
    {"plugin_mcp_configs": (Path('{"env":{"TOKEN":"example"}}'),)},
    {"carrier_endpoint": Path("relative.sock")}, {"executable": Path("claude")},
    {"spec_changes": {"member": "sibling"}}, {"spec_changes": {"session_ref": str(uuid4())}},
    {"session_ref": "wrong"}, {"mode": "adopt"},
])
def test_refuses_invalid_inputs_before_writing_files(tmp_path, overrides):
    with pytest.raises(ValueError):
        prepare(tmp_path, **overrides)
    assert not (tmp_path / "state").exists()


def test_failed_preparation_cleans_only_incomplete_generation(tmp_path, monkeypatch):
    first = prepare(tmp_path)
    before = set((tmp_path / "state").rglob("*"))
    from mobe.core.edge.adapters.harness.claude import terminal

    write = terminal.write_private_file_atomic

    def fail_settings(path, data, **kwargs):
        if path.name == "settings.json":
            raise OSError("test write failure")
        return write(path, data, **kwargs)

    monkeypatch.setattr(terminal, "write_private_file_atomic", fail_settings)
    with pytest.raises(OSError, match="test write failure"):
        prepare(tmp_path, resume=first.session_ref)
    assert set((tmp_path / "state").rglob("*")) == before
