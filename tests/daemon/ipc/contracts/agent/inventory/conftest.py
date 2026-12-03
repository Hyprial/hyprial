"""Shared fixtures for the agent error-enumeration tests.

Decision record (S4 merge, 2026-12-03)
- ``pinned_binary`` moved here from ``test_start_inventory.py``: the unified
  member start tests joined this directory and use the same fixture, and a
  fixture defined twice would let the two files fake a different PATH.
"""

from __future__ import annotations

import pytest

from pathlib import Path

from .enumeration import _application


@pytest.fixture
def app():
    import tempfile

    with tempfile.TemporaryDirectory(prefix="hyprial-stop-inventory-") as directory:
        application = _application(Path(directory))
        try:
            yield application
        finally:
            application._close()
            application._close_home_lease()


@pytest.fixture
def pinned_binary(monkeypatch):
    import shutil as shutil_module

    monkeypatch.setattr(shutil_module, "which", lambda name: f"/fake/bin/{name}")
