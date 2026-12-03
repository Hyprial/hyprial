#!/usr/bin/env python3
"""E2E-025: org invite → join → orgfs traffic over real Tailcat sidecars.

Two disposable daemons, each with its own device key and real
``hyprial-tailcat`` sidecar, meet through a local labrelay DERP (every leg
loopback).  Alice creates org ``demo``, invites bob; bob joins through the
https invite link read from stdin; both then see two directory devices and
exchange orgfs documents in both directions.  The path proof is read off
bob's own ``ps``: the forwarding endpoints are sidecar-mapped loopback
ports and alice's real Zenoh listener never appears in bob's connect set.

Prerequisites (RESULT BLOCKED when missing, never a silent skip):

* ``HYPRIAL_TAILCAT_BINARY``   -- the pinned protocol-v7 sidecar build
* ``HYPRIAL_TAILCAT_LABRELAY`` -- the local DERP relay fixture
"""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _daemon_runner import (  # noqa: E402
    IsolatedDaemon,
    artifacts_root,
    free_tcp_endpoint,
    hyprial_executable,
    scenario_tempdir,
    short_temp_root,
    with_paired_user_id,
)
from hyprial.daemon import daemon_catalog  # noqa: E402
from hyprial.kernel import RequestPortError, daemon_request_once, ipc_errors  # noqa: E402

SCENARIO = "E2E-025"
OVERALL_TIMEOUT_SECONDS = 300
ORG = "group-demo"
ADDRESS_WAIT_SECONDS = 45
DIRECTORY_WAIT_SECONDS = 60
REPLICATE_WAIT_SECONDS = 60

TAILCAT_BINARY_ENV = "HYPRIAL_TAILCAT_BINARY"
LABRELAY_ENV = "HYPRIAL_TAILCAT_LABRELAY"
TAILCAT_DERP_ENV = "HYPRIAL_TAILCAT_DERP"

# A minimal accepted org-context for alice.  Its only job is to give the
# mesh a real answer: bob has not adopted anything yet, so his org.fetch
# must stage this document as a candidate rather than report a local success.
ORG_CONTEXT_SEED = """# Org context

E2E-025 seed.

```yaml
meta:
  version: 2
  issued_at: 2026-11-02
  publisher: alice
lines:
  - {line: alpha, owner: bob}
members: []
routing: []
norms:
  autonomy: [x]
  escalation: y
  etiquette: z
residents: []
```
"""


class ScenarioFailure(AssertionError):
    """A scenario failure whose message is safe to print."""


class ScenarioTimeout(ScenarioFailure):
    """The runner's outer deadline fired."""


def _wait(
    description: str,
    probe: Callable[[], Any],
    accept: Callable[[Any], bool],
    *,
    timeout: float,
) -> Any:
    deadline = time.monotonic() + timeout
    detail = "condition was not met"
    while time.monotonic() < deadline:
        try:
            result = probe()
        except ScenarioTimeout:
            raise
        except ScenarioFailure as error:
            detail = str(error)
        except ipc_errors.TransientDaemonError as error:
            detail = _failure_label(None, error.code)
        except (AssertionError, OSError, subprocess.SubprocessError):
            detail = "probe failed"
        else:
            if accept(result):
                return result
            detail = "condition was not met"
        time.sleep(0.25)
    raise ScenarioFailure(f"{description} timed out: {detail}")


