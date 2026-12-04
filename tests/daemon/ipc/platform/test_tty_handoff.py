"""Exercise operator transport on a private local endpoint with real PTYs."""

from array import array
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

import pytest

from mobe.core.edge.api.ipc import server
from mobe.kernel import (
    LocalIpcStream,
    RequestPortError,
    connect_local_ipc,
    daemon_request,
    listen_local_ipc,
)


class Host(server._IpcServerMixin):
    def __init__(self, state):
        self._ipc_clients_lock = threading.Lock()
        self._ipc_closing = self._ipc_force_closing = False
        self.stop_event = threading.Event()
        self._ipc_client_states = {}
        self._ipc_clients = set()
        self._ipc_client_threads = set()
        self._ipc_client_slots = threading.BoundedSemaphore(64)
        self._ipc_clients_high_water = 0
        self._ipc_peer = threading.local()
        self.state = state
        self.launches = []
        self.errors = []
        self.viewer = None
        self.program = "print('attached', flush=True)"

    def _log(self, *args, **kwargs):
        self.errors.append((args, kwargs))

    def _timed_handle(self, method, params, _trusted_message_origin=None):
        assert _trusted_message_origin == "ipc" and method == "agent.tui.attach"
        if self.state == "denied":
            raise RequestPortError("CALLER_NOT_AUTHORIZED", "not an operator")
        if self.state == "attach":
            return {"state": "attach", "terminal": "member-ref"}
        return {"state": self.state}

    def _start_operator_tty_attach(self, params, terminal_ref, tty_fd, peer_pid):
        self.launches.append((params, terminal_ref, peer_pid))
        assert os.isatty(tty_fd) and not os.get_inheritable(tty_fd)
        self.viewer = subprocess.Popen(
            [sys.executable, "-I", "-c", self.program],
            stdin=tty_fd,
            stdout=tty_fd,
            stderr=tty_fd,
        )
        return self.viewer


@contextmanager
def serving(endpoint, host, *, foreign=False, count=1):
    listener = listen_local_ipc(endpoint, backlog=1)
    listener.settimeout(3)
    errors = []

    def accept():
        try:
            for _ in range(count):
                stream, peer = listener.accept()
                if foreign:
                    peer = replace(peer, uid=None, uid_unreadable=True)
                host._start_ipc_client(stream, peer)
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=accept)
    thread.start()
    try:
        yield
    finally:
        thread.join(4)
        listener.close()
        host._close_ipc_clients()
        assert not thread.is_alive() and not errors
        assert not host._ipc_clients and not host._ipc_client_threads


@pytest.fixture
def ipc_root():
    from tests.support.runtime._tmp import mobe_test_tmp_root

    with TemporaryDirectory(prefix="tty-", dir=mobe_test_tmp_root()) as root:
        yield Path(root)


@pytest.fixture
def pty():
    if not hasattr(os, "openpty"):
        pytest.skip("requires a POSIX pseudo-terminal")
    master, slave = os.openpty()
    try:
        yield master, slave
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize("state", ["attach", "pending", "ended", "denied"])
def test_operator_handoff_on_admitted_connection(ipc_root, state, pty):
    endpoint = ipc_root / "sock"
    master, slave = pty
    host = Host(state)
    params = {"name": "worker"}
    with serving(endpoint, host):
        if state == "denied":
            with pytest.raises(RequestPortError, match="not an operator"):
                daemon_request(
                    "agent.tui.attach",
                    params,
                    socket_path=endpoint,
                    tty_fd=slave,
                    timeout=2,
                )
        else:
            result = daemon_request(
                "agent.tui.attach",
                params,
                socket_path=endpoint,
                tty_fd=slave,
                timeout=2,
            )
            assert result["state"] == state
    assert not host.errors
    if state == "attach":
        assert len(host.launches) == 1 and host.launches[0][:2] == (
            params,
            "member-ref",
        )
        os.set_blocking(master, False)
        assert b"attached" in os.read(master, 512)
    else:
        assert not host.launches


def test_previous_terminal_finishes_without_a_second_viewer(ipc_root, pty):
    endpoint = ipc_root / "sock"
    host = Host("attach")
    with serving(endpoint, host):
        result = daemon_request(
            "agent.tui.attach",
            {"name": "worker", "previousTerminal": "member-ref"},
            socket_path=endpoint,
            tty_fd=pty[1],
            timeout=2,
        )
    assert result == {"state": "attach", "terminal": "member-ref"}
    assert not host.launches


def test_cli_pty_handoff_waits_for_viewer_and_restores_terminal(ipc_root, pty):
    import termios

    endpoint = ipc_root / "daemon.sock"
    host = Host("attach")
    host.program = "import time, tty; tty.setraw(0); print('viewer ready', flush=True); time.sleep(.4); raise SystemExit(7)"
    master, slave = pty
    initial = termios.tcgetattr(slave)
    env = {
        "HOME": str(ipc_root),
        "MOBE_HOME": str(ipc_root),
        "HARNESS_STATE_DIR": str(ipc_root),
        "MOBE_IPC_ROUNDTRIP_SECONDS": "0.2",
        "MOBE_DAEMON_AUTOSTART": "0",
        "PATH": os.defpath,
    }
    with serving(endpoint, host, count=2):
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "mobe.cli",
                "agent",
                "tui",
                "attach",
                "worker",
            ],
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            timeout=8,
        )
    os.set_blocking(master, False)
    output = os.read(master, 4096)
    assert proc.returncode == 0, output
    assert b"viewer ready" in output and len(host.launches) == 1
    assert termios.tcgetattr(slave) == initial


