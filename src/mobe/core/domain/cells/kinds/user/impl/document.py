"""User Cell document and committed owner identity rules."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from mobe.core.domain.cells.model import Cell, CellError
from mobe.core.domain.cells.ports import CellIdentity, SpaceRef
from mobe.identity import normalize_issuer
from mobe.kernel import is_device_id_segment

from .selection import ReceivingDevice

_DOCUMENT_FIELDS = {
    "schema", "kind", "cellId", "binding", "authority", "scope", "name",
    "members", "params", "permissions", "revision", "retired", "updatedAtMs",
}


def validate_user_document(document: dict[str, Any], members: list[Any]) -> None:
    if document.keys() != _DOCUMENT_FIELDS:
        raise CellError("invalid-cell", "unexpected or missing user cell field")
    for value, fields in (
        (document["binding"], {"type", "value"}),
        (document["scope"], {"kind", "org"}),
    ):
        if not isinstance(value, dict) or value.keys() != fields:
            raise CellError("invalid-cell", "invalid user cell binding or scope fields")
    for member in members:
        if not isinstance(member, dict) or member.keys() != {"ref", "role"}:
            raise CellError("invalid-cell", "invalid user cell member fields")
    if document["permissions"] != {}:
        raise CellError("invalid-cell", "user cell permissions must be empty")


def validate_user_cell(cell: Cell) -> None:
    if cell.binding.type != "subject" or cell.authority != "user:" + cell.binding.value:
        raise CellError("invalid-cell", "user authority must match its bound subject")
    if cell.scope.kind != "owner" or cell.permissions.grants:
        raise CellError("invalid-cell", "user cell requires owner scope and empty permissions")
    if any(m.role != "device" or not is_device_id_segment(m.ref) for m in cell.members):
        raise CellError("invalid-cell", "user members must be device references")
    issuer = cell.params.get("user.issuer")
    if cell.params.keys() - {"user.issuer", "user.delivery"} or not isinstance(issuer, str) or not issuer.strip():
        raise CellError("invalid-cell", "user cell requires a public issuer")
    ReceivingDevice.from_cell(cell)
    if issuer != normalize_issuer(issuer):
        raise CellError("invalid-cell", "user issuer must be canonical")


def user_identity_error(
    authority: str, params: Mapping[str, Any], identity: CellIdentity | None,
) -> str | None:
    """Match the proposed owner and issuer against the serving identity."""
    if identity is None or not identity.home_bound or not identity.issuer.strip() or not identity.writer:
        return "authority-unbound"
    if authority != identity.authority:
        return "subject-mismatch"
    if params.get("user.issuer") != normalize_issuer(identity.issuer):
        return "issuer-mismatch"
    return None


def is_user_home(space: SpaceRef, identity: CellIdentity | None) -> bool:
    return (
        identity is not None and identity.home_bound and bool(identity.issuer.strip()) and bool(identity.writer)
        and space.role == "owner-home" and space.org is None and space.owner == identity.writer
    )
