from unittest.mock import Mock

import pytest

from hyprial.daemon.impl.harnesses.model_routes.connection import BoundChildEnvironmentLaunch
from hyprial.daemon.impl.harnesses.pi.bindings import PiModelBinding
from hyprial.daemon.impl.harnesses.protocol.common import HarnessStartError
from hyprial.daemon.impl.harnesses.runtime.launcher import HarnessLauncher
from hyprial.daemon.impl.harnesses.worker_channel import WorkerChannel
from hyprial.error import codes
from hyprial.identity import ChildEnvironmentLaunch, ModelConnection
from hyprial.identity.impl.agents.home.environment import (
    CompleteChildEnvironment,
    build_complete_child_environment,
)
from hyprial.identity.impl.agents.home.native_imports.launch import NativeAuthLaunch
from hyprial.kernel import HarnessLaunchSpec, ipc_errors


@pytest.fixture
def channel(tmp_path):
    return WorkerChannel("agent", "session", tmp_path, tmp_path, {}, ())


@pytest.mark.parametrize(
    ("harness", "factory_name"),
    [
        ("claude", "agent_sdk_factory"), ("pi", "pi_rpc_factory"),
        ("codex", "codex_app_server_factory"), ("agy", "acp_factory"),
        ("jev", "python_worker_factory"),
    ],
)
def test_legacy_headless_factories_still_dispatch_and_wait(harness, factory_name):
    process = Mock(p2_managed=True)
    process.wait_ready.return_value = True
    factory = Mock(return_value=process)
    observer = Mock()
    launcher = HarnessLauncher(**{factory_name: factory}, process_observer=observer)
    spec = HarnessLaunchSpec(harness, "agent", True)

    assert launcher.start(spec) is process
    factory.assert_called_once_with(spec)
    process.wait_ready.assert_called_once()
    observer.assert_called_once_with(spec, process)