def test_capacity_still_serves_queries_while_waiting_for_tty(
    ipc_root, pty, monkeypatch
):
    monkeypatch.setattr(server, "_IPC_MAX_TTY_VIEWERS", 1)
    endpoint = ipc_root / "s"
    host = Host("attach")
    params = {"name": "worker"}
    req = {
        "version": 1,
        "id": "first",
        "method": "agent.tui.attach",
        "params": params,
        "ttyHandoff": True,
    }
    with serving(endpoint, host, count=3), connect_local_ipc(endpoint, 2) as first:
        first.sendall(json.dumps(req).encode() + b"\n")
        assert read_frame(first)["ttyHandoff"] == "ready"
        with pytest.raises(server.ipc_errors.DaemonUnavailableError) as caught:
            daemon_request(
                "agent.tui.attach", params, tty_fd=pty[1], socket_path=endpoint
            )
        assert caught.value.code == "DAEMON_UNAVAILABLE"
        assert (
            daemon_request("agent.tui.attach", params, socket_path=endpoint)["state"]
            == "attach"
        )
    assert not host.launches


def test_tty_cannot_be_requested_for_another_method():
    with pytest.raises(ValueError, match="agent.tui.attach"):
        daemon_request("ping", socket_path=Path("unused"), tty_fd=0)


def test_unidentified_peer_cannot_handoff(ipc_root, pty):
    endpoint = ipc_root / "sock"
    host = Host("attach")
    with (
        serving(endpoint, host, foreign=True),
        pytest.raises(RequestPortError) as caught,
    ):
        daemon_request(
            "agent.tui.attach", {"name": "worker"}, socket_path=endpoint, tty_fd=pty[1]
        )
    assert caught.value.code == "CALLER_NOT_AUTHORIZED" and not host.launches


def test_callback_refusal_closes_received_fd_without_retry(ipc_root, pty, monkeypatch):
    endpoint = ipc_root / "s"
    host = Host("attach")
    received = []

    def revalidate(params, terminal, fd, pid):
        received.append(fd)
        raise RequestPortError("TERMINAL_HOST_UNAVAILABLE", "stale member generation")

    monkeypatch.setattr(host, "_start_operator_tty_attach", revalidate)
    with serving(endpoint, host), pytest.raises(RequestPortError) as caught:
        daemon_request(
            "agent.tui.attach", {"name": "worker"}, socket_path=endpoint, tty_fd=pty[1]
        )
    assert caught.value.code == "TERMINAL_HOST_UNAVAILABLE" and not host.launches
    assert len(received) == 1
    with pytest.raises(OSError):
        os.fstat(received[0])
    assert os.isatty(pty[1])


def test_unsupported_transport_cannot_handoff(ipc_root, pty, monkeypatch):
    monkeypatch.setattr(LocalIpcStream, "supports_tty_handoff", lambda self: False)
    endpoint = ipc_root / "sock"
    host = Host("attach")
    with serving(endpoint, host), pytest.raises(RequestPortError) as caught:
        daemon_request(
            "agent.tui.attach", {"name": "worker"}, socket_path=endpoint, tty_fd=pty[1]
        )
    assert caught.value.code == "INVALID_ARGUMENT" and not host.launches


@pytest.mark.parametrize("source", ["master", "file", "two", "missing"])
def test_reject_invalid_descriptors(ipc_root, pty, source):
    with (ipc_root / "file").open("w+b") as file:
        fds = {
            "master": [pty[0]],
            "file": [file.fileno()],
            "two": [pty[1]] * 2,
            "missing": [],
        }[source]
        sender, receiver = socket.socketpair()
        with sender, LocalIpcStream(receiver) as stream:
            ancillary = (
                [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", fds))] if fds else []
            )
            sender.sendmsg([b"T"], ancillary)
            with pytest.raises(ValueError), stream.receive_tty():
                pytest.fail("invalid descriptor accepted")


def read_frame(stream):
    line = bytearray()
    while not line.endswith(b"\n"):
        chunk = stream.recv(1)
        assert chunk
        line.extend(chunk)
    return json.loads(line)


@pytest.mark.parametrize("handoff", [False, True])
def test_disconnect_releases_viewer_or_unfinished_handoff(ipc_root, pty, handoff):
    endpoint = ipc_root / "sock"
    host = Host("attach")
    host.program = "import time; time.sleep(30)"
    request = {
        "version": 1,
        "id": "test",
        "method": "agent.tui.attach",
        "params": {"name": "worker"},
        "ttyHandoff": True,
    }
    with serving(endpoint, host), connect_local_ipc(endpoint, 2) as client:
        client.sendall(json.dumps(request).encode() + b"\n")
        assert read_frame(client) == {"version": 1, "id": "test", "ttyHandoff": "ready"}
        if handoff:
            with client.send_tty(pty[1]):
                assert read_frame(client) == {
                    "version": 1,
                    "id": "test",
                    "ttyHandoff": "started",
                }
    if handoff:
        assert host.viewer.returncode is not None
    else:
        assert not host.launches
