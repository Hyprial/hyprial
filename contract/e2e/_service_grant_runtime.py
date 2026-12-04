"""Isolated profile, login, CLI, and daemon lifecycle for E2E-033."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from functools import cache
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryFile
from threading import Thread
from typing import Any, TextIO
from urllib.parse import urlsplit

from mobe.daemon import NetworkProfile, daemon_catalog, resolve_profile, write_profile
from mobe.identity import DeviceRecord, read_onboarding_identity
from mobe.kernel import ProcessFileLock, RequestPortError, daemon_request_once, ipc_errors, probe_process

_SIBLINGS = str(Path(__file__).resolve().parent)
if _SIBLINGS not in sys.path:
    sys.path.insert(0, _SIBLINGS)

from _daemon_runner import IsolatedDaemon, init_harness_timeout  # noqa: E402


class ScenarioFailure(AssertionError):
    """An authored failure whose message may appear in redacted evidence."""


@cache
def _declared_error_codes() -> dict[str, frozenset[str]]:
    return {
        entry["name"]: frozenset(error["code"] for error in entry["errors"])
        for entry in daemon_catalog()["methods"]
    }


def _failure_label(method: str, code: object) -> str:
    if not isinstance(code, str):
        return "unclassified failure"
    if code in ipc_errors.TRANSIENT_CODE_CLASSES or code in _declared_error_codes().get(method, ()):
        return code
    if method == "auth.login.begin" and code in {
        "ACCESS_DENIED", "CANCELLED", "DEVICE_CODE_EXPIRED", "DISCOVERY_INVALID",
        "DISCOVERY_UNAVAILABLE", "ISSUER_MISMATCH", "ISSUER_UNREACHABLE", "NODE_ID_NOT_CONFIGURED",
    }:
        return code
    return "unclassified failure"


def checked_result(completed: subprocess.CompletedProcess[str], method: str) -> dict[str, Any]:
    try:
        result = json.loads(completed.stdout)
    except (ValueError, RecursionError):
        raise ScenarioFailure(f"{method}: no structured result") from None
    if not isinstance(result, dict):
        raise ScenarioFailure(f"{method}: no structured result")
    if result.get("ok") is not True:
        raise ScenarioFailure(f"{method}: {_failure_label(method, result.get('code'))}")
    if completed.returncode != 0:
        raise ScenarioFailure(f"{method}: command exited with status {completed.returncode}")
    return result


def _command_method(args: tuple[str, ...]) -> str:
    if args[0] == "init":
        return "init"
    if args[0] == "org" and args[1] == "service":
        action = args[2]
        domain = "network" if action in {"expose", "unexpose", "exposures"} else "service"
        return f"{domain}.{action}"
    return ".".join(args[:2]).removesuffix(".--json")


class ServiceGrantDaemon(IsolatedDaemon):
    """Use the shared isolation guard with a result boundary that drops raw errors."""

    launch_unconfirmed = False
    daemon_pid: int | None = None

    def command(
        self, *args: str, exits: tuple[int, ...] = (0,), timeout: float = 30,
        transient_timeout: float = 0, stdin: str | None = None,
    ) -> dict[str, Any]:
        if exits != (0,) or transient_timeout:
            raise ScenarioFailure("E2E-033 commands require strict success and explicit retries")
        method = _command_method(args)
        if args[0] == "init":
            timeout = max(timeout, init_harness_timeout(self.env))
        try:
            completed = subprocess.run(
                [str(self.executable), *args], env=self.env,
                input=stdin, stdin=subprocess.DEVNULL if stdin is None else None,
                text=True, capture_output=True, timeout=timeout, check=False,
            )
        except ipc_errors.TransientDaemonError as error:
            raise ScenarioFailure(f"{method}: {_failure_label(method, error.code)}") from None
        except (OSError, ValueError, subprocess.SubprocessError):
            raise ScenarioFailure(f"{method}: command could not complete") from None
        return checked_result(completed, method)

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            result = daemon_request_once(
                method, params, socket_path=self.root / "state" / "daemon.sock", timeout=20,
            )
        except (RequestPortError, ipc_errors.TransientDaemonError) as error:
            raise ScenarioFailure(f"{method}: {_failure_label(method, error.code)}") from None
        except (OSError, ValueError):
            raise ScenarioFailure(f"{method}: could not complete the daemon request") from None
        if not isinstance(result, dict):
            raise ScenarioFailure(f"{method}: invalid daemon result")
        return result

    def start(self, init_args: tuple[str, ...] = ()) -> dict[str, Any]:
        if self.launch_unconfirmed or self.daemon_pid is not None:
            raise ScenarioFailure("previous daemon exit unconfirmed")
        self.launch_unconfirmed = True
        try:
            result = super().start(init_args)
        except ScenarioFailure:
            raise
        except AssertionError:
            raise ScenarioFailure("daemon startup checks failed") from None
        pid = result.get("pid")
        if type(pid) is not int or pid <= 0:
            raise ScenarioFailure("daemon startup did not identify the running process")
        self.daemon_pid = pid
        self.launch_unconfirmed = False
        return result

    def stop(self) -> None:
        if (self.root / "state" / "daemon.sock").exists():
            result = self.request("shutdown", {})
            pid = result.get("pid")
            if result.get("ok") is not True or type(pid) is not int or pid <= 0:
                raise ScenarioFailure("daemon shutdown did not identify the stopped process")
            if self.daemon_pid is not None and pid != self.daemon_pid:
                raise ScenarioFailure("daemon shutdown did not match the startup process")
            self.daemon_pid = pid
        elif self.launch_unconfirmed and self.daemon_pid is None:
            raise ScenarioFailure("daemon startup and shutdown could not be confirmed")
        self.launch_unconfirmed = False

    def wait_stopped(self, timeout: float = 30) -> None:
        pid = self.daemon_pid
        if pid is None:
            return
        deadline = time.monotonic() + timeout
        lock_path = self.root / "state" / "daemon.lock"
        if not lock_path.is_file():
            raise ScenarioFailure("daemon lock unavailable for teardown confirmation")
        with ProcessFileLock(lock_path) as lock:
            lock.acquire(timeout)
        while True:
            try:
                probe_process(pid)
            except ProcessLookupError:
                self.daemon_pid = None
                return
            if time.monotonic() >= deadline:
                raise ScenarioFailure("daemon process exit unconfirmed")
            time.sleep(0.05)


def prepare_login(daemon: ServiceGrantDaemon, profile: NetworkProfile, binary: str) -> None:
    home = daemon.root / "home"
    home.mkdir(mode=0o700, parents=True, exist_ok=False)
    daemon.env = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "SYSTEMROOT")
        if key in os.environ
    }
    daemon.node_id = f"e2e-033-{daemon.node_id}-{token_hex(8)}"
    daemon.env.update(
        HOME=str(daemon.root),
        XDG_CONFIG_HOME=str(daemon.root / "config"),
        XDG_CACHE_HOME=str(daemon.root / "cache"),
        XDG_STATE_HOME=str(daemon.root / "local-state"),
        MOBE_HOME=str(home),
        MOBE_NODE_ID=daemon.node_id,
        HARNESS_STATE_DIR=str(daemon.root / "state"),
        MOBE_ZENOH_LISTEN="tcp/127.0.0.1:0",
        MOBE_ZENOH_GOSSIP="0",
        MOBE_NETWORK_ISOLATED="1",
        MOBE_PEER_DISCOVERY="0",
        MOBE_USAGE_DISABLE="1",
        MOBE_TAILCAT_BINARY=binary,
        MOBE_INIT_READY_TIMEOUT="90",
    )
    write_profile(profile, mobe_home=home)


def show_device_challenge(
    source: TextIO, terminal: TextIO, protected: set[str] | None = None,
) -> None:
    for line in source:
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("event") != "device":
                continue
            uri, code = event.get("verificationUri"), event.get("userCode")
            if not isinstance(uri, str) or not uri.isprintable():
                continue
            if not isinstance(code, str) or not code.isprintable():
                continue
            parsed = urlsplit(uri)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
                continue
        except (ValueError, RecursionError):
            continue
        if protected is not None:
            protected.update((uri, code))
        try:
            terminal.write(f"Open {uri}\nEnter code {code}\n")
            terminal.flush()
        except OSError:
            return


def _login_command(
    daemon: ServiceGrantDaemon, terminal: TextIO, protected: set[str],
) -> dict[str, Any]:
    argv = [str(daemon.executable), "login", "--no-open", "--json"]
    try:
        with TemporaryFile(mode="w+t", encoding="utf-8", dir=daemon.root) as stdout:
            with subprocess.Popen(
                argv, env=daemon.env, stdin=subprocess.DEVNULL, stdout=stdout,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            ) as process:
                assert process.stderr is not None
                reader = Thread(target=show_device_challenge, args=(process.stderr, terminal, protected))
                reader.start()
                try:
                    status = process.wait(timeout=720)
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
                    reader.join()
            stdout.seek(0)
            completed = subprocess.CompletedProcess(argv, status, stdout.read())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ScenarioFailure("login: command could not complete") from None
    return checked_result(completed, "auth.login.begin")


def login_role(
    daemon: ServiceGrantDaemon, role: str, profile: NetworkProfile,
    terminal: TextIO, protected: set[str],
) -> tuple[DeviceRecord, Any]:
    """Require the CLI receipt and the persisted account and device to agree."""

    terminal.write(f"Role {role}: authorize the dedicated staging account in a separate browser session.\n")
    terminal.flush()
    daemon.launch_unconfirmed = True
    result = _login_command(daemon, terminal, protected)
    identity, reported_device = result.get("identity"), result.get("device")
    snapshot, device, subject = read_onboarding_identity(daemon.root / "home")
    if (
        not isinstance(identity, dict) or identity.get("status") != "authenticated"
        or identity.get("committed") is not True or identity.get("issuer") != profile.issuer
        or not isinstance(reported_device, dict) or reported_device.get("ready") is not True
        or device is None or subject is None or reported_device.get("deviceId") != device.device_id
        or snapshot.issuer != profile.issuer or subject.issuer != profile.issuer
        or identity.get("owner") != snapshot.owner or snapshot.owner != device.owner
        or subject.user_id != snapshot.user_id or subject.device_uid != device.device_uid
    ):
        raise ScenarioFailure("login receipt and committed identity disagree")
    daemon.node_id = device.device_id
    daemon.env["MOBE_NODE_ID"] = device.device_id
    daemon.stop()
    daemon.wait_stopped()
    return device, subject


def require_distinct_roles(devices: Any, subjects: Any) -> None:
    if any(len(set(values)) != 3 for values in (
        [device.owner for device in devices], [device.device_id for device in devices],
        [subject.user_id for subject in subjects], [subject.device_uid for subject in subjects],
    )):
        raise ScenarioFailure("roles require three distinct committed users and devices")


def require_role_profile(daemon: ServiceGrantDaemon, profile: NetworkProfile) -> None:
    active, _ = resolve_profile(daemon.env)
    if active != profile:
        raise ScenarioFailure("daemon profile differs from the staging login profile")
