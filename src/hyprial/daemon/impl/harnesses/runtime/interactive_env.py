"""Environment fields admitted to a daemon-owned interactive harness."""

from collections.abc import Mapping
from urllib.parse import urlsplit

_GATEWAY_URLS = frozenset({
    "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "HYPRIAL_ANTHROPIC_BASE_URL",
    "HYPRIAL_OPENAI_BASE_URL",
})
_NO_PROXY = frozenset({"NO_PROXY", "no_proxy"})
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_RUNTIME_NAMES = frozenset({
    "PATH", "SYSTEMROOT", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    "TERM", "COLORTERM", "TERM_PROGRAM", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
    "XDG_DATA_HOME", "XDG_STATE_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
    "PI_CODING_AGENT_DIR",
    "HYPRIAL_HOME", "HARNESS_STATE_DIR", "HYPRIAL_AGENT_DIR", "HYPRIAL_AGENT_SESSION",
    "HYPRIAL_WORKER_ACTOR", "HYPRIAL_WORKER_SESSION_REF", "HYPRIAL_WORKER_SESSION_REF_FILE",
    "HYPRIAL_MANAGED_WORKER", "HYPRIAL_OWNER", "HYPRIAL_NODE_ID", "HYPRIAL_CLAUDE_EXECUTABLE",
})


def safe_gateway_setting(name: str, value: str) -> bool:
    if name in _NO_PROXY:
        return all(host.strip() in _LOOPBACK for host in value.split(","))
    if name not in _GATEWAY_URLS or any(
        char.isspace() or ord(char) < 32 or char in "\\?#" for char in value
    ):
        return False
    try:
        url = urlsplit(value)
        port = url.port
        return (
            url.scheme in {"http", "https"}
            and url.hostname in _LOOPBACK
            and url.username is None
            and url.password is None
            and url.path in {"", "/", "/v1", "/v1/"}
            and not url.netloc.endswith(":")
            and (port is None or port > 0)
        )
    except ValueError:
        return False


def project_interactive_environment(
    environment: Mapping[str, str], *, include_runtime: bool
) -> dict[str, str]:
    projected = {
        name: value for name, value in environment.items()
        if include_runtime and name in _RUNTIME_NAMES
    }
    for name in _GATEWAY_URLS | _NO_PROXY:
        value = environment.get(name)
        if not value:
            continue
        if not safe_gateway_setting(name, value):
            raise ValueError("interactive gateway settings must refer to loopback without credentials")
        projected[name] = value
    return projected
