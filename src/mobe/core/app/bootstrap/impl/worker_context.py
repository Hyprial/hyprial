"""Shell composition binding for the worker identity reader."""

from __future__ import annotations

from typing import Any


def worker_session_binding() -> Any:
    from mobe.identity import worker_session_binding as _reader

    return _reader()
