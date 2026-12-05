"""Daemon requests for the operator's model service accounts."""

from functools import partial

from mobe.kernel import (
    DaemonRequestError,
    HttpBinding,
    IdentityBinding,
    MethodError,
    MethodSpec,
    ipc_errors,
)
from mobe.core.runtime.ports import ModelProviderError


def obj(properties, required=None):
    return {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
        "required": list(properties if required is None else required),
    }


def items(schema):
    return {"type": "array", "items": schema}


NAME = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"}
TEXT = {"type": "string", "minLength": 1, "maxLength": 512}
SECRET = {
    "type": "string",
    "minLength": 1,
    "maxLength": 16384,
    "writeOnly": True,
    "not": {"type": "string", "pattern": "[\\r\\n]"},
}
FLAG = {"type": "boolean"}
KEY = obj({"keyId": TEXT, "enabled": FLAG})
ACCOUNT = obj({"accountId": TEXT, "enabled": FLAG})
PROVIDER = obj(
    {"provider": NAME, "enabled": FLAG, "keys": items(KEY), "accounts": items(ACCOUNT)}
)
OP = obj({"operationId": NAME})
FLOW = obj(
    {
        "operationId": NAME,
        "state": {"enum": ["installing", "waiting", "done", "failed", "canceled"]},
        "verificationUrl": {"type": "string"},
        "userCode": TEXT,
    },
    ["operationId", "state"],
)
LOGIN = obj(
    {"provider": NAME, "kind": {"enum": ["api-key", "subscription"]}, "secret": SECRET, "new": FLAG},
    ["provider", "kind"],
)
LOGIN["oneOf"] = [
    {
        "type": "object",
        "properties": {"kind": {"const": "api-key"}},
        "required": ["secret"],
    },
    {
        "type": "object",
        "properties": {"kind": {"const": "subscription"}},
        "not": {"type": "object", "anyOf": [{"type": "object", "required": [key]} for key in ("secret", "new")]},
    },
]
TARGET = obj({"provider": NAME, "accountId": TEXT, "keyId": TEXT}, ["provider"])
TARGET["oneOf"] = [
    {"type": "object", "required": ["accountId"]},
    {"type": "object", "required": ["keyId"]},
]
READY = obj({"provider": NAME, "state": {"const": "ready"}})
REMOVED = {
    **TARGET,
    "properties": {**TARGET["properties"], "state": {"const": "removed"}},
    "required": ["provider", "state"],
}
METHODS = {
    "user.provider.list": (obj({"provider": NAME}, []), obj({"providers": items(PROVIDER)})),
    "user.provider.login": (
        LOGIN,
        {
            **obj(
                {
                    **FLOW["properties"],
                    **READY["properties"],
                    "state": {"type": "string"},
                },
                ["state"],
            ),
            "oneOf": [READY, FLOW],
        },
    ),
    "user.provider.logout": (TARGET, REMOVED),
    "user.provider.login.status": (OP, FLOW),
    "user.provider.login.cancel": (OP, obj({"operationId": NAME, "accepted": {"const": True}})),
    "user.provider.login.callback": (obj({"operationId": NAME, "callbackUrl": SECRET}), FLOW),
}
_ERRORS = {
    "unknown_preset": (ipc_errors.TARGET_NOT_FOUND, "No matching gateway preset or configured account service."),
    "already_configured": (ipc_errors.MODEL_CONFIGURATION_CONFLICT, "This ID is already configured."),
    "target_not_found": (
        ipc_errors.TARGET_NOT_FOUND,
        "The requested account, key or login does not exist.",
    ),
    "last_key_in_use": (
        ipc_errors.MODEL_CONFIGURATION_CONFLICT,
        "Enable another key before removing the last key in use.",
    ),
    "account_discovery_disabled": (
        ipc_errors.MODEL_AUTH_UNAVAILABLE,
        "Enable subscription account discovery in the model gateway.",
    ),
    "outcome_unknown": (
        ipc_errors.SUBMIT_OUTCOME_UNKNOWN,
        "The operation outcome could not be confirmed.",
    ),
    "invalid_key": (ipc_errors.INVALID_ARGUMENT, "Supply exactly one API key."),
    "request_refused": (
        ipc_errors.MODEL_UPSTREAM_ERROR,
        "The model service refused the request.",
    ),
}
_UNAVAILABLE = (
    ipc_errors.SERVICE_UNAVAILABLE,
    "The model account service is unavailable.",
)


def handle(action, app, params, *, trusted_message_origin=None):
    from ..model import admit

    admit(app, params, trusted_message_origin=trusted_message_origin)
    for name in ("secret", "callbackUrl"):
        if name in params:
            try:
                length = len(params[name].encode("utf-8"))
            except UnicodeEncodeError:
                length = 0
            if not 1 <= length <= 16384:
                raise DaemonRequestError(
                    ipc_errors.INVALID_ARGUMENT,
                    "Write-only input must fit in 16384 UTF-8 bytes.",
                )
    accounts = app.provider_accounts
    try:
        if action == "list":
            return accounts.list_accounts(params.get("provider"))
        if action == "logout":
            return accounts.logout(**params)
        if action == "login":
            if params["kind"] == "api-key":
                return accounts.import_key(params["provider"], params["secret"], new=params.get("new", False))
            return accounts.begin(params["provider"])
        operation = params["operationId"]
        if action == "login.callback":
            return accounts.callback(operation, params["callbackUrl"])
        if action == "login.cancel":
            return accounts.cancel(operation)
        return accounts.status(operation)
    except ModelProviderError as error:
        code, message = _ERRORS.get(error.reason, _UNAVAILABLE)
    except Exception:
        code, message = ipc_errors.DAEMON_ERROR, "Model account operation failed."
    raise DaemonRequestError(code, message)


def binding(name, schemas):
    action = name.removeprefix("user.provider.")
    read = action in ("list", "login.status")
    errors = {code for code, _ in (*_ERRORS.values(), _UNAVAILABLE)} | {
        ipc_errors.CALLER_NOT_AUTHORIZED, ipc_errors.DAEMON_ERROR
    }
    return MethodSpec(
        name=name,
        owner="daemon.provider-accounts",
        params_schema=schemas[0],
        result_schema=schemas[1],
        errors=tuple(MethodError(code) for code in sorted(errors)),
        mode="unary",
        mutates=not read,
        retry="safe" if read else "never",
        audience=("local-operator",),
        http_exposed=True,
        http_binding=HttpBinding(IdentityBinding("none")),
    ), partial(handle, action)


BINDINGS = tuple(binding(name, schemas) for name, schemas in METHODS.items())
