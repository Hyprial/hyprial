"""Local operator query for the current member terminal."""

from mobe.kernel import (
    DaemonRequestError,
    IdempotencySpec,
    MethodError,
    MethodSpec,
    ipc_errors,
)

from ...registry import BoundMethod

_STRING = {"type": "string", "minLength": 1}
SPEC = MethodSpec(
    name="agent.tui.attach",
    owner="daemon.agents",
    params_schema={
        "type": "object",
        "properties": {"name": _STRING, "member": _STRING, "previousTerminal": _STRING},
        "required": ["name"],
        "additionalProperties": False,
    },
    result_schema={
        "type": "object",
        "properties": {"state": {"type": "string"}, "terminal": _STRING},
        "additionalProperties": False,
        "oneOf": [
            {
                "type": "object",
                "properties": {"state": {"const": "attach"}, "terminal": _STRING},
                "required": ["state", "terminal"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {"state": {"enum": ["pending", "ended"]}},
                "required": ["state"],
                "additionalProperties": False,
            },
        ],
    },
    errors=(
        MethodError(ipc_errors.CALLER_NOT_AUTHORIZED),
        MethodError(ipc_errors.INVALID_ARGUMENT),
        MethodError(ipc_errors.AGENT_NOT_FOUND),
        MethodError(ipc_errors.TERMINAL_HOST_UNAVAILABLE),
        MethodError(ipc_errors.TERMINAL_SOCKET_PATH_TOO_LONG),
    ),
    mode="unary",
    mutates=False,
    retry="safe",
    audience=("local-operator",),
    http_exposed=False,
    confirmation="none",
    idempotency=IdempotencySpec(mode="safe", scope="member-terminal"),
)


def admit(app, params, *, trusted_message_origin=None):
    if trusted_message_origin == "ipc":
        operator, _ = app._identity_binding_operator(
            dict(params), trusted_message_origin="ipc"
        )
        if operator:
            return
    raise DaemonRequestError(
        ipc_errors.CALLER_NOT_AUTHORIZED, "Terminal attach requires local operator IPC"
    )


def attach(app, params, *, trusted_message_origin=None):
    return app._ipc_agent_tui_attach(dict(params))


BINDING = BoundMethod(SPEC, attach, preauthorize=admit)