@pytest.mark.parametrize("harness", ["claude", "pi", "codex"])
@pytest.mark.parametrize("with_resolution", [True, False])
def test_interactive_dispatch_passes_gateway_environment(harness, with_resolution, channel):
    gateway = {
        "ANTHROPIC_BASE_URL": "http://localhost:3425",
        "OPENAI_BASE_URL": "http://localhost:3425/v1",
        "HYPRIAL_OPENAI_BASE_URL": "http://localhost:3425/v1",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "no_proxy": "127.0.0.1,localhost,::1",
    }
    native_auth = NativeAuthLaunch(channel.hyprial_home, harness, None, ("import", "manifest"))
    runtime = {"HOME": str(channel.hyprial_home), "PATH": "/fixture/bin", "TERM": "xterm"}
    excluded = {
        "HTTPS_PROXY": "http://user:synthetic-proxy@localhost:8080",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "url.https://synthetic-git@example.invalid/.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://example.invalid/",
        "SSH_AUTH_SOCK": "/fixture/socket",
    }
    runtime["HYPRIAL_WORKER_ACTOR"] = channel.actor
    composed = build_complete_child_environment(
        base={key: value for key, value in {**runtime, **gateway, **excluded}.items()
              if key not in {"ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "HYPRIAL_WORKER_ACTOR"}},
        generated={"HYPRIAL_WORKER_ACTOR": channel.actor},
    )
    complete = CompleteChildEnvironment(tuple({
        **composed.for_exec(), **gateway, "CUSTOM_PAYLOAD": "synthetic-custom-value",
    }.items()))
    launch = ChildEnvironmentLaunch(complete, channel.actor, native_auth_launch=native_auth)
    resolve = Mock(return_value=launch)
    connector = Mock()
    launcher = HarnessLauncher(
        worker_channel_factory=Mock(return_value=channel),
        child_environment_factory=resolve if with_resolution else None,
        env=None if with_resolution else {**runtime, **gateway, **excluded},
        interactive_connectors={harness: connector},
    )
    spec = HarnessLaunchSpec(harness, "agent", False)

    assert launcher.start(spec) is connector.return_value
    dispatched_spec, dispatched_channel, dispatched_launch, fallback_env = connector.call_args.args
    assert dispatched_spec is spec and dispatched_channel is channel
    if with_resolution:
        resolve.assert_called_once_with(spec, channel)
        assert dispatched_launch.native_auth_launch is native_auth
        assert dispatched_launch.environment.for_exec() == {**runtime, **gateway}
        assert fallback_env == {}
    else:
        assert dispatched_launch is None
        assert fallback_env == gateway


@pytest.mark.parametrize(
    ("harness", "code"),
    [
        ("claude", "TERMINAL_HOST_UNAVAILABLE"), ("pi", "TERMINAL_HOST_UNAVAILABLE"),
        ("codex", "TERMINAL_HOST_UNAVAILABLE"), ("agy", "UNSUPPORTED"), ("jev", "UNSUPPORTED"),
    ],
)
def test_unavailable_interactive_dispatch_reports_typed_failure(harness, code):
    with pytest.raises(HarnessStartError) as exc:
        HarnessLauncher().start(HarnessLaunchSpec(harness, "agent", False))
    assert exc.value.harness == harness
    assert exc.value.code == code == getattr(codes, code)
    assert code in ipc_errors.ALL_CODES


@pytest.mark.parametrize(
    "source", ["binding", "pinned", "grant", "complete-env", "explicit-env", "oauth-env", "gateway-url"],
)
def test_interactive_key_material_is_refused_before_connector(source, channel):
    credential = "synthetic-key"
    env = {"ANTHROPIC_API_KEY": credential}
    spec = HarnessLaunchSpec("pi", "agent", False)
    launch = ChildEnvironmentLaunch(CompleteChildEnvironment(()), channel.actor)
    if source == "binding":
        connection = ModelConnection(
            "http://localhost:3425/v1", "openai-completions", "openai-chat-completions/v1", "0" * 32, 1,
        )
        launch = BoundChildEnvironmentLaunch(
            launch.environment, launch.actor, model_binding=PiModelBinding("binding", 1, connection, "model", credential),
        )
    elif source == "pinned":
        spec = HarnessLaunchSpec("pi", "agent", False, model_binding={"bindingRef": "binding", "bindingRevision": 1})
    elif source == "grant":
        launch = ChildEnvironmentLaunch(
            CompleteChildEnvironment((("CUSTOM_NAME", credential),)), channel.actor, grants=(("grant", 1),),
        )
    elif source in {"complete-env", "oauth-env", "gateway-url"}:
        injected = {
            "complete-env": env,
            "oauth-env": {"CLAUDE_CODE_OAUTH_TOKEN": credential},
            "gateway-url": {"HYPRIAL_OPENAI_BASE_URL": f"http://localhost/v1?key={credential}"},
        }[source]
        launch = ChildEnvironmentLaunch(CompleteChildEnvironment(tuple(injected.items())), channel.actor)
    connector = Mock()
    launcher = HarnessLauncher(
        worker_channel_factory=Mock(return_value=channel),
        child_environment_factory=None if source == "explicit-env" else Mock(return_value=launch),
        env=env if source == "explicit-env" else None,
        interactive_connectors={"pi": connector},
    )

    with pytest.raises(HarnessStartError) as exc:
        launcher.start(spec)
    assert exc.value.code == codes.INTERACTIVE_KEY_CONNECTION_UNSUPPORTED
    assert exc.value.code in ipc_errors.ALL_CODES
    assert credential not in str(exc.value)
    connector.assert_not_called()


@pytest.mark.parametrize("with_resolution", [True, False])
@pytest.mark.parametrize(
    "unsafe_gateway",
    [
        {"OPENAI_BASE_URL": "https://example.invalid/v1"},
        {"ANTHROPIC_BASE_URL": "http://localhost:invalid/v1"},
        {"HYPRIAL_OPENAI_BASE_URL": "http://127.0.0.1/v1?key=synthetic"},
        {"OPENAI_BASE_URL": "http://localhost/v1/synthetic-secret"},
        {"ANTHROPIC_BASE_URL": "http://localhost:/"},
        {"NO_PROXY": "localhost,*"},
        {"no_proxy": "localhost,example.invalid"},
    ],
)
def test_interactive_gateway_must_be_loopback(with_resolution, unsafe_gateway, channel):
    launch = ChildEnvironmentLaunch(
        CompleteChildEnvironment(tuple(unsafe_gateway.items())), channel.actor,
    )
    connector = Mock()
    observer = Mock()
    launcher = HarnessLauncher(
        worker_channel_factory=Mock(return_value=channel),
        child_environment_factory=Mock(return_value=launch) if with_resolution else None,
        env=None if with_resolution else unsafe_gateway,
        interactive_connectors={"pi": connector},
        process_observer=observer,
    )

    with pytest.raises(HarnessStartError) as exc:
        launcher.start(HarnessLaunchSpec("pi", "agent", False))
    assert exc.value.code == codes.INTERACTIVE_KEY_CONNECTION_UNSUPPORTED
    connector.assert_not_called()
    observer.assert_not_called()
