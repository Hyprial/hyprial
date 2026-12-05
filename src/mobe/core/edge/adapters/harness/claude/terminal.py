"""Prepare one private Claude TUI generation from daemon-provided launch inputs."""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from uuid import UUID

from mobe.kernel import (
    HarnessLaunchSpec,
    child_state_environment,
    merge_harness_launch_args,
    secure_private_directory,
    validate_harness_launch_args,
    write_private_file_atomic,
)

_MANAGED_OPTIONS = frozenset({
    "--allowed-tools", "--allowedTools", "--dangerously-load-development-channels",
    "--dangerously-skip-permissions", "--disallowed-tools", "--disallowedTools",
    "--mcp-config", "--permission-mode", "--plugin-dir", "--setting-sources",
    "--settings", "--strict-mcp-config",
})
_CHANNEL_PROMPT = (
    "Harness Network is connected through the mobe MCP server. When a Harness channel "
    "notification arrives, call harness_read and handle pending messages in FIFO order. "
    "Use harness_reply for requests and harness_ack when no reply is required. "
    "Read the message body from harness_read."
)


@dataclass(frozen=True, slots=True)
class PreparedClaudeTerminal:
    agent_id: str
    member: str
    session_ref: str
    config_digest: str
    argv: tuple[str, ...] = field(repr=False)
    cwd: Path = field(repr=False)
    environment: dict[str, str] = field(repr=False)
    directory: Path = field(repr=False)

    def cleanup(self) -> None:
        """Release only this generation's files after its program has ended."""
        try:
            shutil.rmtree(self.directory)
        except FileNotFoundError:
            if self.directory.exists():
                raise


def _absolute(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute() or "\x00" in str(path):
        raise ValueError("Claude launch paths must be absolute")
    return path


def _options(spec: HarnessLaunchSpec) -> tuple[str, ...]:
    stored = validate_harness_launch_args("claude", spec.args)
    if any(token.partition("=")[0] in _MANAGED_OPTIONS for token in stored):
        raise ValueError("stored Claude options conflict with the daemon launch policy")
    explicit = []
    if spec.model:
        explicit.extend(("--model", spec.model))
    if spec.effort:
        explicit.extend(("--effort", spec.effort))
    return merge_harness_launch_args(
        stored, validate_harness_launch_args("claude", tuple(explicit)), harness="claude"
    )


def _settings(
    recovery: Path, turns: Path, allow: Sequence[str], deny: Sequence[str],
    *, mcp_module: str, turn_pulse_module: str,
) -> dict:
    recover = {"type": "command", "command": sys.executable, "args": [
        "-m", mcp_module, "claude-channel-recover", "--signal-path", str(recovery),
    ]}

    def pulse(path: Path) -> dict:
        return {"type": "command", "command": sys.executable, "args": [
            "-m", turn_pulse_module, "--signal-dir", str(path),
        ], "timeout": 5}

    return {
        "permissions": {"allow": list(allow), "deny": list(deny)},
        "hooks": {
            "SessionStart": [{"matcher": "startup|resume|clear|compact", "hooks": [recover]}],
            "UserPromptSubmit": [{"hooks": [pulse(turns / "start")]}],
            "Stop": [{"hooks": [pulse(turns)]}],
            "StopFailure": [{"hooks": [recover]}],
        },
    }


def prepare_claude_terminal(
    spec: HarnessLaunchSpec,
    *,
    agent_id: str,
    member: str,
    session_ref: str,
    mode: Literal["fresh", "resume"],
    config_digest: str,
    carrier_endpoint: Path,
    executable: Path,
    cwd: Path,
    mobe_home: Path,
    state_dir: Path,
    mcp_module: str,
    turn_pulse_module: str,
    allowed_tools: Sequence[str],
    disallowed_tools: Sequence[str],
    plugin_dirs: Sequence[Path] = (),
    plugin_mcp_configs: Sequence[Path] = (),
    actor: str | None = None,
    launch_id: UUID | None = None,
) -> PreparedClaudeTerminal:
    """Prepare a launch. The caller owns relay lifetime and retains live generations on adoption."""
    if spec.harness != "claude" or spec.headless or not agent_id or not member or member != spec.member:
        raise ValueError("Claude terminal requires a matching interactive member")
    if mode not in ("fresh", "resume") or spec.session_ref not in (None, session_ref):
        raise ValueError("Claude launch mode or retained session reference is inconsistent")
    if str(UUID(session_ref)) != session_ref:
        raise ValueError("Claude session reference must be a canonical UUID")
    executable, cwd, relay = map(_absolute, (executable, cwd, carrier_endpoint))
    mobe_home, state_dir = map(_absolute, (mobe_home, state_dir))
    options = _options(spec)
    configs = tuple(str(_absolute(path)) for path in plugin_mcp_configs)
    plugins = tuple(arg for path in plugin_dirs for arg in ("--plugin-dir", str(_absolute(path))))
    state_env = child_state_environment(mobe_home, state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    secure_private_directory(state_dir)
    if launch_id is None:
        directory = Path(tempfile.mkdtemp(prefix="claude-member-", dir=state_dir))
    else:
        directory = state_dir / f"claude-member-{launch_id.hex}"
        directory.mkdir(mode=0o700)
    try:
        secure_private_directory(directory, create=True)
        config, settings = directory / "mcp.json", directory / "settings.json"
        recovery, turns = directory / "recover", directory / "turns"
        ref = directory / "session-ref"
        args = [
            "-m", mcp_module, "claude-channel", "--actor", actor or agent_id, "--member", member,
            "--member-relay", str(relay), "--session-ref", session_ref, "--cwd", str(cwd),
            "--command", str(executable), "--recovery-signal", str(recovery),
            "--turn-signal-dir", str(turns),
        ]
        token = secrets.token_hex(32)
        verifier = hashlib.sha256(token.encode("ascii")).digest()
        write_private_file_atomic(directory / "member-report.sha256", verifier, exclusive=True)
        server = {"type": "stdio", "command": sys.executable, "args": args,
                  "env": {**state_env, "MOBE_MEMBER_REPORT_TOKEN": token}}
        write_private_file_atomic(config, json.dumps({"mcpServers": {"mobe": server}}).encode(), exclusive=True)
        policy = _settings(
            recovery, turns, allowed_tools, disallowed_tools,
            mcp_module=mcp_module, turn_pulse_module=turn_pulse_module,
        )
        write_private_file_atomic(settings, json.dumps(policy).encode(), exclusive=True)
        write_private_file_atomic(ref, session_ref.encode(), exclusive=True)
        argv = (
            str(executable), *options, "--resume" if mode == "resume" else "--session-id", session_ref,
            "--name", spec.nickname or member, "--strict-mcp-config", "--mcp-config", *configs,
            str(config), *plugins, "--settings", str(settings), "--dangerously-load-development-channels",
            "server:mobe", "--append-system-prompt", _CHANNEL_PROMPT,
        )
        environment = {
            **state_env, "MOBE_MANAGED_WORKER": "1", "MOBE_WORKER_ACTOR": actor or agent_id,
            "MOBE_WORKER_SESSION_REF": session_ref, "MOBE_WORKER_SESSION_REF_FILE": str(ref),
        }
        return PreparedClaudeTerminal(
            agent_id, member, session_ref, config_digest, argv, cwd, environment, directory,
        )
    except BaseException:
        shutil.rmtree(directory)
        raise
