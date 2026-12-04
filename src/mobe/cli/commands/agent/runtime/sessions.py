"""Interactive pi and codex session launches.

Decision record (W2B-3 manysys sweep, 2026-11-21): foreground interactive Codex
attach roots allocate via tempfile.mkdtemp under Path(tempfile.gettempdir())
instead of hardcoded /tmp, falling back to POSIX short tmp only on drive-less
paths whose socket candidate would exceed the conservative sun_path budget.
"""

from __future__ import annotations

from mobe.cli.output import warn
from mobe.cli.commands.common.services import get_services
from typing import Any
from mobe.kernel import Logger, child_state_environment
from pathlib import Path
from mobe.error import codes
import os
import shutil
import subprocess
import sys
import tempfile
import time

from mobe.cli.commands.agent.runtime.interactive import _InteractiveLaunch, _foreground_launch, _announce_plugin_skips, _handover_prompt, _interactive_actor, _interactive_cli_identity, _plugin_skip_warnings, _preflight_codex_credential, _publish_session_ref, _runtime_context_projection, _runtime_launch_custody, _terminate_process, _wait_foreground, _with_plugin_warnings
from mobe.cli.commands.common.support import JsonObject
_PI_SESSION_IDENTITY_FLAGS = frozenset(
    {
        "--session-id",
        "--session",
        "--fork",
        "--continue",
        "-c",
        "--resume",
        "-r",
        "--mode",
        "--print",
        "-p",
        "--no-session",
    }
)


def _reject_pi_session_identity_args(runtime_args: tuple[str, ...]) -> None:
    services = get_services()
    for arg in runtime_args:
        flag = arg.split("=", 1)[0]
        if flag in _PI_SESSION_IDENTITY_FLAGS:
            raise services.CliError(
                codes.INVALID_ARGUMENT,
                f"{flag} changes pi session identity or mode, which mobe owns "
                "on an attached launch",
            )


def _registration_clock() -> float:
    """Monotonic clock for the interactive attach-registration waits.

    A seam local to these waits: tests patch it here instead of the global
    ``time.monotonic``, which every thread in the process shares (a leaked
    background thread once consumed a test's first tick and the wait never
    ended, hanging a CI shard for 30 minutes).
    """

    return time.monotonic()


