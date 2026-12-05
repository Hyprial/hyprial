"""Recovery uses the current committed login, independently of devices and transport."""

from dataclasses import replace
import json

import pytest

from mobe.core.app.onboarding.lifecycle.user_cell import (
    CellRuntimeUnavailable, ensure_login_cell, login_cell_status, recover_login_cell,
)
from mobe.core.domain.cells.model import CellMember
from mobe.core.domain.cells.runtime import CACHE_FILENAME, CellCache, read_cached_cell
from mobe.identity import (
    OIDC_IDENTITY_MODE, IdentitySnapshot, IdentityTransactionLock, remove_logout_artifacts,
)
from mobe.kernel import subject_cell_id
from tests.daemon.onboarding.wire.wire_support import commit_test_account

ISSUER = "https://issuer.example.test"
SUB = "12345678-1234-4321-8123-123456789abc"
OWNER = "alice"
ACTIVE = IdentitySnapshot(OWNER, OIDC_IDENTITY_MODE, ISSUER, SUB)
PIN = {"issuer": ISSUER, "userId": SUB, "owner": OWNER}
CELL_ID = subject_cell_id("user", "u." + SUB)


def commit(home, *, username="Alice", pin=PIN):
    commit_test_account(home, owner=OWNER, issuer=ISSUER, user_id=SUB, username=username, pin=pin)


def test_restart_replays_identity_only_commit_and_rename_preserves_later_revision(tmp_path):
    home, state = tmp_path / "home", tmp_path / "state"
    commit(home)
    assert login_cell_status(home, state, ACTIVE) is None
    assert not (state / CACHE_FILENAME).exists()
    recover_login_cell(home, state, ACTIVE, lock_held=False)
    cell = read_cached_cell(state / CACHE_FILENAME, CELL_ID)
    assert cell is not None and not cell.members
    assert login_cell_status(home, state, ACTIVE) == {
        "cellId": CELL_ID, "localRevision": 1, "replication": "pending",
    }
    later = replace(cell, revision=2, members=(CellMember("d." + "1" * 32, "device"),))
    cache = CellCache(state / CACHE_FILENAME)
    try:
        cache.put(later, dirty=False)
        cache.record_replica(later, "another-admitted-node")
    finally:
        cache.close()
    commit(home, username="Renamed")
    with IdentityTransactionLock.acquire(home):
        assert ensure_login_cell(home, state, ACTIVE) == later
        recover_login_cell(home, state, ACTIVE, lock_held=True)
    assert login_cell_status(home, state, ACTIVE) == {
        "cellId": CELL_ID, "localRevision": 2, "replication": "confirmed",
    }
    assert read_cached_cell(state / CACHE_FILENAME, CELL_ID) == later


def test_logout_keeps_permanent_pin_but_cannot_create_or_report_a_cell(tmp_path):
    home, state = tmp_path / "home", tmp_path / "state"
    commit(home)
    remove_logout_artifacts(home)
    assert json.loads((home / "settings.json").read_text())["homeAccount"] == PIN
    recover_login_cell(home, state, ACTIVE, lock_held=False)
    assert login_cell_status(home, state, ACTIVE) is None
    with IdentityTransactionLock.acquire(home), pytest.raises(CellRuntimeUnavailable):
        ensure_login_cell(home, state, ACTIVE)
    assert not (state / CACHE_FILENAME).exists()


@pytest.mark.parametrize("mismatch", [{"userId": "another-sub"}, {"issuer": "https://other.test"}, {"owner": "bob"}])
def test_conflicting_home_binding_writes_no_cell(tmp_path, mismatch):
    home, state = tmp_path / "home", tmp_path / "state"
    commit(home, pin={**PIN, **mismatch})
    with IdentityTransactionLock.acquire(home), pytest.raises(CellRuntimeUnavailable, match="authority-unbound"):
        ensure_login_cell(home, state, ACTIVE)
    assert login_cell_status(home, state, ACTIVE) is None
    assert not (state / CACHE_FILENAME).exists()
