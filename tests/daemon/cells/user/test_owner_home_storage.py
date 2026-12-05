"""Owner-home selection and ACL enforcement for a user without an organization."""

from __future__ import annotations

import pytest

from mobe.core.app.composition.cells.spaces import OWNER_HOME_KIND, OWNER_HOME_NAME, CellSpaces
from mobe.core.edge.adapters.storage.replicated_spaces import LocalOrgFs
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError


def test_shared_orphan_is_never_adopted_as_an_owner_home() -> None:
    fs = LocalOrgFs(author="user:alice")
    shared = fs.create_space(OWNER_HOME_NAME)
    fs.invite(shared.space_id, "user:bob", "ro")
    spaces = CellSpaces(fs)
    assert not spaces.home_spaces("user:alice")
    home = spaces.private_space("user:alice")
    assert home is not None and home.space_id != shared.space_id
    assert {row.user for row in fs.members(home.space_id)} == {"user:alice"}
    assert fs.space_meta(shared.space_id).get("kind") is None


def test_private_home_keeps_its_access_when_another_conversation_starts() -> None:
    fs = LocalOrgFs(author="user:alice")
    home = CellSpaces(fs).private_space("user:alice")
    assert home is not None
    with pytest.raises(OrgFsError):
        fs.invite(home.space_id, "user:bob", "ro")
    with pytest.raises(OrgFsError):
        fs.update_space_meta(home.space_id, {"kind": "chat"})
    assert fs.space_meta(home.space_id)["kind"] == OWNER_HOME_KIND
    assert [row.user for row in fs.members(home.space_id)] == ["user:alice"]
    chat = fs.create_space("chat")
    assert fs.invite(chat.space_id, "user:bob", "ro").user == "user:bob"


def test_shared_space_cannot_be_relabelled_as_private() -> None:
    fs = LocalOrgFs(author="user:alice")
    shared = fs.create_space(OWNER_HOME_NAME)
    fs.invite(shared.space_id, "user:bob", "rw")
    with pytest.raises(OrgFsError):
        fs.update_space_meta(shared.space_id, {"kind": OWNER_HOME_KIND})
    assert fs.space_meta(shared.space_id).get("kind") is None