@_foreground_launch
def _start_interactive_pi(
    *,
    launch: _InteractiveLaunch,
    name: str,
    nickname: str | None,
    cwd: Path,
    resume: str | None,
    runtime_args: tuple[str, ...],
    model_provider: str | None,
    model: str | None,
    json_output: bool,
) -> JsonObject:
    """Launch a real pi TUI with the mobe attach carrier extension loaded.

    Same five phases as the Claude interactive launcher (design
    docs/notes/design-tui-launcher.md): prepare (validate + agent.create +
    identity), spawn_tui (foreground, terminal inherited), attach_and_register
    (poll ps until the carrier's session.register lands), wait_foreground,
    teardown (terminate stragglers; the carrier's own session_shutdown
    unregister is the normal exit path and the daemon TTL reclaims anything
    else).
    """
    services = get_services()

    from mobe.kernel import HarnessLaunchSpec
    from mobe.daemon import pi_model_args
    from mobe.kernel import agent_uri_actor
    from mobe.daemon import PI_HARNESS_ATTACH_EXTENSION
    from mobe.daemon import pi_session_id
    from mobe.daemon import SessionFileError, resolve_legacy_pi_resume_session

    _reject_pi_session_identity_args(runtime_args)
    provider_spec = HarnessLaunchSpec(
        "pi",
        name,
        False,
        args=runtime_args,
        cwd=str(cwd),
        model_provider=model_provider,
        model=model,
    )
    selected_args = pi_model_args(provider_spec)
    if resume is None:
        handover = _handover_prompt(
            services._create_agent_for_start(
                name=name,
                harness="pi",
                runtime="interactive",
                cwd=cwd,
                provider=model_provider,
                model=model,
            )
        )
    else:
        preflight = services.runtime.request(
            "agent.start.preflight",
            {"name": name, "harness": "pi", "runtime": "interactive"},
        )
        if type(preflight.get("resumeCommitGuardVersion")) is not int or int(
            preflight["resumeCommitGuardVersion"]
        ) < 1:
            raise services.CliError(
                "PI_RESUME_GUARD_UNSUPPORTED",
                "daemon does not confirm atomic interactive Pi resume support",
            )
        handover = None
    runtime_projection = services._runtime_context_environment(
        launch=launch,
        name=name,
        harness="pi",
        cwd=cwd,
        json_output=json_output,
        include_projection=True,
    )
    runtime_environment = (
        None
        if runtime_projection is None
        else {
            key: value
            for key, value in runtime_projection["environment"].items()
            if isinstance(key, str) and isinstance(value, str)
        }
    )
    status = services.runtime.request("ps")
    actor = _interactive_actor(name, status)
    display_name = nickname or agent_uri_actor(actor) or actor
    # Single identity decision: the Harness ref and the pi session id are
    # the same value, translated once at pi's --session-id charset boundary
    # (#192; the raw ref remains the daemon identity key).
    session_ref = resume or str(services.uuid4())
    state_dir = services._state_dir()
    append_system_prompt = (
        "Harness Network is connected through the mobe pi mobe "
        "extension. Harness messages arrive as user messages prefixed "
        "with [Harness Network ...]; each carries only a summary; read a body with harness_read_body, "
        "and answer each with harness_reply or harness_ack — nothing is sent on your behalf. "
        "Use the harness_send/harness_read/harness_progress/harness_reply/harness_ack/"
        "harness_targets/harness_whoami tools for proactive Harness "
        "Network access." + (f"\n\n{handover}" if handover else "")
        # A9: a harness swap starts the conversation from zero. Say so up
        # front, before the first turn.
    )
    legacy_resume_path: Path | None = None
    if resume is not None and runtime_projection is None:
        agent_dir = Path(
            os.environ.get("PI_CODING_AGENT_DIR", str(Path.home() / ".pi" / "agent"))
        ).expanduser()
        try:
            legacy_resume_path = resolve_legacy_pi_resume_session(
                agent_dir, str(cwd), session_ref
            )
        except SessionFileError as error:
            reason = getattr(error, "reason", "unusable")
            code = {
                "not-found": "PI_RESUME_SESSION_UNKNOWN",
                "ambiguous": "PI_RESUME_SESSION_AMBIGUOUS",
                "outside-cwd": "PI_RESUME_SESSION_OUTSIDE_CWD",
            }.get(reason, "PI_RESUME_SESSION_UNRESOLVABLE")
            guidance = (
                "; use controlled-loader (P2) mode for SDK-owned exact lookup"
                if reason == "unusable"
                else ""
            )
            raise services.CliError(code, f"{error}{guidance}") from error
    native_session_args = (
        ("--session", str(legacy_resume_path))
        if legacy_resume_path is not None
        else (
            ("--session", session_ref)
            if resume is not None
            else ("--session-id", pi_session_id(session_ref))
        )
    )
    argv = [
        os.environ.get("HARNESS_PI_BIN", "pi"),
        *selected_args,
        *runtime_args,
        *native_session_args,
        "--name",
        display_name,
        "--extension",
        str(PI_HARNESS_ATTACH_EXTENSION),
        "--append-system-prompt",
        append_system_prompt,
    ]
    from mobe.core.app.plugins import PluginManifestError, load_manifest, pi_plan

    try:
        plugin_plan = pi_plan(load_manifest(services._mobe_home()))
    except PluginManifestError as error:
        raise services.CliError(codes.INVALID_ARGUMENT, str(error)) from error
    plugin_warnings = _plugin_skip_warnings(plugin_plan.skipped)
    _announce_plugin_skips(plugin_warnings)
    # MOBE_HOME-declared payloads ride pi's native session-scoped flags, so a
    # session never depends on launch-directory-local discovery.
    if runtime_projection is None:
        for skill_dir in plugin_plan.skill_dirs:
            argv.extend(["--skill", str(skill_dir)])
        for extension in plugin_plan.extensions:
            argv.extend(["--extension", str(extension)])
    from mobe.identity import apply_runtime_environment_profile

    session_ref_file = state_dir / f"interactive-binding-{services.uuid4().hex}.ref"
    _publish_session_ref(session_ref_file, session_ref)
    process: subprocess.Popen[Any] | None = None
    with _runtime_launch_custody(runtime_projection, launch) as secret_environment:
        environment = apply_runtime_environment_profile(
            os.environ,
            runtime_environment,
            secret_environment,
            {
                # The carrier's canonical identity is child-only and pinned
                # to this daemon's socket (never an ambient production daemon).
                **_interactive_cli_identity(actor, session_ref_file),
                **(
                    {"MOBE_RESUME_GUARDED": "1"}
                    if resume is not None
                    else {}
                ),
                **child_state_environment(services._mobe_home(), state_dir),
            },
        )
        from mobe.daemon import pi_provider_environment

        environment = {
            **environment,
            **pi_provider_environment(
                provider_spec,
                environment,
                native_root=(
                    None
                    if runtime_projection is None
                    else Path(str(runtime_projection["nativeRoot"]))
                ),
                settings_root=(
                    None
                    if runtime_projection is None
                    else Path(str(runtime_projection["projectionRoot"]))
                ),
                allow_legacy_home_fallback=runtime_projection is None,
            ),
        }
        if runtime_projection is not None:
            from mobe.daemon import (
                find_pi_package_root,
                pi_sdk_launch_from_public_projection,
                resolve_approved_pi_project,
            )

            pi_command = (os.environ.get("HARNESS_PI_BIN", "pi"),)
            try:
                trust = resolve_approved_pi_project(
                    cwd=str(cwd),
                    runtime_args=runtime_args,
                    command_name=name,
                    command_headless=False,
                    command_model_provider=model_provider,
                    command_model=model,
                    command_session_ref=resume,
                    command_json_output=json_output,
                )
                sdk_launch = pi_sdk_launch_from_public_projection(
                    runtime_projection,
                    trust=trust,
                    mode="tui",
                    session_id=pi_session_id(session_ref),
                    require_existing_session=resume is not None,
                    pi_package_root=find_pi_package_root(pi_command, environment),
                    model_provider=model_provider,
                    model=model,
                    model_environment=environment,
                    additional_extension_paths=(
                        PI_HARNESS_ATTACH_EXTENSION,
                        *plugin_plan.extensions,
                    ),
                    additional_skill_paths=plugin_plan.skill_dirs,
                    append_system_prompt=(append_system_prompt,),
                    session_name=display_name,
                )
            except ValueError as error:
                raise services.CliError(
                    codes.INVALID_ARGUMENT, str(error)
                ) from error
            argv = list(sdk_launch.argv)
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=environment,
            stdout=sys.stderr if json_output else None,
        )
    try:
        registered = False
        # An attended launch may stall on pi's project-trust prompt before
        # the extension ever runs: the deadline is generous, and the error
        # names that exact cause (research finding E8).
        deadline = _registration_clock() + 180.0
        while _registration_clock() < deadline:
            status = services.runtime.request("ps")
            sessions = status.get("interactiveSessions", [])
            registered = isinstance(sessions, list) and any(
                isinstance(item, dict)
                and item.get("actor") == actor
                and item.get("sessionRef") == session_ref
                and item.get("source") == "pi-extension"
                for item in sessions
            )
            if registered or process.poll() is not None:
                break
            services.time.sleep(0.1)
        if not registered:
            exited = process.poll() is not None
            if not exited:
                _terminate_process(process)
            else:
                process.wait()
            if resume is not None and exited:
                raise services.CliError(
                    "PI_RESUME_SESSION_UNKNOWN",
                    f"Pi did not find exact session {session_ref!r}; no fresh "
                    "session was created",
                )
            raise services.CliError(
                "PI_RESUME_TUI_ATTACH_FAILED"
                if resume is not None
                else "CHANNEL_REGISTRATION_FAILED",
                f"pi exited or timed out before attach registration for {actor}; "
                "if the project-trust prompt was showing, trust the project "
                "and retry",
            )
        returncode = _wait_foreground(process)
    finally:
        if process is not None and process.poll() is None:
            _terminate_process(process)
        session_ref_file.unlink(missing_ok=True)
    return _with_plugin_warnings(
        {
            "ok": returncode == 0,
            "actor": actor,
            "provider": "pi",
            "runtime": "interactive",
            "sessionRef": session_ref,
            "runtimeExitCode": returncode,
        },
        plugin_warnings,
    )


