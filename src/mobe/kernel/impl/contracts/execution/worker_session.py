"""Read a worker carrier claim without establishing daemon identity."""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import stat
from typing import TypeVar


_Binding = TypeVar("_Binding")


def _file_session_ref(raw_path: str, unverified: Callable[[str], Exception]) -> str:
    """Read one carrier-owned session ref without following unsafe files."""

    path = Path(raw_path)
    try:
        if not path.is_absolute():
            raise ValueError("path must be absolute")
        no_follow = getattr(os, "O_NOFOLLOW", 0)
        if not no_follow and path.is_symlink():
            raise ValueError("path must not be a symlink")
        descriptor = os.open(path, os.O_RDONLY | no_follow)
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError("path is not a regular file")
            effective_uid = getattr(os, "geteuid", lambda: metadata.st_uid)()
            if metadata.st_uid != effective_uid or metadata.st_mode & 0o077:
                raise ValueError("file must be owned by this user and mode 0600")
            if metadata.st_size > 4096:
                raise ValueError("file is too large")
            session_ref = stream.read(4097).strip()
        if not session_ref or any(character.isspace() for character in session_ref):
            raise ValueError("file must contain one non-empty session ref")
        return session_ref
    except (OSError, UnicodeError, ValueError) as error:
        raise unverified(
            f"interactive agent session binding is unreadable or unsafe: {error}",
        ) from error


def read_worker_session_claim(
    bind: Callable[[str, str], _Binding],
    unverified: Callable[[str], Exception],
) -> _Binding | None:
    """Read one carrier claim and construct the caller’s binding or error."""

    actor = os.environ.get("MOBE_WORKER_ACTOR")
    session_ref = os.environ.get("MOBE_WORKER_SESSION_REF")
    session_ref_file = os.environ.get("MOBE_WORKER_SESSION_REF_FILE")
    if session_ref and session_ref_file:
        raise unverified(
            "agent session has conflicting direct and file-backed bindings",
        )
    if session_ref_file:
        session_ref = _file_session_ref(session_ref_file, unverified)
    if actor and session_ref:
        return bind(actor, session_ref)
    marker = os.environ.get("MOBE_MANAGED_WORKER") or os.environ.get(
        "MOBE_AGENT_SESSION"
    )
    if actor or session_ref or session_ref_file or marker:
        missing = [
            name
            for name, value in (
                ("MOBE_WORKER_ACTOR", actor),
                ("MOBE_WORKER_SESSION_REF or MOBE_WORKER_SESSION_REF_FILE", session_ref),
            )
            if not value
        ]
        raise unverified(
            "agent session context without its complete binding "
            f"(missing {', '.join(missing)}); refusing to write under the "
            "human identity -- the carrier must inject the full binding",
        )
    return None
