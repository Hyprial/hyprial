"""Operator account operations against the local management API."""

import re
from urllib.parse import parse_qsl, urlsplit

from mobe.core.runtime.ports import ModelProviderError

from .admin import MagpieManagement


_FLOW_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _text(row: dict, field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value or not value.isprintable():
        raise ModelProviderError("gateway_response")
    return value


def _rows(row, field, *, nullable=False):
    rows = row.get(field)
    if nullable and rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(obj, dict) for obj in rows):
        raise ModelProviderError("gateway_response")
    return rows


def _flag(row, name):
    if type(row.get(name)) is not bool:
        raise ModelProviderError("gateway_response")
    return row[name]


def _members(rows, source_id, output_id):
    members = [
        {output_id: _text(row, source_id), "enabled": _flag(row, "on")} for row in rows
    ]
    if len({row[output_id] for row in members}) != len(members):
        raise ModelProviderError("gateway_response")
    return members


def _operation_path(operation_id):
    if not _FLOW_ID.fullmatch(operation_id):
        raise ModelProviderError("invalid_operation")
    return "signin/" + operation_id


def _flow(row, expected=None):
    operation = _text(row, "id")
    state = _text(row, "state")
    if (
        not _FLOW_ID.fullmatch(operation)
        or expected is not None
        and operation != expected
        or state not in ("installing", "waiting", "done", "failed", "canceled")
    ):
        raise ModelProviderError("gateway_response")
    result = {"operationId": operation, "state": state}
    if state == "waiting" and row.get("url"):
        url = _text(row, "url")
        try:
            parts = urlsplit(url)
            valid = (
                parts.scheme == "https"
                and parts.hostname
                and parts.username is None
                and not parts.fragment
            )
            forbidden = {
                "access_token",
                "refresh_token",
                "id_token",
                "client_secret",
                "code",
            }
            valid = valid and not any(
                name.lower() in forbidden for name, _ in parse_qsl(parts.query)
            )
        except ValueError:
            valid = False
        if not valid:
            raise ModelProviderError("gateway_response")
        result["verificationUrl"] = url
    if state == "waiting" and row.get("code"):
        result["userCode"] = _text(row, "code")
    return result


class MagpieAccounts:
    def __init__(self, management: MagpieManagement):
        self._management = management

    def _catalog(self, provider=None):
        state = self._management.request("providers")
        if state.get("fileError"):
            raise ModelProviderError("gateway_response")
        providers = {}
        agents = {}
        for row in _rows(state, "providers"):
            name = _text(row, "id")
            if provider is not None and name != provider:
                continue
            if name in providers:
                raise ModelProviderError("gateway_response")
            account = row.get("account")
            accounts = []
            if account is not None:
                if not isinstance(account, dict):
                    raise ModelProviderError("gateway_response")
                agents[name] = _text(account, "agent")
                accounts = _members(
                    _rows(account, "logins", nullable=True), "user", "accountId"
                )
            providers[name] = {
                "provider": name,
                "enabled": not _flag(row, "off"),
                "keys": _members(_rows(row, "keyList", nullable=True), "id", "keyId"),
                "accounts": accounts,
            }
        return providers, agents

    def list_accounts(self, provider=None):
        rows, _ = self._catalog(provider)
        return {"providers": list(rows.values())}

    def import_key(self, provider, secret):
        if (
            not secret
            or any(c.isspace() or c in ",;，；" for c in secret)
            or secret.strip("\"'`") != secret
            or len(secret.encode("utf-8", "replace")) > 16384
        ):
            raise ModelProviderError("invalid_key")
        providers, _ = self._catalog(provider)
        if provider not in providers:
            raise ModelProviderError("provider_not_configured")
        state = self._management.request("keys/import", {"id": provider, "key": secret})
        if (state.get("added"), state.get("had")) not in (
            (1, None),
            (None, 1),
            (1, 0),
            (0, 1),
        ):
            raise ModelProviderError("outcome_unknown")
        return {"provider": provider, "state": "ready"}

    def logout(self, provider, *, keyId=None, accountId=None):
        providers, agents = self._catalog(provider)
        if (keyId is None) == (accountId is None):
            raise ModelProviderError("invalid_target")
        field, group, ident = (
            ("accountId", "accounts", accountId)
            if keyId is None
            else ("keyId", "keys", keyId)
        )

        def present(rows):
            return any(
                row[field] == ident for row in rows.get(provider, {}).get(group, [])
            )

        if not present(providers):
            raise ModelProviderError("target_not_found")
        if keyId is not None:
            self._management.request("keys/remove", {"id": provider, "ref": keyId})
        else:
            self._management.request(
                "login/forget", {"agent": agents[provider], "user": accountId}
            )
        try:
            after, _ = self._catalog(provider)
        except ModelProviderError:
            raise ModelProviderError("outcome_unknown") from None
        if present(after):
            raise ModelProviderError("outcome_unknown")
        return {"provider": provider, field: ident, "state": "removed"}

    def begin(self, provider):
        return _flow(self._management.request("signin", {"agent": provider}))

    def status(self, operation_id):
        return _flow(
            self._management.request(_operation_path(operation_id)), operation_id
        )

    def cancel(self, operation_id):
        self._management.request(_operation_path(operation_id) + "/cancel", {})
        return {"operationId": operation_id, "accepted": True}

    def callback(self, operation_id, url):
        self._management.request(
            _operation_path(operation_id) + "/callback", {"url": url}
        )
        return self.status(operation_id)
