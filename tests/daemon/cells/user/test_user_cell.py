"""Run the approved UC03 corpus through the Cell codec and owner-home replica."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobe.core.domain.cells.codec import decode, encode
from mobe.core.domain.cells.model import CellError
from mobe.core.domain.cells.ports import CellIdentity, SpaceRef
from mobe.core.domain.cells.runtime.layout import cell_path
from mobe.core.domain.cells.runtime.mirror import CellMirror, Rejection, RemoteCopy
from mobe.core.edge.adapters.storage.replicated_spaces import LocalOrgFs

FIXTURES = Path(__file__).with_name("fixtures")
ZERO_MEMBER = json.loads((FIXTURES / "zero-member.json").read_text(encoding="utf-8"))
CORPUS = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_codec_and_replica_admission(case: dict) -> None:
    document = ZERO_MEMBER | case.get("document", {})
    wire = json.dumps(document)
    if case["stage"] == "codec":
        if case["expect"] == "reject":
            with pytest.raises(CellError):
                decode(wire)
        else:
            assert json.loads(encode(decode(wire))) == document
        return

    context = CORPUS["context"] | case.get("context", {})
    identity = CellIdentity(
        authority="user:u." + context["committedSub"],
        issuer=context["trustedIssuer"],
        writer="user:demo",
        home_bound=True,
    )
    fs = LocalOrgFs(author=context["spaceOwner"])
    space_id = fs.create_space("home").space_id
    fs.mkdir(space_id, "cells")
    fs.mkdir(space_id, "cells/user")
    path = cell_path("user", document["cellId"])
    fs.write_text(space_id, path, wire)
    mirror = CellMirror(fs, identity=identity)
    space = SpaceRef(space_id, context["spaceOwner"], context["spaceRole"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fs, "document_authors", lambda *_: tuple(context["authors"]))
        result = mirror.read(space, "user", document["cellId"], context["writerBindings"].get)
    if case["expect"] == "accept":
        assert isinstance(result, RemoteCopy)
        assert json.loads(encode(result.cell)) == document
    else:
        assert isinstance(result, Rejection)
        if "writerReason" in case:
            assert result.reason == case["writerReason"]
