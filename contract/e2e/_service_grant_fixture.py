"""Isolated socket, OrgFS, roster, and secret-safe helpers for E2E-033."""

from __future__ import annotations

import hashlib
import json
import re
import socket
import socketserver
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any

from mobe.identity import SecretResolutionError, read_user_provider_value
from mobe.kernel import write_private_file_atomic

_SIBLINGS = str(Path(__file__).resolve().parent)
if _SIBLINGS not in sys.path:
    sys.path.insert(0, _SIBLINGS)

from _service_grant_runtime import ScenarioFailure  # noqa: E402


def require_provider_entry_id(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"grant\.[a-z2-7]{52}", value) is None:
        raise ScenarioFailure("invalid grant provider entry id")
    return value


def provider_matches(home: Path, entry_id: str, expected: str) -> bool:
    """Compare through the product reader without returning the private value."""

    try:
        return read_user_provider_value(home, entry_id, "KEY") == expected
    except (SecretResolutionError, OSError, ValueError):
        return False


def provider_inventory(home: Path, entry_id: str) -> dict[str, Any]:
    """Return metadata only for grant-derived provider entries."""

    directory = home / "secrets" / "providers"
    rows = []
    for path in sorted(directory.glob("grant.*.json")):
        candidate = require_provider_entry_id(path.stem)
        data = path.read_bytes()
        rows.append(
            {
                "entryId": candidate,
                "selected": candidate == entry_id,
                "bytes": len(data),
                "digest": hashlib.sha256(data).hexdigest(),
                "mtimeNs": path.stat().st_mtime_ns,
            }
        )
    return {"entries": rows, "selectedCount": sum(row["selected"] for row in rows)}


