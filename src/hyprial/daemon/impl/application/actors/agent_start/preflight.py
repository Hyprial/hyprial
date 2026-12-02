"""Read member launch evidence before changing the Agent or its launch intent."""

from pathlib import Path
from urllib.parse import urlsplit

from hyprial.identity import AgentAlreadyRunning, AgentHomeError, AgentSecretStore
from hyprial.kernel import DaemonRequestError, hc_core_socket_path, ipc_errors
from hyprial.daemon.impl.terminals import HcClient, terminal_errors
from hyprial.daemon.impl.terminals.supervisor.environment import (
    validate_hc_socket_paths,
)
from hyprial.daemon.impl.terminals.supervisor.naming import parse_member_terminal_labels


def safe_gateway_setting(name, value):
    if name in {"NO_PROXY", "no_proxy"}:
        return all(
            host.strip() in {"127.0.0.1", "localhost", "::1"}
            for host in value.split(",")
        )
    if name not in {
        "ANTHROPIC_BASE_URL",
        "OPENAI_BASE_URL",
        "HYPRIAL_ANTHROPIC_BASE_URL",
        "HYPRIAL_OPENAI_BASE_URL",
    }:
        return False
    try:
        url = urlsplit(value)
        return (
            url.scheme in {"http", "https"}
            and url.hostname in {"127.0.0.1", "localhost", "::1"}
            and url.username is None
            and url.password is None
            and not url.query
            and not url.fragment
        )
    except ValueError:
        return False


def requires_secret(app, agent, harness):
    registry = app._agent_registry
    if agent is None:
        default = registry.default_claude_credential() if harness == "claude" else None
        return default is not None and default["kind"] != "native"
    if registry.secret_inventory(agent.actor):
        return True
    if not registry.home_enabled:
        return False
    try:
        receipt = registry.home_receipt(
            agent.actor, expected_entity_token=agent.entity_token
        )
    except AgentHomeError as error:
        if error.category == "not-provisioned":
            return False
        raise
    home = Path(receipt.path)
    if not (home / "secrets.sqlite").exists():
        return False
    return any(
        not safe_gateway_setting(item.field, item.value)
        for item in AgentSecretStore(home, read_only=True).list()
    )


def matches_member(row, name, member):
    observed = (
        row.get("member") or str(row.get("id", "")).partition(":")[2] or row.get("name")
    )
    return row.get("name") == name and observed == (member or name)


def check_member(app, agent, spec):
    if not spec.headless and requires_secret(app, agent, spec.harness):
        raise DaemonRequestError(
            ipc_errors.INTERACTIVE_KEY_CONNECTION_UNSUPPORTED,
            "Interactive launches require native authentication without injected credentials.",
        )
    if agent is not None and app._harnesses is not None:
        for row in app._harnesses.status():
            if not matches_member(row, spec.name, spec.member):
                continue
            if row.get("state") in {"stopping", "finishing", "draining"}:
                raise DaemonRequestError(
                    ipc_errors.TERMINAL_STILL_FINISHING,
                    "The previous member process is still exiting.",
                )
            if row.get("running") is True or row.get("state") == "running":
                raise DaemonRequestError(
                    AgentAlreadyRunning.code,
                    "Member already running. Use 'hyprial agent tui attach' for an interactive member.",
                )
    if not spec.headless:
        with terminal_errors():
            validate_hc_socket_paths(app.hyprial_home)
    socket = hc_core_socket_path(app.hyprial_home)
    if agent is None or not socket.exists():
        return
    with terminal_errors():
        terminals = HcClient(socket).terminal_list(all=False)
    for terminal in terminals:
        identity = parse_member_terminal_labels(terminal.labels)
        if (
            identity
            and identity["agent_id"] == agent.agent_id
            and identity["member"] == spec.member
            and terminal.state == "live"
        ):
            if any(
                row.name == spec.name
                and row.member == spec.member
                and row.status == "running"
                for row in app.desired_state.load().harnesses
            ):
                raise DaemonRequestError(
                    AgentAlreadyRunning.code,
                    "Member already running. Use 'hyprial agent tui attach'.",
                )
            raise DaemonRequestError(
                ipc_errors.TERMINAL_STILL_FINISHING,
                "The previous member terminal is still live.",
            )
