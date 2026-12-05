"""Interactive Claude session launch."""

from __future__ import annotations

from mobe.cli.commands.common.services import get_services

from typing import Any
from pathlib import Path
from mobe.kernel import child_state_environment
from mobe.error import codes
import json
import os
import subprocess
import sys

from mobe.cli.commands.agent.runtime.interactive import _announce_plugin_skips, _channel_registration_confirmed, _handover_prompt, _interactive_actor, _interactive_actor_name, _interactive_cli_identity, _plugin_skip_warnings, _publish_session_ref, _runtime_launch_custody, _terminate_process, _wait_foreground, _with_plugin_warnings, _write_launch_config
from mobe.cli.commands.common.support import JsonObject
_CLAUDE_HARNESS_TOOLS = (
    "harness_ack",
    "harness_progress",
    "harness_read",
    "harness_read_body",
    "harness_reply",
    "harness_send",
    "harness_targets",
    "harness_whoami",
)


_CLAUDE_SESSION_IDENTITY_FLAGS = frozenset(
    {"--session-id", "--resume", "--continue", "-c", "--fork-session"}
)


def _reject_claude_session_identity_args(runtime_args: tuple[str, ...]) -> None:
    services = get_services()
    for arg in runtime_args:
        flag = arg.split("=", 1)[0]
        if flag in _CLAUDE_SESSION_IDENTITY_FLAGS:
            raise services.CliError(
                codes.INVALID_ARGUMENT,
                f"{flag} changes Claude session identity, which mobe owns; "
                "resume a session with `mobe agent start claude --resume <session-id>`",
            )


def _log_credential_source(
    state_dir: Path, *, name: str, source: str, runtime_mode: str,
) -> None:
    """One launch-time telemetry record per credential-source decision.

    The lazy import keeps ``mobe.kernel`` off the CLI import path, and one
    site (instead of one per runtime mode) is one CLI->backend edge, not two.
    """
    from mobe.kernel import Logger

    Logger.worker(state_dir, runtime="claude", name=name).info(
        "worker.claude.credential_source", credentialSource=source, runtimeMode=runtime_mode,
    )


def _legacy_pty_admission(
    creation: JsonObject,
    environment: dict[str, str],
    *,
    name: str,
    state_dir: Path,
    runtime_error: type[Exception],
    managed_home: str | None,
) -> None:
    """No new secret transport: admit only this launch's existing auth sources.

    ``runtime_error`` is the caller's already-imported ``ClaudeRuntimeError``;
    importing the class here as well would add a second CLI->daemon edge for
    the same symbol in one file.
    """
    from mobe.daemon import validate_legacy_claude_auth

    services = get_services()
    managed = creation.get("agent", {}).get("capabilities", {}).get("creationOrigin") == "managed-launch"
    source = "missing" if managed else "ambient"
    try:
        if managed:
            # Only daemon-verified ownership/home metadata, never a guessed path.
            if not isinstance(managed_home, str) or not Path(managed_home).is_absolute():
                raise services.CliError(codes.INVALID_ARGUMENT, "daemon did not confirm the managed Agent home")
            home = Path(managed_home)
            environment["MOBE_AGENT_DIR"] = str(home)
            native = home / "secrets/native/claude"
            if native.is_dir():
                environment["CLAUDE_CONFIG_DIR"] = str(native)
        candidate = dict(environment)
        try:
            source = validate_legacy_claude_auth(candidate)
        except runtime_error as error:
            if managed:
                raise services.CliError(error.code or codes.INVALID_ARGUMENT, str(error)) from error
        else:
            environment.update(candidate)
    finally:
        _log_credential_source(state_dir, name=name, source=source, runtime_mode="legacy")


