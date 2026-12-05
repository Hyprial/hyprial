"""A committed User Cell survives a lost write and has separate peer evidence."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from mobe.core.domain.cells.runtime.layout import cell_path
from tests.daemon.cells.runtime.cell_runtime_support import runtime
from tests.daemon.cells.user.test_user_runtime import IDENTITY, SPEC
from tests.daemon.orgfs.mesh.replication.state_support import open_state_peers


@pytest.fixture
def peers(tmp_path, monkeypatch):
    yield from open_state_peers(tmp_path, monkeypatch)


def test_durable_owner_write_and_revision_specific_replica_receipt(tmp_path, peers):
    peers.network.drop_updates = True
    first = peers.add("node-a", IDENTITY.writer)
    cells, _ = runtime(tmp_path, first.fs, identity=IDENTITY)
    barrier = Barrier(2, timeout=5)

    def ensure():
        barrier.wait()
        return cells.ensure(SPEC)

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(ensure) for _ in range(2)]
        a, b = (future.result(timeout=10) for future in futures)
    assert a == b
    assert cells.storage_status(a.cell_id).local_revision == a.revision
    assert cells.storage_status(a.cell_id).replica_node is None
    assert a.cell_id in cells.dirty()
    cells.close()

    cells, _ = runtime(tmp_path, first.fs, identity=IDENTITY)
    try:
        assert cells.ensure(SPEC) == a
        assert a.cell_id in cells.dirty()
        cells.run_once()
        home, = first.fs.spaces()
        assert a.cell_id not in cells.dirty()
        assert cells.storage_status(a.cell_id).replica_node is None
        second = peers.add("node-b", IDENTITY.writer)
        first.sync(home.space_id)
        second.fs.join(home.space_id)
        for _ in range(3):
            peers.pull_all(home.space_id)
        path = cell_path("user", a.cell_id)
        assert second.fs.read_text(home.space_id, path)[0] == first.fs.read_text(home.space_id, path)[0]
        cells.run_once()
        assert cells.storage_status(a.cell_id).replica_node == second.node_id
        cells.close()
        cells, _ = runtime(tmp_path, first.fs, identity=IDENTITY)
        assert cells.storage_status(a.cell_id).replica_node == second.node_id
        updated = cells.update(a.cell_id, name="Changed")
        assert cells.storage_status(a.cell_id).local_revision == updated.revision
        assert cells.storage_status(a.cell_id).replica_node is None
        cells.run_once()
        assert cells.storage_status(a.cell_id).replica_node is None
        for _ in range(3):
            peers.pull_all(home.space_id)
        cells.run_once()
        assert cells.storage_status(a.cell_id).replica_node == second.node_id
    finally:
        cells.close()


def test_reopen_after_space_commit_before_copy_checkpoint(tmp_path, peers, monkeypatch):
    from mobe.core.domain.cells.persistence.cache import CellCache

    node = peers.add("node-a", IDENTITY.writer)
    cells, _ = runtime(tmp_path, node.fs, identity=IDENTITY)
    cell = cells.ensure(SPEC)

    def interrupted(*args):
        raise OSError("injected interruption after the OrgFS commit")

    with monkeypatch.context() as patch:
        patch.setattr(CellCache, "set_copy", interrupted)
        cells.run_once()
    home, = node.fs.spaces()
    path = cell_path("user", cell.cell_id)
    written = node.fs.read_text_snapshot(home.space_id, path)
    assert cell.cell_id in cells.dirty()
    cells.close()
    reopened, _ = runtime(tmp_path, node.fs, identity=IDENTITY)
    try:
        reopened.run_once()
        assert reopened.ensure(SPEC) == cell
        assert cell.cell_id not in reopened.dirty()
        assert node.fs.read_text_snapshot(home.space_id, path) == written
        assert reopened.storage_status(cell.cell_id).replica_node is None
    finally:
        reopened.close()
