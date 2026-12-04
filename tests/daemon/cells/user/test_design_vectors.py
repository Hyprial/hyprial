"""UC03 preparation covers fixture integrity, stable IDs and the shared writer rule."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from mobe.core.domain.cells.codec import CELL_SCHEMA, verify
from mobe.core.domain.cells.model import Cell, CellBinding, CellScope
from mobe.kernel import is_device_id_segment, is_user_id_segment, subject_cell_id

FIXTURES = Path(__file__).with_name("fixtures")
FIRST_LOGIN = json.loads((FIXTURES / "zero-member.json").read_text(encoding="utf-8"))
VECTORS = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
CASES = VECTORS["cases"]
CONTEXT = VECTORS["context"]


def test_first_login_has_a_stable_identity_before_device_registration() -> None:
    uid = "u." + CONTEXT["committedSub"]
    assert is_user_id_segment(uid)
    assert FIRST_LOGIN["schema"] == CELL_SCHEMA
    assert FIRST_LOGIN["kind"] == "user"
    assert FIRST_LOGIN["binding"] == {"type": "subject", "value": uid}
    assert FIRST_LOGIN["authority"] == "user:" + uid
    assert FIRST_LOGIN["cellId"] == subject_cell_id("user", uid)
    assert FIRST_LOGIN["params"] == {"user.issuer": CONTEXT["trustedIssuer"]}
    assert FIRST_LOGIN["members"] == []
    assert CellScope.from_json(FIRST_LOGIN["scope"]) == CellScope.owner()


def test_cases_are_distinct_and_have_a_verification_stage() -> None:
    assert len({case["id"] for case in CASES}) == len(CASES)
    assert Counter(case["stage"] for case in CASES) == {"codec": 7, "writer": 6, "adoption": 4}
    assert {case["expect"] for case in CASES} == {"accept", "reject"}
    for case in CASES:
        assert case["expect"] in {"accept", "reject"}
        assert case.get("context", {}).keys() <= CONTEXT.keys()
        if case["expect"] == "reject":
            assert case.get("context") or case.get("document")


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["expect"] == "accept"], ids=lambda c: c["id"],
)
def test_positive_samples_keep_the_id_and_use_public_device_refs(case: dict) -> None:
    document = FIRST_LOGIN | case.get("document", {})
    binding = CellBinding.from_json(document["binding"])
    assert binding.derive(document["kind"], document["authority"]) == FIRST_LOGIN["cellId"]
    assert document["cellId"] == FIRST_LOGIN["cellId"]
    for member in document["members"]:
        assert member["role"] == "device"
        assert is_device_id_segment(member["ref"])


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["stage"] == "writer" or c["id"] == "first-login"],
    ids=lambda c: c["id"],
)
def test_shared_writer_rule_with_an_existing_owner_scoped_cell(case: dict) -> None:
    context = CONTEXT | case.get("context", {})
    document = FIRST_LOGIN | case.get("document", {})
    binding = CellBinding.subject("a." + "b" * 26)
    cell = Cell(
        cell_id=subject_cell_id("agent", binding.value),
        kind="agent",
        binding=binding,
        authority=document["authority"],
        scope=CellScope.from_json(document["scope"]),
        name=document["name"],
    )
    reason = verify(
        cell,
        authors=context["authors"],
        space_owner=context["spaceOwner"],
        space_role=context["spaceRole"],
        writer_of=context["writerBindings"].get,
    )
    assert (reason is None) == (case["expect"] == "accept")
    assert reason == case.get("writerReason")
