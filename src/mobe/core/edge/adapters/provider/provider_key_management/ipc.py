"""Operator-only IPC declarations and handlers for agent key grants."""
from __future__ import annotations

import logging
from functools import partial
from typing import Any, Mapping

from mobe.kernel import (
    DaemonRequestError,
    HttpBinding,
    IdentityBinding,
    IdempotencySpec,
    MethodError,
    MethodSpec,
    ipc_errors,
)
from .api import (
    AGENT_PROVIDER_ALLOW,
    AGENT_PROVIDER_REVOKE,
    AGENT_PROVIDER_STATUS,
    PROVIDER_KEY_METHODS,
)

_LOG = logging.getLogger(__name__)
_OWNER = "daemon.provider-keys"
_READS = frozenset({AGENT_PROVIDER_STATUS})
_AGENT_SCOPED = frozenset({AGENT_PROVIDER_ALLOW, AGENT_PROVIDER_REVOKE, AGENT_PROVIDER_STATUS})
_IDENTITY_PARAMS = ("actor", "sessionRef")
_REFUSED = "provider key methods accept only a local operator over ipc"
_FAILED = "provider key operation failed"

_NAME = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"}
_KEY_ID = {"type": "string", "pattern": "^pk\\.[a-z2-7]{26}$"}
_ENV_NAMES = {"type": "array", "minItems": 1, "maxItems": 8, "uniqueItems": True,
              "items": {"type": "string", "pattern": "^[A-Z][A-Z0-9_]*$"}}
_AGENT_REF = {"type": "string", "minLength": 1, "maxLength": 512}
_EXPECTED_AGENT = {
    "type": "object",
    "properties": {"uri": {"type": "string", "minLength": 1},
                   "createdAtMs": {"type": "integer", "minimum": 0}},
    "required": ["uri", "createdAtMs"], "additionalProperties": False,
}
_TIME = {"type": "integer", "minimum": 0}
_TIME_OR_NULL = {"type": ["integer", "null"], "minimum": 0}
_POSITIVE_OR_NULL = {"type": ["integer", "null"], "minimum": 1}
_STRING = {"type": "string"}
_STRING_OR_NULL = {"type": ["string", "null"]}
_SIX = (
    ipc_errors.PROVIDER_GRANT_MISSING, ipc_errors.PROVIDER_GRANT_REVOKED,
    ipc_errors.PROVIDER_KEY_NOT_FOUND, ipc_errors.PROVIDER_KEY_RECIPIENT_PENDING,
    ipc_errors.PROVIDER_KEY_UNSEAL_FAILED, ipc_errors.PROVIDER_KEY_SIGNATURE_INVALID,
)


def _object(properties: Mapping[str, Any], required: tuple[str, ...] | None = None) -> dict:
    """A closed JSON object schema; every property is required unless stated."""
    return {"type": "object", "properties": dict(properties),
            "required": list(properties if required is None else required),
            "additionalProperties": False}


_LEGACY_REF = {
    "type": ["object", "null"],
    "properties": {"entryId": _STRING, "fieldName": _STRING,
                   "revision": {"type": "integer", "minimum": 1}},
    "required": ["entryId", "fieldName", "revision"], "additionalProperties": False,
}
_GRANT_VIEW = _object({
    "agent": _STRING, "agentId": _STRING, "actor": _STRING, "grantId": _STRING,
    "provider": _STRING, "owner": _STRING, "keyId": _STRING_OR_NULL,
    "state": {"enum": ["active", "revoked", "awaiting-key"]},
    "seq": {"type": "integer", "minimum": 1}, "dekVersion": _POSITIVE_OR_NULL,
    "issuedAt": _TIME_OR_NULL, "expiresAt": _TIME_OR_NULL,
    "environmentNames": {"type": "array", "items": _STRING},
    "recipientKeyId": _STRING_OR_NULL, "legacyRef": _LEGACY_REF,
})
_GRANT_STATUS = _object({
    "grantId": _STRING, "provider": _STRING,
    "state": {"enum": ["ok", "missing", "revoked", "awaiting-key", "recipient-pending",
                       "unseal-failed", "signature-invalid", "key-not-found", "unavailable"]},
    "code": {"enum": [None, *_SIX, ipc_errors.PROVIDER_STORE_UNAVAILABLE]},
    "owner": _STRING_OR_NULL, "keyId": _STRING_OR_NULL,
    "seq": {"type": ["integer", "null"], "minimum": 1}, "dekVersion": _POSITIVE_OR_NULL,
    "expiresAt": _TIME_OR_NULL, "unsealable": {"type": "boolean"},
})

_PARAMS_BY_METHOD = {
    AGENT_PROVIDER_ALLOW: _object({"agent": _AGENT_REF, "provider": _NAME, "keyId": _KEY_ID,
                                   "environmentNames": _ENV_NAMES, "replace": {"type": "boolean"},
                                   "expectedAgent": _EXPECTED_AGENT}, ("agent", "provider")),
    AGENT_PROVIDER_REVOKE: _object({"agent": _AGENT_REF, "provider": _NAME,
                                    "expectedAgent": _EXPECTED_AGENT}, ("agent", "provider")),
    AGENT_PROVIDER_STATUS: _object({"agent": _AGENT_REF, "provider": _NAME,
                                    "expectedAgent": _EXPECTED_AGENT}, ("agent",)),
}

