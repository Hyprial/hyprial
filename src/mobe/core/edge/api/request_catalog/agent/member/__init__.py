"""Only an authenticated member relay can invoke the four report methods."""

from functools import partial

from mobe.core.runtime.harness import MemberCarrierReports
from mobe.kernel import (
    DaemonRequestError,
    IdempotencySpec,
    MethodError,
    MethodSpec,
    ipc_errors,
)

from ...registry import BoundMethod, MethodRegistry
from ...session import SESSION_TURN_REFRESH_SPEC


_TEXT = {"type": "string", "minLength": 1, "maxLength": 128}
_INT = {"type": "integer", "minimum": 0}
_BOOL = {"type": "boolean"}
_CONFIRM = {"ok": {"const": True}}
_IDENTITY = {
    "actor": {"type": "string", "minLength": 1},
    "member": _TEXT,
    "sessionRef": _TEXT,
    "producerEpoch": _TEXT,
}
_REFRESH = SESSION_TURN_REFRESH_SPEC.params_schema["properties"]


def _object(fields, optional=()):
    return {
        "type": "object",
        "properties": fields,
        "required": [k for k in fields if k not in optional],
        "additionalProperties": False,
    }


def _admit(app, params, *, trusted_message_origin=None):
    if (
        not isinstance(app, MemberCarrierReports)
        or trusted_message_origin != "member-relay"
    ):
        raise DaemonRequestError(
            ipc_errors.CALLER_NOT_AUTHORIZED, "A bound member relay is required"
        )


def _handle(handler, app, params, *, trusted_message_origin=None):
    return handler(app, params)


def _binding(suffix, handler, fields, result, optional=()):
    method = "agent.member." + suffix
    spec = MethodSpec(
        name=method,
        owner="daemon.agents",
        params_schema=_object({**_IDENTITY, **fields}, optional),
        result_schema=result,
        errors=tuple(
            MethodError(code)
            for code in (
                ipc_errors.INVALID_ARGUMENT,
                ipc_errors.CALLER_NOT_AUTHORIZED,
                ipc_errors.STALE_SESSION,
                ipc_errors.SESSION_SUPERSEDED,
            )
        ),
        mode="unary",
        mutates=False,
        retry="safe",
        audience=("bound-agent",),
        http_exposed=False,
        confirmation="none",
        idempotency=IdempotencySpec(mode="safe", scope="member-launch"),
    )
    return BoundMethod(spec, partial(_handle, handler), preauthorize=_admit)


_BINDINGS = (
    _binding(
        "carrier.hello",
        MemberCarrierReports.hello,
        {
            "channelBuildVersion": _TEXT,
            "channelProtocolVersion": _INT,
            "capabilities": _REFRESH["capabilities"],
        },
        _object(
            {**_CONFIRM, "daemonEpoch": _TEXT, "ready": _BOOL, "refreshRequired": _BOOL}
        ),
    ),
    _binding(
        "turn.started",
        MemberCarrierReports.turn_started,
        {"daemonEpoch": _TEXT, "reportId": _TEXT, "deliveryId": _TEXT},
        _object({**_CONFIRM, "startedAtMs": _INT}),
        ("deliveryId",),
    ),
    _binding(
        "turn.ended",
        MemberCarrierReports.turn_ended,
        {
            "daemonEpoch": _TEXT,
            "reportIds": {
                "type": "array",
                "items": _TEXT,
                "minItems": 1,
                "maxItems": 1000,
            },
            "status": {"enum": ["completed", "failed"]},
            "deliveryId": _TEXT,
        },
        _object({**_CONFIRM, "endedAtMs": _INT, "turnCount": _INT}),
        ("status", "deliveryId"),
    ),
    _binding(
        "turn.refresh",
        MemberCarrierReports.turn_refresh,
        {
            k: _REFRESH[k]
            for k in ("daemonEpoch", "schemaVersion", "seq", "openRuns", "capabilities")
        },
        SESSION_TURN_REFRESH_SPEC.result_schema,
    ),
)
REPORT_REGISTRY = MethodRegistry.from_bindings(_BINDINGS)