def _start_labrelay(path: str) -> tuple[subprocess.Popen[str], dict[str, Any]]:
    """Launch the local DERP relay and read its one-line config from stdout."""

    proc = subprocess.Popen(
        [path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready, _, _ = select.select([proc.stdout], [], [], 15.0)
        if not ready:
            raise ScenarioFailure("labrelay printed no derp config within 15s")
        line = proc.stdout.readline()
        payload = json.loads(line)
        derp = payload.get("derp") if isinstance(payload, dict) else None
        if (
            not isinstance(derp, dict)
            or not isinstance(derp.get("host"), str)
            or not isinstance(derp.get("derpPort"), int)
            or not isinstance(derp.get("stunPort"), int)
        ):
            raise ScenarioFailure("labrelay printed an invalid relay configuration")
        return proc, derp
    except BaseException:
        proc.kill()
        proc.wait()
        raise


def _stop_labrelay(proc: subprocess.Popen[str]) -> None:
    """stdin EOF is the relay's shutdown signal; SIGTERM/SIGKILL are the backstop."""

    if proc.poll() is not None:
        return
    try:
        assert proc.stdin is not None
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    proc.terminate()
    try:
        proc.wait(timeout=3)
        return
    except subprocess.TimeoutExpired:
        pass
    proc.kill()
    proc.wait(timeout=3)
    if proc.poll() is None:
        raise ScenarioFailure("owned labrelay pid survived SIGKILL")


def _address_file(daemon: IsolatedDaemon) -> Path:
    return daemon.root / "home" / "state" / "tailcat" / "address"


def _read_address(daemon: IsolatedDaemon) -> str | None:
    try:
        return _address_file(daemon).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _directory_rows(daemon: IsolatedDaemon) -> list[dict[str, Any]]:
    result = _org_request(daemon, "org.network", {"org": ORG})
    directory = result.get("directory")
    rows = directory.get(ORG) if isinstance(directory, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ScenarioFailure("org network returned invalid directory rows")
    return rows


def _directory_devices(daemon: IsolatedDaemon) -> list[str]:
    return sorted(str(row.get("deviceId")) for row in _directory_rows(daemon))


@cache
def _declared_error_codes() -> dict[str, frozenset[str]]:
    return {
        entry["name"]: frozenset(error["code"] for error in entry["errors"])
        for entry in daemon_catalog()["methods"]
    }


def _failure_label(method: str | None, code: object) -> str:
    if isinstance(code, str) and (
        code in ipc_errors.TRANSIENT_CODE_CLASSES
        or (method is not None and code in _declared_error_codes().get(method, ()))
    ):
        return code
    return "unclassified failure"


def _org_request(
    daemon: IsolatedDaemon, method: str, params: dict[str, Any],
) -> dict[str, Any]:
    try:
        result = daemon_request_once(
            method, params, socket_path=daemon.root / "state" / "daemon.sock", timeout=15,
        )
    except (RequestPortError, ipc_errors.TransientDaemonError) as error:
        raise ScenarioFailure(f"{method}: {_failure_label(method, error.code)}") from error
    except (OSError, ValueError) as error:
        raise ScenarioFailure(f"{method}: could not read organization state") from error
    if not isinstance(result, dict):
        raise ScenarioFailure(f"{method}: invalid organization state result")
    return result


def _invite_command(
    daemon: IsolatedDaemon, action: str, *args: str, link: str | None = None,
) -> dict[str, Any]:
    method = f"org.{action}"
    try:
        completed = subprocess.run(
            [str(daemon.executable), "org", action, *args, "--json"],
            env=with_paired_user_id(daemon.env), input=link, text=True,
            capture_output=True, timeout=120, check=False,
        )
        result = json.loads(completed.stdout)
    except ipc_errors.TransientDaemonError as error:
        raise ScenarioFailure(f"org {action}: {_failure_label(method, error.code)}") from error
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ScenarioFailure(f"org {action}: no structured result") from error
    if not isinstance(result, dict):
        raise ScenarioFailure(f"org {action}: no structured result")
    if result.get("ok") is True:
        if completed.returncode == 0:
            return result
        raise ScenarioFailure(f"org {action}: command exited with status {completed.returncode}")
    raise ScenarioFailure(f"org {action}: {_failure_label(method, result.get('code'))}")


def _configure_tailcat(
    daemon: IsolatedDaemon,
    *,
    owner: str,
    listen: str,
    binary: str,
    derp: dict[str, Any],
) -> None:
    """Provision a device and private Unix backend before the v7 control startup."""

    from hyprial.daemon import ensure_device_key

    home = daemon.root / "home"
    home.mkdir(parents=True, exist_ok=True)
    ensure_device_key(
        home,
        owner=owner,
        device_id=daemon.node_id,
        environ={TAILCAT_BINARY_ENV: binary},
    )
    backend = home / 'net'
    backend.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = 'unix:' + str(backend / 'zenoh.sock')
    daemon.env['HYPRIAL_ZENOH_LISTEN'] = 'unixsock-stream/' + str(backend / 'zenoh.sock')
    daemon.env.update(
        {
            "HYPRIAL_OWNER": owner,
            "HYPRIAL_FORWARDING": "on",
            "HYPRIAL_FORWARDING_INBOUND_TARGET": target,
            TAILCAT_BINARY_ENV: binary,
            TAILCAT_DERP_ENV: json.dumps(derp, separators=(",", ":")),
            # First start with a real sidecar handshake comfortably exceeds
            # the product's 30s idle budget on a loaded host (observed ~35s
            # from CLI start to ping-ready); the harness-side timeout in
            # IsolatedDaemon derives from the same variable.
            "HYPRIAL_INIT_READY_TIMEOUT": "90",
        }
    )


def _seed_org_context(daemon: IsolatedDaemon) -> dict[str, Any]:
    """Give alice an accepted org-context so the mesh has a real answer."""

    seed = daemon.root / "org-context-seed.md"
    seed.write_text(ORG_CONTEXT_SEED, encoding="utf-8")
    result = daemon.command(
        "org", "context", "import", str(seed), "--force", "--json"
    )
    if result.get("ok") is not True or result.get("adopted") is not True:
        raise ScenarioFailure("org-context seed was not adopted")
    return result


def _fetch_neighbors(daemon: IsolatedDaemon) -> dict[str, Any]:
    """Call the exact GUI path: org.fetch with the neighbors request mode."""

    return _org_request(daemon, "org.fetch", {"timeoutSeconds": 2, "requestMode": "neighbors"})


def _assert_fetch_counts(
    result: dict[str, Any], *, expected_received: int, label: str
) -> dict[str, Any]:
    count = result.get("responseCount")
    received = result.get("receivedCount")
    rejected = result.get("rejectedCount")
    if count != expected_received:
        raise ScenarioFailure(f"{label}: response count did not match")
    if received != expected_received:
        raise ScenarioFailure(f"{label}: received count did not match")
    if rejected != 0:
        raise ScenarioFailure(f"{label}: rejected count did not match")
    if result.get("requestedSources") != []:
        raise ScenarioFailure(f"{label}: neighbors mode enumerated request sources")
    return result


def _run(binary: str, labrelay_path: str) -> int:
    from hyprial.identity import read_device_record

    executable = hyprial_executable()
    a_listen = free_tcp_endpoint()
    b_listen = free_tcp_endpoint()
    labrelay, derp = _start_labrelay(labrelay_path)
    evidence: dict[str, Any] = {
        "scenario": SCENARIO,
        "org": ORG,
        "derp": derp,
        "aListen": a_listen,
        "bListen": b_listen,
    }
    try:
        with scenario_tempdir(SCENARIO.lower(), directory=short_temp_root()) as root:
            daemon_a = IsolatedDaemon(
                executable, root / "a", "a", listen=a_listen,
                tailcat_forwarding=True,
            )
            daemon_b = IsolatedDaemon(
                executable, root / "b", "b", listen=b_listen,
                tailcat_forwarding=True,
            )
            _configure_tailcat(
                daemon_a, owner="alice", listen=a_listen, binary=binary, derp=derp
            )
            _configure_tailcat(
                daemon_b, owner="bob", listen=b_listen, binary=binary, derp=derp
            )
            try:
                daemon_a.start()
                daemon_b.start()
                # Both sidecars must have written their Tailcat addresses:
                # org create/invite and register-device all need them.
                for daemon in (daemon_a, daemon_b):
                    _wait(
                        f"{daemon.node_id} sidecar address file",
                        lambda d=daemon: _read_address(d),
                        lambda value: isinstance(value, str),
                        timeout=ADDRESS_WAIT_SECONDS,
                    )
                created = daemon_a.command("org", "create", ORG, "--json")
                if created.get("ok") is not True or created.get("org") != ORG:
                    raise ScenarioFailure("org create failed")
                if created.get("devicePublished") is not True:
                    raise ScenarioFailure("inviter's device was not published")
                space_id, acl_space_id = created.get("spaceId"), created.get("aclSpaceId")
                if not isinstance(space_id, str) or not space_id:
                    raise ScenarioFailure("org create returned no directory binding")
                if not isinstance(acl_space_id, str) or not acl_space_id:
                    raise ScenarioFailure("org create returned no ACL binding")
                evidence["spaceId"] = space_id

                orgs = _org_request(daemon_b, "org.list", {})["orgs"]
                if any(row.get("org") == ORG for row in orgs):
                    raise ScenarioFailure("invitee already lists the test organization")
                evidence["startsWithoutOrg"] = True
                try:
                    device = read_device_record(daemon_b.root / "home")
                except (OSError, ValueError) as error:
                    raise ScenarioFailure("invitee device identity is unreadable") from error
                if device is None or not device.client_public or not device.server_public:
                    raise ScenarioFailure("invitee device public keys are unavailable")

                invited = _invite_command(daemon_a, "invite", ORG, "--user", "bob")
                link = invited.get("link")
                if not isinstance(link, str) or not link.startswith("https://"):
                    raise ScenarioFailure("org invite returned no HTTPS link")

                joined = _invite_command(daemon_b, "join", "-", link=link)
                if joined.get("org") != ORG or joined.get("spaceId") != space_id:
                    raise ScenarioFailure("org join returned an unexpected organization binding")
                expected_steps = ["connect-inviter", "join-org", "register-device", "connect-members"]
                steps = joined.get("steps")
                if not isinstance(steps, list) or len(steps) != len(expected_steps) or not all(
                    isinstance(step, dict) and step.get("kind") == kind and step.get("ok") is True
                    for step, kind in zip(steps, expected_steps, strict=True)
                ):
                    raise ScenarioFailure("org join did not complete the four expected steps")
                if steps[2].get("detail") != "registered this device in the org directory":
                    raise ScenarioFailure("org join skipped local device registration")
                evidence["joinSteps"] = [{"kind": kind, "ok": True} for kind in expected_steps]

                for role, bound_space, mode in (
                    ("directory", space_id, "rw"), ("ACL", acl_space_id, "ro"),
                ):
                    members = _org_request(daemon_b, "orgfs.members", {"spaceId": bound_space})["members"]
                    if not any(row.get("user") == "user:bob" and row.get("mode") == mode for row in members):
                        raise ScenarioFailure(f"invitee lacks expected {role} membership mode")
                evidence["memberModes"] = {"directory": "rw", "acl": "ro"}

                for daemon in (daemon_a, daemon_b):
                    _wait(
                        f"{daemon.node_id} directory to list both devices",
                        lambda d=daemon: _directory_devices(d),
                        lambda value: value == ["a", "b"],
                        timeout=DIRECTORY_WAIT_SECONDS,
                    )
                evidence["directory"] = {
                    "a": _directory_devices(daemon_a),
                    "b": _directory_devices(daemon_b),
                }
                invitee_rows = [
                    row for row in _directory_rows(daemon_a)
                    if row.get("owner") == device.owner and row.get("deviceId") == device.device_id
                ]
                if len(invitee_rows) != 1 or (
                    invitee_rows[0].get("clientPublic"), invitee_rows[0].get("serverPublic"),
                ) != (device.client_public, device.server_public):
                    raise ScenarioFailure("inviter directory does not match the invitee's device keys")
                evidence["inviteeDeviceKeysMatch"] = True

                # orgfs traffic in both directions through the org's space.
                daemon_a.command(
                    "org", "fs", "write", space_id, "from-alice.md",
                    "e2e-025-alice-to-bob", "--json",
                )
                _wait(
                    "alice's document to replicate to bob",
                    lambda: daemon_b.command(
                        "org", "fs", "read", space_id, "from-alice.md", "--json", timeout=15
                    ),
                    lambda value: isinstance(value, dict)
                    and value.get("text") == "e2e-025-alice-to-bob",
                    timeout=REPLICATE_WAIT_SECONDS,
                )
                daemon_b.command(
                    "org", "fs", "write", space_id, "from-bob.md",
                    "e2e-025-bob-to-alice", "--json",
                )
                _wait(
                    "bob's document to replicate to alice",
                    lambda: daemon_a.command(
                        "org", "fs", "read", space_id, "from-bob.md", "--json", timeout=15
                    ),
                    lambda value: isinstance(value, dict)
                    and value.get("text") == "e2e-025-bob-to-alice",
                    timeout=REPLICATE_WAIT_SECONDS,
                )
                evidence["orgfsRoundtrip"] = True

                # Path proof on bob: business traffic rides the sidecar's
                # mapped loopback ports, never a direct dial of alice's
                # Zenoh listener.
                ps_b = daemon_b.ps()
                forwarding = ps_b.get("forwarding")
                endpoints = (
                    forwarding.get("endpoints") if isinstance(forwarding, dict) else None
                )
                if (
                    not isinstance(endpoints, list)
                    or not endpoints
                    or not all(
                        str(endpoint).startswith('unixsock-stream/' + str(daemon_b.root / 'home'))
                        for endpoint in endpoints
                    )
                ):
                    raise ScenarioFailure("invitee's forwarding endpoints are not sidecar-mapped private slots")
                zenoh = ps_b.get("zenoh")
                connect = [str(item) for item in zenoh.get("connect", [])] if isinstance(zenoh, dict) else []
                a_backend = daemon_a.env['HYPRIAL_ZENOH_LISTEN']
                if a_listen in connect or a_backend in connect:
                    raise ScenarioFailure("invitee dials the inviter's Zenoh listener directly")
                if any(endpoint not in connect for endpoint in endpoints):
                    raise ScenarioFailure("invitee's session does not dial the mapped endpoints")
                evidence["pathEvidence"] = {
                    "bForwardingEndpoints": endpoints,
                    "bZenohConnect": connect,
                    "aListenAbsentFromConnect": True,
                }

                # org.fetch over the same sidecar path.  Seed alice's accepted
                # slot, then ask from bob with the exact GUI request mode.
                _seed_org_context(daemon_a)
                fetched = _assert_fetch_counts(
                    _fetch_neighbors(daemon_b),
                    expected_received=1,
                    label="org.fetch neighbors",
                )
                candidates = fetched.get("candidates")
                if not isinstance(candidates, list) or len(candidates) != 1:
                    raise ScenarioFailure("org.fetch did not stage exactly one candidate")
                candidate = candidates[0]
                if not isinstance(candidate, dict):
                    raise ScenarioFailure("org.fetch candidate is not an object")
                if candidate.get("source") != "a":
                    raise ScenarioFailure("org.fetch candidate did not come from the inviter")
                if candidate.get("publisher") != "alice" or candidate.get("version") != 2:
                    raise ScenarioFailure("org.fetch candidate publisher or version did not match")
                evidence["orgFetch"] = {
                    "requestMode": "neighbors",
                    "requestedSources": fetched.get("requestedSources"),
                    "responseCount": fetched.get("responseCount"),
                    "receivedCount": fetched.get("receivedCount"),
                    "rejectedCount": fetched.get("rejectedCount"),
                    "candidateSource": candidate.get("source"),
                    "candidatePublisher": candidate.get("publisher"),
                    "candidateVersion": candidate.get("version"),
                }

                # A stopped peer must produce an empty answer, never a
                # fabricated success or a stale candidate from the first fetch.
                daemon_a.stop()
                _wait(
                    "alice daemon socket to disappear",
                    lambda: (daemon_a.root / "state" / "daemon.sock").exists(),
                    lambda exists: exists is False,
                    timeout=15,
                )
                empty = _assert_fetch_counts(
                    _fetch_neighbors(daemon_b),
                    expected_received=0,
                    label="org.fetch after peer stop",
                )
                if empty.get("candidates") != []:
                    raise ScenarioFailure("org.fetch received candidates after the peer stopped")
                evidence["orgFetchAfterPeerStop"] = {
                    "responseCount": empty.get("responseCount"),
                    "receivedCount": empty.get("receivedCount"),
                    "rejectedCount": empty.get("rejectedCount"),
                    "candidates": empty.get("candidates"),
                }
            finally:
                for daemon in (daemon_b, daemon_a):
                    try:
                        daemon.stop()
                    except ipc_errors.TransientDaemonError as error:
                        print(f"RESULT info E2E-025 daemon stop: {_failure_label(None, error.code)}")
                    except BaseException:  # noqa: BLE001 - stop both
                        print("RESULT info E2E-025 daemon stop: cleanup failed")
        evidence["result"] = "PASS"
        print(
            "RESULT PASS E2E-025 tailcat-org-invite-join "
            "join=4/4 directory=2+2 orgfs=roundtrip orgfetch=neighbors+0 "
            "path=tailcat cleanup=clean"
        )
        return 0
    finally:
        _stop_labrelay(labrelay)
        _write_evidence(evidence)


def _write_evidence(evidence: dict[str, Any]) -> None:
    try:
        target = artifacts_root()
        target.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        path = target / f"e2e-025-evidence-{stamp}.json"
        path.write_text(
            json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"RESULT evidence E2E-025 written to {path}")
    except OSError:
        print("RESULT info E2E-025 evidence: write failed")


def main() -> int:
    binary = os.environ.get(TAILCAT_BINARY_ENV, "").strip()
    labrelay = os.environ.get(LABRELAY_ENV, "").strip()
    if not all(value and Path(value).is_file() for value in (binary, labrelay)):
        print("RESULT BLOCKED E2E-025 tailcat-org-invite-join: sidecar or relay fixture unavailable")
        return 3

    def expired(_signum: int, _frame: object) -> None:
        raise ScenarioTimeout(
            f"{SCENARIO} exceeded its {OVERALL_TIMEOUT_SECONDS}s overall deadline"
        )

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(OVERALL_TIMEOUT_SECONDS)
    try:
        return _run(binary, labrelay)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def _entrypoint() -> int:
    try:
        return main()
    except ScenarioFailure as error:
        detail = str(error)
    except ipc_errors.TransientDaemonError as error:
        detail = f"scenario: {_failure_label(None, error.code)}"
    except (AssertionError, OSError, KeyError, ValueError, subprocess.SubprocessError):
        detail = "scenario: execution failed"
    print(f"RESULT FAIL E2E-025 tailcat-org-invite-join {detail}")
    return 1


if __name__ == "__main__":
    raise SystemExit(_entrypoint())