_RESULTS_BY_METHOD = {
    AGENT_PROVIDER_ALLOW: _object({"grant": _GRANT_VIEW, "changed": {"type": "boolean"}}),
    AGENT_PROVIDER_REVOKE: _object({
        "grant": _GRANT_VIEW, "changed": {"type": "boolean"},
        "restart": _object({"state": {"enum": ["not-running", "not-supported"]}}),
    }),
    AGENT_PROVIDER_STATUS: _object({"agent": _STRING, "agentId": _STRING, "actor": _STRING,
                                    "grants": {"type": "array", "items": _GRANT_STATUS}}),
}

_COMMON = (
    (ipc_errors.INVALID_ARGUMENT, "Parameters do not match the declared schema."),
    (ipc_errors.CALLER_NOT_AUTHORIZED, "Only a local operator over ipc may call this method."),
    (ipc_errors.PROVIDER_STORE_UNAVAILABLE, "Owner store, gate or trust anchor unavailable."),
    (ipc_errors.PROVIDER_STORE_CONFLICT, "Conditional write still conflicted after retries."),
)
_SIGNING = (
    (ipc_errors.USER_KEY_ABSENT, "No local user signing key."),
    (ipc_errors.USER_KEY_UNBOUND, "Owner signing key is not bound or signing is disabled."),
    (ipc_errors.USER_KEY_BINDING_EXPIRED, "Owner signing key binding expired."),
    (ipc_errors.USER_KEY_QUARANTINED, "Owner signing key is quarantined."),
)
_AGENT = (
    (ipc_errors.AGENT_NOT_FOUND, "Target agent is not in the local registry."),
    (ipc_errors.AGENT_INCARNATION_MISMATCH, "expectedAgent does not match the agent incarnation."),
)
_USER_AGENT = (ipc_errors.USER_AGENT_IMMUTABLE,
               "The agent is the owner's user agent, which holds no credential.")
_NOT_FOUND = (ipc_errors.PROVIDER_KEY_NOT_FOUND, "Key does not exist or is deleted.")
_INVALID = (ipc_errors.PROVIDER_KEY_SIGNATURE_INVALID, "A signed record failed verification.")
_ERRORS_BY_METHOD = {
    AGENT_PROVIDER_ALLOW: (*_COMMON, *_SIGNING, *_AGENT, _USER_AGENT, _NOT_FOUND, _INVALID,
                           (ipc_errors.PROVIDER_KEY_RECIPIENT_PENDING,
                            "This device is not a recipient of the key."),
                           (ipc_errors.PROVIDER_CREDENTIAL_EXISTS,
                            "Another key holds the slot and replace was not given.")),
    AGENT_PROVIDER_REVOKE: (*_COMMON, *_SIGNING, *_AGENT, _INVALID,
                            (ipc_errors.PROVIDER_GRANT_MISSING, "The slot never had a grant.")),
    AGENT_PROVIDER_STATUS: (*_COMMON, *_AGENT),
}


def _spec(method: str) -> MethodSpec:
    read = method in _READS
    retry = "safe" if read else "never"
    return MethodSpec(
        name=method, owner=_OWNER,
        params_schema=_PARAMS_BY_METHOD[method], result_schema=_RESULTS_BY_METHOD[method],
        errors=tuple(MethodError(code=code, description=description)
                     for code, description in _ERRORS_BY_METHOD[method]),
        mode="unary", mutates=not read, retry=retry,
        audience=("local-operator",), http_exposed=True,
        http_binding=HttpBinding(IdentityBinding("none")), confirmation="none",
        idempotency=IdempotencySpec(mode=retry, scope="owner-provider-key"),
    )


def preauthorize(method: str, app: Any, params: Mapping[str, Any], *,
                 trusted_message_origin: str | None = None) -> None:
    """Refuse every caller except a non-interactive local operator over ipc, before schema checks."""
    refused = trusted_message_origin != "ipc" or any(key in params for key in _IDENTITY_PARAMS)
    if not refused:
        peer_pid = getattr(getattr(app, "_ipc_peer", None), "pid", None)
        if peer_pid is not None:
            interactive = getattr(app, "_interactive_identity_binding_peer", None)
            refused = interactive is None or bool(interactive(peer_pid))
    if refused:
        raise DaemonRequestError(ipc_errors.CALLER_NOT_AUTHORIZED, _REFUSED)


def handle(method: str, app: Any, params: Mapping[str, Any], *,
           trusted_message_origin: str | None = None) -> Any:
    """Re-check the caller, then run one provider-key operation on the owner service."""
    preauthorize(method, app, params, trusted_message_origin=trusted_message_origin)
    try:
        return _dispatch(method, app, params)
    except DaemonRequestError:
        raise
    except (NameError, ImportError):
        raise
    except Exception as error:  # noqa: BLE001
        _LOG.warning("provider key method %s failed with %s", method, type(error).__name__)
        raise DaemonRequestError(ipc_errors.DAEMON_ERROR, _FAILED) from None


def _dispatch(method: str, app: Any, params: Mapping[str, Any]) -> Any:
    from .context import resolve_agent, service_for

    service = service_for(app)
    if method not in _AGENT_SCOPED:
        raise DaemonRequestError(ipc_errors.DAEMON_ERROR, _FAILED)
    agent = resolve_agent(app, params["agent"], params.get("expectedAgent"))
    if method == AGENT_PROVIDER_ALLOW:
        return service.allow(agent=agent, provider=params["provider"], key_id=params.get("keyId"),
                             environment_names=params.get("environmentNames"),
                             replace=params.get("replace", False))
    if method == AGENT_PROVIDER_REVOKE:
        return service.revoke(agent=agent, grant_id=params["provider"])
    return service.status(agent=agent, provider=params.get("provider"))


PROVIDER_KEY_BINDINGS = tuple(
    (_spec(name), partial(handle, name)) for name in sorted(PROVIDER_KEY_METHODS)
)