_CODEX_SESSION_FLAGS = frozenset({"--remote", "--remote-auth-token-env"})


def _reject_codex_session_args(runtime_args: tuple[str, ...]) -> None:
    services = get_services()
    for arg in runtime_args:
        flag = arg.split("=", 1)[0]
        if flag in _CODEX_SESSION_FLAGS:
            raise services.CliError(
                codes.INVALID_ARGUMENT,
                f"{flag} changes the Codex app-server session transport, which "
                "mobe owns on an attached launch",
            )


_CODEX_APPROVAL_OPTIONS = ("--ask-for-approval", "-a")
_CODEX_NO_APPROVAL = "never"
_CODEX_BYPASS_FLAGS = frozenset({"--dangerously-bypass-approvals-and-sandbox", "--yolo"})
_CODEX_UPDATE_CONFIG = "check_for_update_on_startup=false"


def _interactive_codex_runtime_args(runtime_args: tuple[str, ...]) -> tuple[str, ...]:
    """Pin ``on-request`` approvals: under ``never`` codex refuses every MCP call.

    The mobe tools are MCP tools, so an interactive launch that
    disables approvals would mount them and then have each call refused.
    There is no operator flag that legitimately opts out, hence rejection.
    """

    services = get_services()
    approvals: list[str] = []
    for index, arg in enumerate(runtime_args):
        name, eq, inline = arg.partition("=")
        if name in _CODEX_APPROVAL_OPTIONS:
            approvals.append(
                inline if eq else (runtime_args[index + 1] if index + 1 < len(runtime_args) else "")
            )
        elif arg.startswith("-a") and not arg.startswith("--"):
            approvals.append(arg[2:])
    if (
        _CODEX_NO_APPROVAL in approvals
        or _CODEX_BYPASS_FLAGS.intersection(runtime_args)
    ):
        raise services.CliError(
            codes.INVALID_ARGUMENT,
            "an interactive Codex session needs on-request approvals for its "
            "mobe tools; '-a never', '--yolo' and "
            "'--dangerously-bypass-approvals-and-sandbox' make Codex refuse every "
            "MCP tool call (use them only with --headless)",
        )
    if approvals or "--approve-for-me" in runtime_args:
        return runtime_args
    return ("--ask-for-approval", "on-request", *runtime_args)


