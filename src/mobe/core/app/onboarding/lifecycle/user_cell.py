"""Commit the first owner cell while daemon admission holds the identity transaction."""

from contextlib import nullcontext
from pathlib import Path
import sqlite3
import time

from mobe.core.domain.cells.model import Cell, CellBinding, CellError, CellScope
from mobe.core.domain.cells.ports import CellIdentity
from mobe.core.domain.cells.interface import (
    CellRuntimeUnavailable, committed_user_storage, open_identity_cache,
)
import mobe.identity as identity_api
from mobe.identity import (
    OIDC_IDENTITY_MODE, IdentityRecordError, IdentitySnapshot, IdentityTransactionLock,
    normalize_issuer, read_home_binding, read_identity_snapshot,
)
from mobe.kernel import canonical_user_uri, subject_cell_id


_RECOVERY_CODES = {
    "authority-unbound": "USER_CELL_AUTHORITY_UNBOUND",
    "cache-unreadable": "USER_CELL_CACHE_UNREADABLE",
}
_RECOVERY_MESSAGES = {
    "USER_CELL_AUTHORITY_UNBOUND": (
        "restore the pinned home binding for the committed login, then restart"
    ),
    "USER_CELL_CACHE_UNREADABLE": (
        "restore or move aside the unreadable cells cache, then restart"
    ),
    "USER_CELL_RECOVERY_FAILED": (
        "repair the committed home binding or cells cache, then restart"
    ),
}


class UserCellRecoveryError(RuntimeError):
    """A fail-closed startup recovery error with an actionable diagnostic code."""

    def __init__(self, code: str) -> None:
        super().__init__(_RECOVERY_MESSAGES[code])
        self.code = code


def matches_home_binding(home: Path, authority: str, issuer: str, writer: str) -> bool:
    if not issuer.strip():
        return False
    try:
        binding = read_home_binding(home, pinned_only=True)
    except IdentityRecordError:
        return False
    return (
        binding is not None and authority == "user:u." + binding.user_id
        and normalize_issuer(issuer) == binding.issuer and writer == "user:" + binding.owner
    )


def _login_identity(home: Path, expected: IdentitySnapshot) -> CellIdentity | None:
    if expected.mode != OIDC_IDENTITY_MODE or not expected.owner or not expected.user_id or not expected.issuer:
        return None
    if read_identity_snapshot(home) != expected:
        raise CellRuntimeUnavailable("login-generation-changed")
    authority = canonical_user_uri("u." + expected.user_id)
    writer = canonical_user_uri(expected.owner)
    if not matches_home_binding(home, authority, expected.issuer, writer):
        raise CellRuntimeUnavailable("authority-unbound")
    return CellIdentity(authority, expected.issuer, writer, home_bound=True)


def ensure_login_cell(home: Path, state_dir: Path, expected: IdentitySnapshot) -> Cell | None:
    """Called under the login transaction. An owner-only identity has no stable subject."""
    identity = _login_identity(home, expected)
    if identity is None:
        return None
    if identity_api.read_login_generation(home) is None:
        raise CellRuntimeUnavailable("login-generation-missing")
    subject = identity.authority.removeprefix("user:")
    issuer = normalize_issuer(identity.issuer)
    cell = Cell(
        cell_id=subject_cell_id("user", subject), kind="user", authority=identity.authority,
        scope=CellScope.owner(), binding=CellBinding.subject(subject), params={"user.issuer": issuer},
        updated_at_ms=time.time_ns() // 1_000_000,
    )
    cache = open_identity_cache(state_dir, identity)
    try:
        return cache.ensure_user(cell)
    finally:
        cache.close()


def recover_login_cell(home: Path, state_dir: Path, expected: IdentitySnapshot, *, lock_held: bool) -> None:
    """Replay a committed login before the serving runtime loads its local cell cache."""
    if not expected.owner or not expected.user_id or not expected.issuer:
        return
    with nullcontext() if lock_held else IdentityTransactionLock.acquire(home):
        try:
            current = read_identity_snapshot(home)
            if current != expected or identity_api.read_login_generation(home) is None:
                return
            ensure_login_cell(home, state_dir, expected)
        except (CellError, CellRuntimeUnavailable, IdentityRecordError, OSError, ValueError, sqlite3.Error) as error:
            reason = getattr(error, "reason", None) or getattr(error, "code", None)
            code = (
                _RECOVERY_CODES.get(reason, "USER_CELL_RECOVERY_FAILED")
                if isinstance(reason, str)
                else "USER_CELL_RECOVERY_FAILED"
            )
            raise UserCellRecoveryError(code) from error


def login_cell_status(home: Path, state_dir: Path, expected: IdentitySnapshot) -> dict[str, str | int] | None:
    """Project only evidence for the active, pinned login. Status never creates a cell."""
    try:
        identity = _login_identity(home, expected)
        if identity is None:
            return None
        generation = identity_api.read_login_generation(home)
        if generation is None:
            return None
        subject = identity.authority.removeprefix("user:")
        issuer = normalize_issuer(identity.issuer)
        cell_id = subject_cell_id("user", subject)
        stored = committed_user_storage(state_dir, identity, cell_id, issuer)
        if stored is None or identity_api.read_login_generation(home) != generation or read_identity_snapshot(home) != expected:
            return None
    except (CellError, CellRuntimeUnavailable, IdentityRecordError, OSError, ValueError, sqlite3.Error):
        return None
    revision, replicated = stored
    return {"cellId": cell_id, "localRevision": revision, "replication": "confirmed" if replicated else "pending"}
