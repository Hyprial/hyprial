"""Fixtures shared by the private core supervisor tests.

Decision record (S3 private core supervisor, merge 2026-12-03)
- ``tmp_path`` here is a short directory, not pytest's own.  Every test in
  this directory hands it to the supervisor, or to the private environment
  builder, as the home; the private core's holder socket path grows from
  that home (``<home>/state/hc/core/hc.holder.deadbeef.sock``, 38 bytes
  after the home) and must fit the local IPC limit, 107 bytes on Linux.  A
  home may therefore be at most 69 bytes there.
- pytest's own ``tmp_path`` names the directory after the test and broke
  that budget on CI: under ``/home/runner/work/_temp/pytest-tmp/...`` a
  30-character test name made the path 114 bytes, and 15 cases in this
  directory were refused with ``HcSocketPathTooLongError`` while passing
  on a short local temporary directory.  The refusal itself is covered on
  purpose, with an explicit limit, by
  ``test_environment.py::test_holder_socket_length_is_checked_before_start``
  and ``test_unified_agent_start.py::test_socket_length_refusal_precedes_creation``.
- ``mktemp("hc")`` keeps the directory name to three characters.  With the
  CI prefix that leaves about 20 bytes.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def tmp_path(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("hc")