def _codex_resume_tui_args(runtime_args: tuple[str, ...]) -> tuple[str, ...]:
    """Strip CLI approval flags from the TUI argv when resuming remotely.

    Codex rejects any permission override when resuming a remote task.  The
    app-server still receives the original ``launch_args`` through
    ``resume_thread``; only the remote TUI argv must omit them.
    """

    stripped: list[str] = []
    skip_next = False
    for arg in runtime_args:
        if skip_next:
            skip_next = False
            continue
        name, equals, _ = arg.partition("=")
        if name in ("--ask-for-approval", "-a"):
            skip_next = not equals
            continue
        if arg == "--approve-for-me":
            continue
        stripped.append(arg)
    return tuple(stripped)


def _codex_attach_temp_root() -> Path:
    temp_dir = Path(tempfile.gettempdir())
    probe = temp_dir / "mobe-codex-attach-00000000" / "app.sock"
    if not temp_dir.drive and len(os.fsencode(str(probe))) > 100:
        posix_tmp = Path("/", "tmp")
        if posix_tmp.is_dir():
            temp_dir = posix_tmp
    return Path(tempfile.mkdtemp(prefix="mobe-codex-attach-", dir=temp_dir))


@_foreground_launch
def _start_interactive_codex(
    *,
    launch: _InteractiveLaunch,
    name: str,
    nickname: str | None,
    cwd: Path,
    resume: str | None = None,
    runtime_args: tuple[str, ...],
    model_provider: str | None,
    model: str | None,
    json_output: bool,
    _attach_timeout_seconds: float = 180.0,
) -> JsonObject:
    """Launch Codex with a mobe-owned app-server and remote TUI.

    PR1 owns launch-time discovery, registration, foreground TUI lifetime, and
    clean detach.  The socket carrier's turn/inbox/FIFO behavior lands in PR2.
    """
    services = get_services()

    from mobe.kernel import HarnessLaunchSpec
    from mobe.identity import SharedCredentialBinding
    from mobe.daemon import (
        CodexAppServerRpcError,
        CodexInteractiveAppServer,
        CodexInteractiveCarrier,
        CodexInteractiveResumeError,
        CodexInteractiveResumePending,
        build_codex_launch_inputs,
    )

    from mobe.core.app.plugins import PluginManifestError, codex_plan, load_manifest

    _reject_codex_session_args(runtime_args)
    launch_args = _interactive_codex_runtime_args(runtime_args)
    provider_spec = HarnessLaunchSpec(
        "codex",
        name,
        False,
        args=runtime_args,
        model_provider=model_provider,
        model=model,
    )
    try:
        plugin_plan = codex_plan(load_manifest(services._mobe_home()))
    except PluginManifestError as error:
        raise services.CliError(codes.INVALID_ARGUMENT, str(error)) from error
    plugin_warnings = _plugin_skip_warnings(plugin_plan.skipped)
    _announce_plugin_skips(plugin_warnings)
    if resume is None:
        services._create_agent_for_start(
            name=name,
            harness="codex",
            runtime="interactive",
            cwd=cwd,
            provider=model_provider,
            model=model,
        )
    else:
        preflight = services.runtime.request(
            "agent.start.preflight",
            {"name": name, "harness": "codex", "runtime": "interactive"},
        )
        if type(preflight.get("resumeCommitGuardVersion")) is not int or int(
            preflight["resumeCommitGuardVersion"]
        ) < 1:
            raise services.CliError(
                "CODEX_RESUME_GUARD_UNSUPPORTED",
                "daemon does not confirm atomic interactive Codex resume support",
            )
    runtime_projection = _runtime_context_projection(
        launch=launch,
        name=name,
        harness="codex",
        cwd=cwd,
        json_output=json_output,
        model_provider=model_provider,
        credential_preflight=True,
    )
    runtime_environment = (
        None
        if runtime_projection is None
        else dict(runtime_projection["environment"])
    )
    _preflight_codex_credential(
        runtime_projection, name=name, model_provider=model_provider
    )
    from mobe.identity import apply_runtime_environment_profile

    status = services.runtime.request("ps")
    actor = _interactive_actor(name, status)
    codex_bin = os.environ.get("HARNESS_CODEX_BIN", "codex")
    root = _codex_attach_temp_root()
    socket_path = root / "app.sock"
    session_ref_file = root / "session-ref"
    session_ref: str | None = None
    registered = False
    raw_shared_credential = (
        None
        if runtime_projection is None
        else runtime_projection.get("sharedCredential")
    )
    shared_credential = (
        None
        if not isinstance(raw_shared_credential, dict)
        else SharedCredentialBinding(
            actor=actor,
            harness="codex",
            native_path=Path(str(raw_shared_credential["nativePath"])),
            target_path=Path(str(raw_shared_credential["targetPath"])),
            agent_cwd=cwd,
        )
    )
    server: CodexInteractiveAppServer | None = None
    process: subprocess.Popen[Any] | None = None
    carrier: CodexInteractiveCarrier | None = None
    returncode = 1
    model_args = ("--model", model) if model is not None else ()
    argv: list[str] = []
    try:
        with _runtime_launch_custody(runtime_projection, launch) as secret_environment:
            profile_base = apply_runtime_environment_profile(
                os.environ, runtime_environment, secret_environment
            )
            launch_inputs = build_codex_launch_inputs(
                provider_spec,
                os.environ if runtime_environment is None else profile_base,
                tool_profile=runtime_projection is not None,
                interactive_channel={
                    "actor": actor,
                    "session_ref_file": session_ref_file,
                    "mobe_home": services._mobe_home(),
                    "state_dir": services._state_dir(),
                },
                allow_legacy_home_fallback=runtime_projection is None,
            )
            environment = apply_runtime_environment_profile(
                os.environ,
                runtime_environment,
                secret_environment,
                child_state_environment(
                    services._mobe_home(), services._state_dir()
                ),
                launch_inputs.environment,
            )
            environment.update(_interactive_cli_identity(actor, session_ref_file))
            server = CodexInteractiveAppServer(
                socket_path,
                cwd=cwd,
                command=(codex_bin,),
                env=environment,
                # Plugin MCP servers run in the app server, not the remote TUI;
                # so does mobe, whose sessionRef is published below.
                config_args=(*plugin_plan.config_args, *launch_inputs.argv),
                expected_session_flags=launch_inputs.expected_session_flags,
                model_provider=model_provider,
                projection_root=(
                    None
                    if runtime_projection is None
                    else Path(str(runtime_projection["projectionRoot"]))
                ),
                native_root=(
                    None
                    if runtime_projection is None
                    else Path(str(runtime_projection["nativeRoot"]))
                ),
                session_root=(
                    None
                    if runtime_projection is None
                    else Path(str(runtime_projection["sessionRoot"]))
                ),
                shared_credential=shared_credential,
                secret_environment_names=tuple(secret_environment),
                authority_prepared=(
                    runtime_projection is not None
                    and runtime_projection.get("authorityPrepared") is True
                ),
            )
            argv = [codex_bin, *launch_inputs.provider_argv]
            if resume is not None:
                argv.extend(("resume", resume))
            argv.extend(
                [
                    "--no-alt-screen",
                    "-c",
                    _CODEX_UPDATE_CONFIG,
                    *model_args,
                    *(
                        _codex_resume_tui_args(launch_args)
                        if resume is not None
                        else launch_args
                    ),
                    "--remote",
                    f"unix://{socket_path}",
                ]
            )
            server.start()
            evidence = getattr(server, "native_load_evidence", None)
            for message in getattr(evidence, "warnings", ()):
                warning = {"code": "CODEX_SKILL_LOAD_WARNING", "message": message}
                plugin_warnings.append(warning)
                _announce_plugin_skips([warning])
                Logger.daemon(services._state_dir(), name=actor).warn(
                    "codex.skills.load_warning", error=message,
                )
            if resume is not None:
                try:
                    server.resume_thread(
                        resume, runtime_args=launch_args, model=model
                    )
                except CodexInteractiveResumeError as error:
                    raise services.CliError(error.code, str(error)) from error
            process = subprocess.Popen(argv, cwd=cwd, env=environment)
        assert server is not None
        deadline = _registration_clock() + 180.0
        while _registration_clock() < deadline:
            if process is not None and process.poll() is not None:
                if resume is not None:
                    raise services.CliError(
                        "CODEX_RESUME_TUI_ATTACH_FAILED",
                        f"Codex TUI exited before attaching requested thread {resume!r}",
                    )
                raise services.CliError(
                    "CODEX_ATTACH_REGISTRATION_FAILED",
                    f"Codex exited before interactive thread discovery for {actor}",
                )
            try:
                if resume is None:
                    discovered, discovery_mode = server.discover_thread()
                else:
                    discovered, discovery_mode = server.confirm_resumed_thread(resume)
            except CodexInteractiveResumePending:
                services.time.sleep(
                    min(0.2, max(0.0, deadline - services.time.monotonic()))
                )
                continue
            except CodexInteractiveResumeError as error:
                raise services.CliError(error.code, str(error)) from error
            except (ConnectionError, CodexAppServerRpcError):
                services.time.sleep(
                    min(0.2, max(0.0, deadline - services.time.monotonic()))
                )
                continue
            session_ref = discovered
            from mobe.daemon import read_process_identity as _read_process_identity

            process_pid = server.pid
            process_identity = (
                _read_process_identity(process_pid)
                if process_pid is not None
                else None
            )
            process_fence = (
                {
                    "processPid": process_pid,
                    "processIdentity": process_identity,
                }
                if process_pid is not None and process_identity is not None
                else {}
            )
            registration_method = (
                "session.register_guarded" if resume is not None else "session.register"
            )
            try:
                registration = services.runtime.request(
                    registration_method,
                    {
                    "actor": actor,
                    "cwd": str(cwd),
                    "command": argv,
                    "source": "codex-app-server",
                    "runtime": "codex_interactive",
                    "sessionRef": session_ref,
                    **process_fence,
                    },
                )
            except services.CliError as error:
                if resume is not None and error.code == codes.METHOD_NOT_FOUND:
                    raise services.CliError(
                        "CODEX_RESUME_GUARD_UNSUPPORTED",
                        "daemon does not implement guarded interactive Codex resume",
                    ) from error
                raise
            registered = True
            if (
                resume is not None
                and registration.get("liveIncumbentGuardApplied") is not True
            ):
                raise services.CliError(
                    "CODEX_RESUME_GUARD_UNCONFIRMED",
                    "daemon did not confirm that the live-incumbent guard was applied",
                )
            _publish_session_ref(session_ref_file, session_ref)
            carrier = CodexInteractiveCarrier(
                server,
                actor=actor,
                session_ref=session_ref,
                cwd=cwd,
                command=argv,
                daemon_request=lambda method, params: services.runtime.request(method, params),
                logger=Logger.worker(services._state_dir(), runtime="codex", name=actor),
                state_path=services._state_dir() / "codex-interactive-carrier.sqlite3",
                process_pid=process_pid if process_identity is not None else None,
                process_identity=process_identity,
            )
            carrier.start()
            if not json_output:
                warn(
                    f"Codex attach registered actor={actor} sessionRef={session_ref} "
                    f"discovery={discovery_mode}",
                    json_output=False,
                )
            break
        else:
            timeout_message = (
                f"timed out attaching Codex TUI to requested thread {resume!r}"
                if resume is not None
                else f"timed out discovering a Codex TUI thread for {actor}"
            )
            raise services.CliError(
                "CODEX_RESUME_TUI_ATTACH_FAILED"
                if resume is not None
                else "CODEX_ATTACH_REGISTRATION_FAILED",
                timeout_message,
            )
        returncode = _wait_foreground(process)
    finally:
        if carrier is not None:
            carrier.stop()
        if registered and session_ref is not None:
            try:
                services.runtime.request(
                    "session.unregister",
                    {"actor": actor, "sessionRef": session_ref},
                    restore_wait=0.0,
                )
            except Exception:  # noqa: BLE001, S110 - cleanup must not mask the TUI exit
                pass
        if process is not None and process.poll() is None:
            _terminate_process(process)
        if server is not None:
            server.stop()
        shutil.rmtree(root, ignore_errors=True)
    return _with_plugin_warnings(
        {
            "ok": returncode == 0,
            "actor": actor,
            "provider": "codex",
            "runtime": "interactive",
            "sessionRef": session_ref,
            "runtimeExitCode": returncode,
        },
        plugin_warnings,
    )