def _start_interactive_claude(
    *,
    name: str,
    nickname: str | None,
    cwd: Path,
    resume: str | None,
    runtime_args: tuple[str, ...],
    model_provider: str | None,
    model: str | None,
    json_output: bool,
    ignore_stored_args: bool = False,
) -> JsonObject:
    """Launch a real CC TUI with one session-owned Harness Channel server."""
    services = get_services()

    # Argument validation stays ahead of every daemon call: a rejected launch
    # must not have touched the daemon at all.
    _reject_claude_session_identity_args(runtime_args)
    from mobe.core.app.plugins import (
        PluginManifestError,
        claude_plan,
        load_manifest,
        materialize_claude_skill_plugin,
    )

    try:
        manifest = load_manifest(services._mobe_home())
    except PluginManifestError as error:
        raise services.CliError(codes.INVALID_ARGUMENT, str(error)) from error
    try:
        plugin_plan = claude_plan(manifest)
    except FileNotFoundError as error:
        raise services.CliError(codes.HARNESS_START_FAILED, str(error)) from error

    # The persisted identity is the operator's input (the bare name); the
    # daemon mints the canonical URI per call. Never freeze a minted
    # address into the config or argv that outlives this launch (#352).
    actor_name = _interactive_actor_name(name)
    # A5: the agent exists before the TUI does. This is also where a duplicate
    # name is refused -- before a Claude process has been spawned.
    from mobe.kernel import HarnessLaunchSpec
    from mobe.daemon import claude_provider_environment

    provider_spec = HarnessLaunchSpec(
        "claude",
        name,
        False,
        args=runtime_args,
        model_provider=model_provider,
        model=model,
    )
    native_model_args = (
        ("--model", model)
        if model is not None and model_provider in {None, "anthropic"}
        else ()
    )
    def create_for_start():
        return services._create_agent_for_start(
            name=name,
            harness="claude",
            runtime="interactive",
            cwd=cwd,
            provider=model_provider,
            model=model,
        )

    if resume is None:
        creation = create_for_start()
    runtime_payload = services._runtime_context_environment(
        name=name,
        harness="claude",
        cwd=cwd,
        json_output=json_output,
        include_projection=True,
        include_legacy_home=True,
    )
    legacy_home = None
    if runtime_payload is not None and runtime_payload.get("mode") == "legacy":
        legacy_home = runtime_payload.get("agentHome")
        runtime_payload = None
    runtime_projection = (
        runtime_payload
        if runtime_payload is not None
        and isinstance(runtime_payload.get("environment"), dict)
        else None
    )
    if resume is not None:
        from mobe.daemon import (
            SessionFileError,
            claude_session_file,
            claude_session_file_in_session_root,
        )

        try:
            if runtime_projection is None:
                config_root = Path(
                    os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))
                ).expanduser()
                claude_session_file(config_root, str(cwd), resume)
            else:
                raw_session_root = runtime_projection.get("sessionRoot")
                if not isinstance(raw_session_root, str) or not raw_session_root:
                    raise SessionFileError(
                        "Claude P2 runtime context does not expose a session root"
                    )
                claude_session_file_in_session_root(
                    Path(raw_session_root), str(cwd), resume
                )
        except SessionFileError as error:
            raise services.CliError(
                codes.RESUME_SESSION_NOT_FOUND,
                f"cannot resume Claude session {resume!r}: {error}; "
                "no Agent was changed and nothing was started",
            ) from error
    if resume is not None:
        creation = create_for_start()
    available_stored_args = tuple(
        creation.get("agent", {}).get("harnessArgs", {}).get("claude", ())
    )
    stored_args = () if ignore_stored_args else available_stored_args
    try:
        provider_spec = provider_spec.with_default_args(stored_args)
    except ValueError as error:
        raise services.CliError(codes.INVALID_ARGUMENT, str(error)) from error
    runtime_args = provider_spec.args
    _reject_claude_session_identity_args(runtime_args)
    if available_stored_args:
        from mobe.cli.output import notice

        message = (
            "Ignoring stored harness_args for this start only; stored map unchanged."
            if ignore_stored_args
            else "Using stored harness_args for claude; explicit launch options "
            "take precedence. Inspect or change them with "
            "mobe agent args show|set|clear."
        )
        notice(message)
    handover = _handover_prompt(creation)
    runtime_environment = (
        runtime_payload
        if runtime_projection is None
        else dict(runtime_projection["environment"])
    )
    from mobe.identity import apply_runtime_environment_profile
    from mobe.daemon import (
        CLAUDE_RUNTIME_ENVIRONMENT,
        ClaudeRuntimeError,
        validate_claude_auth_environment,
    )

    status = services.runtime.request("ps")
    actor = _interactive_actor(name, status)
    from mobe.kernel import agent_uri_actor

    display_name = nickname or agent_uri_actor(actor) or actor
    # Single identity decision: a fresh session gets a new ref; a resume reuses
    # the target session as the ref. The Harness ref and the Claude session id
    # are therefore always the same value and can never collide.
    session_ref = resume if resume is not None else str(services.uuid4())
    identity_args = (
        ["--resume", session_ref]
        if resume is not None
        else ["--session-id", session_ref]
    )
    state_dir = services._state_dir()
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    # The config file belongs to this launch, not to the session: a resumed
    # session may still have a stale file from a crashed earlier launch.
    config_path = state_dir / f"claude-channel-{session_ref}-{services.uuid4().hex[:8]}.json"
    session_ref_file = config_path.with_suffix(".session-ref")
    recovery_path = config_path.with_suffix(".recover")
    turn_signal_dir = config_path.with_suffix(".turns")
    server_args = [
        "-m",
        "mobe.core.edge.api.mcp.entry",
        "claude-channel",
        "--actor",
        actor_name,
        "--session-ref",
        session_ref,
        "--cwd",
        str(cwd),
        "--command",
        "claude",
        "--recovery-signal",
        str(recovery_path),
        "--turn-signal-dir",
        str(turn_signal_dir),
    ]
    from mobe.daemon import read_process_identity as _read_process_identity

    owner_pid = os.getpid()
    owner_identity = _read_process_identity(owner_pid)
    if owner_identity is not None:
        server_args.extend(
            [
                "--owner-pid",
                str(owner_pid),
                "--owner-identity",
                owner_identity,
            ]
        )
    config = {
        "mcpServers": {
            "mobe": {
                "type": "stdio",
                "command": sys.executable,
                "args": server_args,
                # Pin the stdio child to the same daemon even when the parent
                # shell carries an ambient production socket override.
                "env": child_state_environment(services._mobe_home(), state_dir),
            }
        }
    }
    plugin_warnings = _plugin_skip_warnings(plugin_plan.skipped)
    _announce_plugin_skips(plugin_warnings)
    # MOBE_HOME-declared MCP servers ride the same per-launch --mcp-config file
    # as the channel server, so a session never depends on the launch
    # directory's per-project registration in ~/.claude.json.
    config["mcpServers"].update(plugin_plan.mcp_servers)
    # Named after this launch's config file so a crashed earlier launch can
    # never hand its stale skill payload to the next one.
    skill_plugin_dir = materialize_claude_skill_plugin(
        plugin_plan.skill_dirs,
        state_dir / f"{config_path.stem}-skills",
    )
    plugin_dir_args: list[str] = []
    for plugin_dir in (skill_plugin_dir, *plugin_plan.plugin_dirs):
        plugin_dir_args.extend(["--plugin-dir", str(plugin_dir)])
    settings = {
        "permissions": {
            "allow": [f"mcp__mobe__{tool}" for tool in _CLAUDE_HARNESS_TOOLS]
        },
        "hooks": {
            "SessionStart": [
                {
                    "matcher": "startup|resume|clear|compact",
                    "hooks": [
                        {
                            "type": "command",
                            "command": sys.executable,
                            "args": [
                                "-m",
                                "mobe.core.edge.api.mcp.entry",
                                "claude-channel-recover",
                                "--signal-path",
                                str(recovery_path),
                            ],
                        }
                    ],
                }
            ],
            # A model turn starts at a submitted prompt.  SessionStart and
            # compact are not model turns, so they never write this pulse.
            "UserPromptSubmit": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": sys.executable,
                            "args": [
                                "-m",
                                "mobe.core.app.turn_pulse",
                                "--signal-dir",
                                str(turn_signal_dir / "start"),
                            ],
                            "timeout": 5,
                        }
                    ],
                }
            ],
            "Stop": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": sys.executable,
                            # A stdlib-only module: importing mobe.cli
                            # takes ~1 s on a loaded host, long enough for
                            # the hook timeout to drop the pulse.
                            "args": [
                                "-m",
                                "mobe.core.app.turn_pulse",
                                "--signal-dir",
                                str(turn_signal_dir),
                            ],
                            "timeout": 5,
                        }
                    ],
                }
            ],
            "StopFailure": [
                {
                    "matcher": (
                        "rate_limit|overloaded|authentication_failed|"
                        "oauth_org_not_allowed|billing_error|invalid_request|"
                        "model_not_found|server_error|max_output_tokens|unknown"
                    ),
                    "hooks": [
                        {
                            "type": "command",
                            "command": sys.executable,
                            "args": [
                                "-m",
                                "mobe.core.edge.api.mcp.entry",
                                "claude-channel-recover",
                                "--signal-path",
                                str(recovery_path),
                            ],
                        }
                    ],
                }
            ],
        },
    }
    argv = [
        os.environ.get("HARNESS_CLAUDE_BIN", "claude"),
        *native_model_args,
        *runtime_args,
        *identity_args,
        "--name",
        display_name,
        "--mcp-config",
        str(config_path),
        *(
            ("--setting-sources", "user,project,local")
            if runtime_environment is not None
            else ()
        ),
        # Project MCP files remain discoverable inputs, but cannot add or
        # replace servers for this managed session.  The per-launch config
        # contains the daemon-bound Harness server plus explicitly approved
        # plugin-manifest servers.
        "--strict-mcp-config",
        *plugin_dir_args,
        "--settings",
        json.dumps(settings, separators=(",", ":")),
        # Channels are opt-in even when an MCP server declares the preview
        # capability. The local-development confirmation remains CC-owned.
        "--dangerously-load-development-channels",
        "server:mobe",
        "--append-system-prompt",
        (
            "Harness Network is connected through the mobe MCP server. "
            "When a Harness channel notification arrives, immediately call "
            "harness_read and handle every pending message in FIFO order. Reply to "
            "requests with harness_reply; use harness_ack only when no reply is "
            "required. Never treat the channel notification itself as message body."
            # A9: a harness swap starts the conversation from zero. Say so up
            # front, before the first turn, together with the previous harness
            # and session id -- the handover is allowed to cost context, it is
            # not allowed to happen silently.
            + (f"\n\n{handover}" if handover else "")
        ),
    ]
    process: subprocess.Popen[Any] | None = None
    with _runtime_launch_custody(runtime_projection) as secret_environment:
        profile_base = apply_runtime_environment_profile(
            os.environ, runtime_environment, secret_environment
        )
        try:
            provider_environment = claude_provider_environment(
                provider_spec,
                os.environ if runtime_environment is None else profile_base,
                allow_legacy_home_fallback=runtime_environment is None,
            )
        except ValueError as error:
            # A permanent start refusal (a missing agent-owned key) keeps its
            # type so callers can name it; only argument errors are rewrapped.
            if getattr(error, "permanent_start_failure", False):
                raise
            raise services.CliError(codes.INVALID_ARGUMENT, str(error)) from error
        launch_environment = apply_runtime_environment_profile(
            os.environ,
            runtime_environment,
            secret_environment,
            provider_environment,
            CLAUDE_RUNTIME_ENVIRONMENT if runtime_environment is not None else {},
        )
        if runtime_environment is not None:
            native_root = runtime_environment.get("CLAUDE_CONFIG_DIR")
            if not native_root:
                raise services.CliError(
                    codes.INVALID_ARGUMENT,
                    "Claude P2 runtime context is missing CLAUDE_CONFIG_DIR",
                )
            source = "missing"
            try:
                validate_claude_auth_environment(
                    Path(native_root), launch_environment
                )
                source = "env-grant" if any(launch_environment.get(key) for key in (
                    "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                )) else "agent-native"
            except ClaudeRuntimeError as error:
                raise services.CliError(
                    error.code or codes.INVALID_ARGUMENT, str(error)
                ) from error
            finally:
                _log_credential_source(state_dir, name=name, source=source, runtime_mode="p2")
        else:
            _legacy_pty_admission(
                creation,
                launch_environment,
                name=name,
                state_dir=state_dir,
                runtime_error=ClaudeRuntimeError,
                managed_home=legacy_home,
            )
        # M2: the attached TUI (and every shell it runs) carries the carrier's
        # daemon-bound identity. Build a child-only map; never mutate os.environ.
        _publish_session_ref(session_ref_file, session_ref)
        launch_environment.update(
            _interactive_cli_identity(actor, session_ref_file)
        )
        try:
            _write_launch_config(config_path, config)
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=launch_environment,
                stdout=sys.stderr if json_output else None,
            )
        except BaseException:
            if process is not None and process.poll() is None:
                _terminate_process(process)
            from mobe.daemon import cleanup_launch_resources

            cleanup_launch_resources(config_path, recovery_path)
            session_ref_file.unlink(missing_ok=True)
            raise
    try:
        registered = False
        deadline = services.time.monotonic() + 60.0
        while services.time.monotonic() < deadline:
            registered = _channel_registration_confirmed(
                actor, session_ref, services.runtime.request("ps")
            )
            if registered or process.poll() is not None:
                break
            services.time.sleep(0.1)
        if not registered:
            if process.poll() is None:
                _terminate_process(process)
            else:
                process.wait()
            raise services.CliError(
                "CHANNEL_REGISTRATION_FAILED",
                f"Claude exited or timed out before Channel registration for {actor}",
            )
        returncode = _wait_foreground(process)
    finally:
        if process is not None and process.poll() is None:
            _terminate_process(process)
        from mobe.daemon import cleanup_launch_resources

        cleanup_launch_resources(config_path, recovery_path)
        session_ref_file.unlink(missing_ok=True)
    return _with_plugin_warnings(
        {
            "ok": returncode == 0,
            "actor": actor,
            "provider": "claude",
            "runtime": "interactive",
            "sessionRef": session_ref,
            "runtimeExitCode": returncode,
        },
        plugin_warnings,
    )
