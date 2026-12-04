"""User Cell lifecycle through a real cache, the spaces port and a local OrgFS."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from hyprial.daemon.impl.cells.codec import decode
from hyprial.daemon.impl.cells.model import CellBinding, CellError, CellMember
from hyprial.daemon.impl.cells.ports import CellSpec, SpaceRef
from hyprial.daemon.impl.cells.runtime import CellCache
from hyprial.daemon.impl.cells.runtime.layout import cell_path
from hyprial.daemon.impl.cells.runtime.mirror import CellMirror
from hyprial.daemon.impl.composition.cells.spaces import CellSpaces
from hyprial.daemon.impl.orgfs import LocalOrgFs

from tests.daemon.cells.runtime.cell_runtime_support import identity_for, runtime

IDENTITY = replace(identity_for("user:alice", "https://id.example"), home_bound=True)
SPEC = CellSpec(
    kind="user",
    binding=CellBinding.subject(IDENTITY.authority.removeprefix("user:")),
    params={"user.issuer": IDENTITY.issuer},
)
OTHER_PARAMS = {"user.issuer": "https://other.example"}


def test_local_intent_and_fresh_replica_share_the_same_identity(tmp_path: Path) -> None:
    fs = LocalOrgFs(author=IDENTITY.writer)
    first, _ = runtime(tmp_path, fs, identity=IDENTITY)
    cell = first.ensure(SPEC)
    assert not fs.spaces()
    with pytest.raises(CellError, match="committed identity"):
        first.ensure(replace(SPEC, params=OTHER_PARAMS))
    with pytest.raises(CellError, match="committed identity"):
        first.update(cell.cell_id, params=OTHER_PARAMS)
    with pytest.raises(CellError):
        first.update(cell.cell_id, members=[CellMember("not-a-device", "device")])
    assert first.lookup(cell.cell_id) == cell
    assert first.ensure(SPEC) == cell
    member = CellMember("d." + "1" * 32, "device")
    revised = first.update(cell.cell_id, name="Alice", members=[member])
    first.run_once()
    assert not first.dirty()
    first.close()

    home, = CellSpaces(fs).home_spaces()
    path = cell_path("user", cell.cell_id)
    assert decode(fs.read_text_snapshot(home.space_id, path).content) == revised
    assert fs.document_authors(home.space_id, path) == (IDENTITY.writer,)
    reader, _ = runtime(tmp_path, fs, identity=IDENTITY, name="reader.sqlite3")
    reader.run_once()
    assert reader.lookup(cell.cell_id) == revised
    reader.close()

    wrong, _ = runtime(tmp_path, fs, identity=replace(IDENTITY, issuer=OTHER_PARAMS["user.issuer"]))
    assert wrong.lookup(cell.cell_id) is None
    wrong.run_once()
    assert wrong.lookup(cell.cell_id) is None
    wrong.close()


def test_rejected_cache_does_not_hide_a_valid_replica(tmp_path: Path) -> None:
    fs = LocalOrgFs(author=IDENTITY.writer)
    first, _ = runtime(tmp_path, fs, identity=IDENTITY)
    cell = first.ensure(SPEC)
    first.run_once()
    first.close()
    cache = CellCache(tmp_path / "cells.sqlite3")
    cache.put(replace(cell, params=OTHER_PARAMS), dirty=True)
    cache.close()
    recovered, _ = runtime(tmp_path, fs, identity=IDENTITY)
    assert recovered.lookup(cell.cell_id) is None
    recovered.run_once()
    assert recovered.lookup(cell.cell_id) == cell
    recovered.close()


def test_writes_reject_wrong_space_before_creating_a_directory(tmp_path: Path) -> None:
    fs = LocalOrgFs(author=IDENTITY.writer)
    cells, _ = runtime(tmp_path, fs, identity=IDENTITY)
    cell = cells.ensure(SPEC)
    foreign = fs.create_space("group-demo")
    space = SpaceRef(foreign.space_id, IDENTITY.writer, "org", "group-demo")
    with pytest.raises(CellError):
        CellMirror(fs, identity=IDENTITY).write(space, cell, None)
    assert "cells" not in {entry.name for entry in fs.listdir(space.space_id, "")}
    cells.close()


def test_missing_committed_issuer_cannot_create_a_user_cell(tmp_path: Path) -> None:
    fs = LocalOrgFs(author=IDENTITY.writer)
    cells, _ = runtime(tmp_path, fs, identity=replace(IDENTITY, issuer=""))
    with pytest.raises(CellError) as failure:
        cells.ensure(SPEC)
    assert failure.value.code == "authority-unbound"
    assert not cells.index().of_kind("user")
    assert not fs.spaces()
    cells.close()
