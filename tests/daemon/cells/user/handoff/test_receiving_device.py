"""One selected device, a lost reply and an offline handoff."""

import json
from pathlib import Path

import pytest

from mobe.core.domain.cells.codec import decode, encode
from mobe.core.domain.cells.model import CellError

A = "d." + "1" * 32
B = "d." + "2" * 32
C = "d." + "3" * 32
FIXTURE = Path(__file__).parents[1] / "fixtures" / "zero-member.json"


def selected(device=A, epoch=1):
    document = json.loads(FIXTURE.read_bytes())
    document["members"] = [{"ref": ref, "role": "device"} for ref in (A, B)]
    document["revision"] = epoch + 1
    document["params"]["user.delivery"] = {
        "device": device,
        "epoch": epoch,
        "adapter": "work",
        "route": "inbox",
    }
    return document


def test_selected_registered_device_round_trips():
    document = selected()
    assert json.loads(encode(decode(json.dumps(document)))) == document


@pytest.mark.parametrize(
    "patch",
    [
        {"device": C},
        {"epoch": True},
        {"epoch": 0},
        {"epoch": 3},
        {"route": ""},
        {"adapter": "../state"},
        {"token": "private"},
    ],
)
def test_invalid_selection_refused(patch):
    document = selected()
    document["params"]["user.delivery"].update(patch)
    with pytest.raises(CellError):
        decode(json.dumps(document))
