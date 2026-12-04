"""Crash-recoverable local management bootstrap, private to the provider adapter."""

import json
import re
import secrets
from pathlib import Path

from mobe.core.runtime.ports import ModelProviderError
from mobe.kernel import read_private_file, write_private_file_atomic

from .gateway import Gateway, discover
from .service import MagpieProvider, command, locked


def _verified_gateway(gateway: Gateway) -> Gateway:
    receipt = discover(require_receipt=True)
    if receipt.url != gateway.url:
        raise ModelProviderError("gateway_identity")
    receipt.verify()
    return receipt


def _verify_admin(gateway: Gateway, secret: str) -> None:
    state = _verified_gateway(gateway).get("/v1/magpie/admin/providers", token=secret)
    if not isinstance(state.get("gateway"), dict):
        raise ModelProviderError("gateway_response")


def _new(path: Path) -> dict[str, str]:
    record = {
        "phase": "pending",
        "name": "mobe-" + secrets.token_hex(16),
        "secret": "mobe-admin-" + secrets.token_hex(32),
    }
    write_private_file_atomic(path, json.dumps(record).encode())
    return record


def _load(path: Path) -> dict[str, str]:
    try:
        data, _ = read_private_file(path, max_bytes=2048)
        record = json.loads(data)
    except FileNotFoundError:
        return _new(path)
    except (ValueError, RecursionError):
        raise ModelProviderError("private_state_invalid") from None
    if (
        not isinstance(record, dict)
        or set(record) != {"phase", "name", "secret"}
        or any(not isinstance(v, str) for v in record.values())
        or record["phase"] not in ("pending", "active")
        or not re.fullmatch(r"mobe-[0-9a-f]{32}", record["name"])
        or not re.fullmatch(r"mobe-admin-[0-9a-f]{64}", record["secret"])
    ):
        raise ModelProviderError("private_state_invalid")
    return record


def _key_id(record: dict[str, str]) -> str | None:
    lines = command("gateway-key", "list").splitlines()
    if not lines or lines[0].split()[:2] != [b"ID", b"NAME"]:
        raise ModelProviderError("management_unavailable")
    ids = []
    for line in lines[1:]:
        fields = line.split()
        if len(fields) >= 2 and fields[1] == record["name"].encode():
            expected_mask = ("…" + record["secret"][-4:]).encode()
            if fields[2:4] != [b"enabled", expected_mask] or not re.fullmatch(
                rb"[0-9a-f]{24}", fields[0]
            ):
                raise ModelProviderError("management_unavailable")
            ids.append(fields[0].decode("ascii"))
    if len(ids) > 1:
        raise ModelProviderError("management_unavailable")
    return ids[0] if ids else None


class MagpieManagement:
    def __init__(self, provider: MagpieProvider) -> None:
        self._provider = provider

    def ensure_admin(self) -> None:
        self._session()

    def request(self, path: str, body: dict | None = None) -> dict:
        gateway, secret = self._session()
        try:
            return _verified_gateway(gateway).request('/v1/magpie/admin/' + path, token=secret, payload=body)
        except ModelProviderError as error:
            if body is not None and error.reason == 'gateway_response':
                raise ModelProviderError('outcome_unknown') from None
            raise

    def _session(self) -> tuple[Gateway, str]:
        gateway, _ = self._provider.ready()
        directory = self._provider.directory
        with locked(directory, "admin.lock"):
            _verified_gateway(gateway)
            path = directory / "admin.json"
            record = _load(path)
            if record["phase"] == "active":
                try:
                    _verify_admin(gateway, record["secret"])
                    return gateway, record['secret']
                except ModelProviderError as error:
                    if (
                        error.reason != "authorization_rejected"
                        or _key_id(record) is not None
                    ):
                        raise
                record = _new(path)
            name = record["name"]
            key_id = _key_id(record)
            if key_id is None:
                command(
                    "gateway-key",
                    "add",
                    name,
                    "--key",
                    "-",
                    input_value=record["secret"].encode(),
                )
                key_id = _key_id(record)
            if key_id is None:
                raise ModelProviderError("management_unavailable")
            command("gateway-key", "admin", key_id, "local")
            _verify_admin(gateway, record["secret"])
            record["phase"] = "active"
            write_private_file_atomic(path, json.dumps(record).encode())
            return gateway, record['secret']
