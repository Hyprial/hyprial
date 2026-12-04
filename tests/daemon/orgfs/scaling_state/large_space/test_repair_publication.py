# Decisions (phase F1 round 2, F1 report §9-3, 2026-11-25):
# - Finding: the frontier repairs verification commits are local tree
#   commits like any other: each is published and the peer has it within
#   milliseconds.  What kept ``synced`` false in the first measurement was
#   that the writer's only observation of the peer predated the repairs and
#   nothing pulled again; the due tick's "local vectors not observed" pull
#   (ruling on F1 item 4) closes that.
# - The C6 synthetic rows carry a ``contentFrontier`` behind their content,
#   so verifying them produces repair commits; 600 documents are enough.
# - B is a passive receiver and query responder. With no reverse pulls or
#   updates, A's explicit pull and first tick are the only repair producers
#   before the publication cutoff. Both finish enqueueing before they return.
"""Verification's frontier repairs are published and reach the peer."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import shutil
import time

import pytest

from mobe.core.edge.adapters.storage.replicated_spaces.sync import covers

from ...runtime_state.support import Peers, eventually
from ..synthetic import AUTHOR
from .test_runtime_open import _build


@pytest.fixture(autouse=True)
def _isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MOBE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "harness-state"))
    monkeypatch.setenv("MOBE_PEER_DISCOVERY", "0")


def _tree(peer, space_id: str) -> bytes:
    return peer.fs.sync_host(space_id).read_vectors(("tree",))["tree"]


def test_repair_commits_are_published_reach_the_peer_and_one_due_tick_restores_synced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "nodes"
    space_id = _build(root / "node-a", 600)
    shutil.copytree(root / "node-a", root / "node-b")
    peers = Peers(root)
    try:
        a = peers.add("node-a", AUTHOR)
        runtime = a.runtime
        assert runtime is not None
        sync = a.sync(space_id)
        registry = a.fs._registry(space_id)  # noqa: SLF001
        committed: Counter[tuple[bytes, bytes]] = Counter()
        published: Counter[tuple[bytes, bytes]] = Counter()
        after_commit = a.fs._after_local_commit  # noqa: SLF001
        original_publish = sync.publish

        def record_commit(space, current, appends, deletes):
            if current is registry:
                for doc_id, update in appends:
                    if doc_id == "tree":
                        committed[update, current.tree.doc.get_state()] += 1
            return after_commit(space, current, appends, deletes)

        def publish(doc_id: str, update: bytes, vector: bytes) -> None:
            if doc_id == "tree":
                published[update, vector] += 1
            original_publish(doc_id, update, vector)

        monkeypatch.setattr(a.fs, "_after_local_commit", record_commit)
        monkeypatch.setattr(sync, "publish", publish)
        b = peers.add("node-b", AUTHOR)
        receiver = b.sync(space_id)
        monkeypatch.setattr(receiver, "publish", lambda _doc_id, _update, _vector: None)
        monkeypatch.setattr(receiver, "schedule_sync_from", lambda _peer: False)
        assert sync.sync_from(b.node_id) == 0
        repairs_before = registry.frontier_repairs

        runtime.anti_entropy_tick(time.monotonic())

        assert registry.frontier_repairs > repairs_before
        assert committed
        repaired_tree = _tree(a, space_id)
        eventually(lambda: _assert(covers(_tree(b, space_id), repaired_tree)), timeout=5.0)
        assert a.fs.drain_broadcasts((space_id,))
        assert published == committed
        assert runtime.status(space_id).synced is not True

        due = runtime._directory_sync_due
        assert due is not None
        runtime.anti_entropy_tick(due)
        eventually(lambda: _assert(runtime.status(space_id).synced is True), timeout=5.0)
    finally:
        peers.close()


def _assert(condition: bool) -> None:
    assert condition
