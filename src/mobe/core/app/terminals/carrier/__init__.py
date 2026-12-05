"""A private local IPC listener for reports from one live member's MCP child."""

import hashlib
import hmac
import json
import stat
import threading
import time
from pathlib import Path

from mobe.core.domain.cells import new_run_ledger
from mobe.core.edge.api import invoke_member_report
from mobe.core.runtime.harness import MemberCarrierBinding, MemberCarrierReports
from mobe.kernel import (
    MAX_FRAME_BYTES,
    DaemonRequestError,
    ProcessFileLock,
    ipc_errors,
    listen_local_ipc,
    probe_process,
    process_birth_identity,
    process_parent_pid,
    secure_private_directory,
)


def _read_report(client):
    data = bytearray()
    deadline = time.monotonic() + 1
    while len(data) <= MAX_FRAME_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Incomplete report")
        client.settimeout(remaining)
        chunk = client.recv(min(65536, MAX_FRAME_BYTES + 1 - len(data)))
        if not chunk:
            raise ValueError("Incomplete report")
        data.extend(chunk)
        if b"\n" in chunk and len(data) <= MAX_FRAME_BYTES:
            return json.loads(data.partition(b"\n")[0])
    raise DaemonRequestError(
        ipc_errors.PAYLOAD_TOO_LARGE, "Member report exceeds frame limit"
    )


def _peer_has_exited(pid, identity):
    observed = process_birth_identity(pid)
    if observed is not None:
        return observed != identity
    try:
        probe_process(pid)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


class MemberCarrierRelay:
    def __init__(
        self,
        path,
        binding: MemberCarrierBinding,
        *,
        current,
        token_digest: bytes,
        daemon_epoch,
        inbox,
        drain_member_turns,
        observe=None,
    ):
        self.path = Path(path)
        self.binding = binding
        self.current = current
        if len(token_digest) != 32:
            raise ValueError("Invalid member report verifier")
        self._token_digest = token_digest
        self._report_peer = None
        self.reports = MemberCarrierReports(
            binding, daemon_epoch, new_run_ledger(), inbox=inbox,
            drain_member_turns=drain_member_turns, observe=observe,
        )
        self._lock = ProcessFileLock(self.path.with_suffix(".lock"))
        self._server = None
        self._thread = None
        self._closed = threading.Event()

    def _check_current(self):
        current = self.current()
        if current is None:
            raise ipc_errors.DaemonUnavailableError("Cannot verify member launch")
        if current != self.binding:
            raise DaemonRequestError(
                ipc_errors.SESSION_SUPERSEDED, "Member launch changed"
            )

    def start(self):
        if self._closed.is_set() or self._server is not None:
            raise RuntimeError("Member relay cannot be restarted")
        self._check_current()
        secure_private_directory(self.path.parent, create=not self.path.parent.exists())
        self._lock.acquire(0)
        try:
            if self.path.is_symlink() or (
                self.path.exists() and not stat.S_ISSOCK(self.path.lstat().st_mode)
            ):
                raise ValueError("Invalid member relay endpoint")
            self._server = listen_local_ipc(self.path, backlog=8)
            self._server.settimeout(0.1)
            self._thread = threading.Thread(
                target=self._serve, name="member-carrier", daemon=True
            )
            self._thread.start()
        except BaseException:
            self.close()
            raise

    def _serve(self):
        while not self._closed.is_set():
            try:
                client, peer = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with client:
                try:
                    response = self._response(client, peer.pid)
                    client.settimeout(1.0)
                    client.sendall(json.dumps(response).encode() + b"\n")
                except OSError:
                    continue

    def _response(self, client, peer_pid):
        request_id = None
        try:
            peer_identity = process_birth_identity(peer_pid) if peer_pid else None
            frame = _read_report(client)
            if (
                not isinstance(frame, dict)
                or set(frame) != {"version", "id", "method", "params"}
                or frame["version"] != 1
            ):
                raise ValueError("Invalid member frame")
            request_id = frame["id"]
            if request_id is not None and (
                not isinstance(request_id, str) or len(request_id) > 256
            ):
                request_id = None
                raise ValueError("Invalid request ID")
            method = frame["method"]
            params = frame["params"]
            if not isinstance(params, dict):
                raise ValueError("Invalid member report parameters")
            token = params.pop("reportToken", None)
            if (
                not isinstance(token, str) or len(token) != 64 or not token.isascii()
                or not hmac.compare_digest(hashlib.sha256(token.encode("ascii")).digest(), self._token_digest)
            ):
                raise DaemonRequestError(ipc_errors.CALLER_NOT_AUTHORIZED, "Invalid member credential")
            self._check_current()
            if (
                not peer_identity or process_birth_identity(peer_pid) != peer_identity
                or process_parent_pid(peer_pid) != self.binding.process_pid
                or process_birth_identity(self.binding.process_pid)
                != self.binding.process_identity
            ):
                raise DaemonRequestError(
                    ipc_errors.CALLER_NOT_AUTHORIZED, "Invalid member peer"
                )
            if self._closed.is_set():
                raise ipc_errors.DaemonUnavailableError("Member relay closed")
            peer = (peer_pid, peer_identity)
            replacing_peer = self._report_peer is not None and self._report_peer != peer
            if replacing_peer and not _peer_has_exited(*self._report_peer):
                raise DaemonRequestError(ipc_errors.CALLER_NOT_AUTHORIZED, "Member peer already bound")
            result = invoke_member_report(self.reports, method, params, require_handshake=replacing_peer)
            self._report_peer = peer
            return {"version": 1, "id": request_id, "result": result}
        except DaemonRequestError as error:
            code = error.code
        except (ValueError, RecursionError):
            code = ipc_errors.INVALID_REQUEST
        except Exception:
            code = ipc_errors.DAEMON_UNAVAILABLE
        return {
            "version": 1,
            "id": request_id,
            "error": {"code": code, "message": "Member report refused"},
        }

    def close(self):
        self._closed.set()
        if self._server is not None:
            self._server.close()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)
        if self._lock.held:
            if self._server is not None:
                self.path.unlink(missing_ok=True)
            self._lock.release()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.close()


__all__ = ["MemberCarrierBinding", "MemberCarrierRelay"]