def daemon_events(
    daemon: Any, event: str, grant_id: str | None = None, *, org: str | None = None,
    grantor: str | None = None,
) -> list[int]:
    """Return positions of matching events without retaining log content."""

    path = daemon.root / "state" / "logs" / "daemon.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    selected = []
    for index, line in enumerate(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or row.get("event") != event:
            continue
        if grant_id is not None and row.get("grantId") != grant_id:
            continue
        if org is not None and row.get("org") != org:
            continue
        if grantor is not None and row.get("grantor") != grantor:
            continue
        selected.append(index)
    return selected


def directory_rows(daemon: Any, org: str) -> list[dict[str, Any]]:
    """Read full rows for fixture setup; callers must not serialize private addresses."""

    result = daemon.command("org", "network", org, "--json", timeout=20)
    directory = result.get("directory")
    rows = directory.get(org) if isinstance(directory, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise AssertionError("org network returned no device rows")
    return rows


def catalog_document(remote_port: int, device_id: str) -> str:
    """A manual catalog entry used by both pre-grant denial probes and Carol."""

    return (
        "---\n"
        "name: manual-echo\n"
        f"deviceId: {device_id}\n"
        f"remotePort: {remote_port}\n"
        "protocol: tcp\n"
        "localPort: null\n"
        "usage: echo\n"
        "env: {}\n"
        'auth: "not used by the echo fixture"\n'
        "---\n"
        "Manual negative-control and members-grant echo service.\n"
    )


def write_manual_access(
    daemon: Any, space_id: str, catalog_owner: str, alice_row: dict[str, Any], address: str, port: int
) -> None:
    """Install the real protected record without exposing its address in evidence."""

    path = daemon.root / "home" / "state" / "tailcat" / "service-access.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    payload = {
        "schemaVersion": 1,
        "catalogTrust": {"spaceId": space_id, "owner": catalog_owner},
        "devices": [
            {
                "deviceId": alice_row["deviceId"],
                "serverPublic": alice_row["serverPublic"],
                "address": address,
                "generation": alice_row["keyGeneration"],
                "ports": [port],
                "enabled": True,
            }
        ],
    }
    write_private_file_atomic(path, (json.dumps(payload, sort_keys=True) + "\n").encode())


def remove_manual_access(daemon: Any) -> None:
    """Remove only this disposable daemon's hand-written access record."""

    (daemon.root / "home" / "state" / "tailcat" / "service-access.json").unlink(missing_ok=True)


def roster_key_matches(
    daemon: Any, space_id: str, device: Any, server_public: str, observed: str
) -> dict[str, Any]:
    """Compare a PROXY observation with Bob's own persisted sidecar roster."""

    store = daemon.root / "home" / "tailnet" / "membership.json"
    try:
        value = json.loads(store.read_text(encoding="utf-8"))
        tailnet = value["tailnets"][space_id]
        members = tailnet["members"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"matched": False, "storeReadable": False, "memberFound": False}
    candidates = members.values() if isinstance(members, dict) else members
    for member in candidates:
        if not isinstance(member, dict):
            continue
        if member.get("owner") != device.owner or member.get("deviceId") != device.device_id:
            continue
        expected = member.get("clientPublicByServer", {}).get(server_public)
        return {
            "matched": expected == observed,
            "storeReadable": True,
            "memberFound": True,
            "expectedDigest": _public_digest(expected),
            "observedDigest": _public_digest(observed),
        }
    return {"matched": False, "storeReadable": True, "memberFound": False}


def _public_digest(value: Any) -> str | None:
    return hashlib.sha256(value.encode()).hexdigest() if isinstance(value, str) else None


def echo_outcome(client: socket.socket, marker: bytes) -> str:
    """Distinguish a peer closure from transient timeout and wrong data."""

    try:
        client.settimeout(3.0)
        client.sendall(marker)
        received = bytearray()
        while len(received) < len(marker):
            chunk = client.recv(len(marker) - len(received))
            if not chunk:
                return "closed"
            received.extend(chunk)
        return "echo" if bytes(received) == marker else "wrong-echo"
    except (BrokenPipeError, ConnectionResetError):
        return "closed"
    except TimeoutError:
        return "echo-timeout"
    except OSError:
        return "echo-error"


def echo_on_socket(client: socket.socket, marker: bytes) -> bool:
    return echo_outcome(client, marker) == "echo"


def probe_echo(port: int, marker: bytes) -> str:
    """Distinguish remote admission closure from a not-yet-listening local mapping."""

    try:
        client = socket.create_connection(("127.0.0.1", port), timeout=3.0)
    except ConnectionRefusedError:
        return "connect-refused"
    except TimeoutError:
        return "connect-timeout"
    except OSError:
        return "connect-error"
    with client:
        return echo_outcome(client, marker)


def open_echo(port: int, marker: bytes) -> socket.socket | None:
    """Return a held mapping connection only after a successful echo."""

    try:
        client = socket.create_connection(("127.0.0.1", port), timeout=3.0)
    except OSError:
        return None
    if echo_on_socket(client, marker):
        return client
    client.close()
    return None


class _TCPEcho(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _TCPHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.server.echo_count += 1
        try:
            while data := self.request.recv(65536):
                self.request.sendall(data)
        except OSError:
            return


def supports_unix_bridge() -> bool:
    return hasattr(socketserver, "ThreadingUnixStreamServer")


class EchoBackend:
    """A real TCP echo service behind a private Unix PROXY-v2 observation bridge."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.echo_count = 0
        self.accepted_count = 0
        self.observed_keys: list[str] = []
        self._active: set[socket.socket] = set()
        self._lock = threading.Lock()
        self.tcp = _TCPEcho(("127.0.0.1", 0), _TCPHandler)
        self.tcp.echo_count = 0
        socket_path = root / "echo-bridge.sock"
        backend = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                backend._handle_bridge(self.request)

        class UnixBridge(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

        self.unix = UnixBridge(str(socket_path), Handler)
        self.target = f"unix:{socket_path}"
        self._threads = [
            threading.Thread(target=self.tcp.serve_forever, daemon=True),
            threading.Thread(target=self.unix.serve_forever, daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    @property
    def tcp_echo_count(self) -> int:
        return self.tcp.echo_count

    def _handle_bridge(self, client: socket.socket) -> None:
        peer = self._read_proxy_key(client)
        if peer is None:
            client.close()
            return
        with self._lock:
            self.accepted_count += 1
            self.observed_keys.append(peer)
            self._active.add(client)
        try:
            upstream = socket.create_connection(self.tcp.server_address, timeout=3.0)
        except OSError:
            self._discard(client)
            client.close()
            return
        with upstream:
            sender = threading.Thread(target=self._pump, args=(client, upstream), daemon=True)
            sender.start()
            self._pump(upstream, client)
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sender.join(timeout=3.0)
        self._discard(client)
        client.close()

    def _read_proxy_key(self, client: socket.socket) -> str | None:
        try:
            client.settimeout(5.0)
            header = self._recv_exact(client, 16)
            if header is None or header[:12] != b"\r\n\r\n\x00\r\nQUIT\n":
                return None
            length = struct.unpack("!H", header[14:16])[0]
            if length > 4096:
                return None
            body = self._recv_exact(client, length)
            if body is None:
                return None
            address_length = {0x11: 12, 0x21: 36}.get(header[13], 0)
            cursor = address_length
            while cursor + 3 <= len(body):
                kind = body[cursor]
                size = struct.unpack("!H", body[cursor + 1 : cursor + 3])[0]
                cursor += 3
                value = body[cursor : cursor + size]
                if len(value) != size:
                    return None
                if kind == 0xE0:
                    return value.decode("ascii")
                cursor += size
        except (OSError, UnicodeError, struct.error):
            return None
        return None

    @staticmethod
    def _recv_exact(client: socket.socket, size: int) -> bytes | None:
        data = bytearray()
        while len(data) < size:
            chunk = client.recv(size - len(data))
            if not chunk:
                return None
            data.extend(chunk)
        return bytes(data)

    @staticmethod
    def _pump(source: socket.socket, destination: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                destination.sendall(data)
        except OSError:
            return
        finally:
            try:
                destination.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _discard(self, client: socket.socket) -> None:
        with self._lock:
            self._active.discard(client)

    def close(self) -> None:
        """Stop only the two fixture servers and their accepted connections."""

        self.unix.shutdown()
        self.tcp.shutdown()
        self.unix.server_close()
        self.tcp.server_close()
        with self._lock:
            active = list(self._active)
            self._active.clear()
        for client in active:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            client.close()
        for thread in self._threads:
            thread.join(timeout=3.0)
        try:
            Path(self.target.removeprefix("unix:")).unlink(missing_ok=True)
        except OSError:
            pass


def elapsed_since(started: float) -> float:
    """Stable millisecond-scale duration evidence."""

    return round(time.monotonic() - started, 3)


def free_port_from_endpoint(endpoint: str) -> int:
    """Extract a numeric port from the runner's loopback endpoint formatter."""

    return int(endpoint.rsplit(":", 1)[1])
