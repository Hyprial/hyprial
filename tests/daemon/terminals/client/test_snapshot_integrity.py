"""Only a complete hc terminal enumeration can establish absence on restore."""

from pathlib import Path

import pytest

from mobe.core.app.terminals.client.protocol import HcTransportError, parse_snapshot
from mobe.core.app.terminals.client.rpc import HcClient


@pytest.fixture(params=["list", "snapshot"])
def terminals(request, monkeypatch):
    if request.param == "snapshot":
        return lambda payload: parse_snapshot(payload).terminals
    client = HcClient(Path("unused"))

    def list_records(payload):
        monkeypatch.setattr(client, "_request", lambda method, params: payload)
        return client.terminal_list()

    return list_records


def test_explicit_empty_enumeration_is_complete(terminals):
    assert terminals({"terminals": []}) == ()


@pytest.mark.parametrize("payload", [
    {}, {"terminals": None}, {"terminals": {}}, {"terminals": ""},
    {"terminals": [{"address": "t1", "state": "live"}, None]},
    {"terminals": [{"state": "live"}]},
    {"terminals": [{"address": None, "state": "live"}]},
    {"terminals": [{"address": "t1", "state": None}]},
])
def test_incomplete_enumeration_is_a_transport_failure(terminals, payload):
    with pytest.raises(HcTransportError):
        terminals(payload)
