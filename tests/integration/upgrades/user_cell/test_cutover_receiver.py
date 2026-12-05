"""Exercise single receiving-device handoff with two isolated loopback peers."""

from __future__ import annotations

import socket
import sys
from contextlib import ExitStack

from scripts.verify.user_cell_device_handoff import A, B, Peer, scenario


def test_cutover_waits_for_original_receipt(tmp_path, monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"tcp/127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setenv("MOBE_PEER_DISCOVERY", "0")
    with ExitStack() as stack:
        peers = []
        for device, option in ((A, "--listen"), (B, "--connect")):
            state = tmp_path / device
            state.mkdir(mode=0o700)
            monkeypatch.setenv("MOBE_HOME", str(state))
            peer = Peer(
                [
                    sys.executable,
                    "-m",
                    "tests.support.user_cell.handoff_peer",
                    "--state",
                    str(state),
                    "--device",
                    device,
                    option,
                    endpoint,
                ]
            )
            stack.callback(peer.close)
            peers.append(peer)
        old, new = peers
        result = scenario(old, new)
        assert (result["oldPushes"], result["newPushes"]) == (2, 1)
        assert result["recovered"] == ["posted-1", "posted-2"]
        old.call("close")
        new.call("close")
