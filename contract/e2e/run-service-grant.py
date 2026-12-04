#!/usr/bin/env python3
"""E2E-033: three-daemon service grants over real Tailcat sidecars."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp
from typing import Any, Iterable, NoReturn, Sequence
from urllib.parse import urlsplit

from mobe.daemon import DEFAULT_PROFILE, NetworkProfile, read_profile, validate_profile
from mobe.kernel import write_private_file_atomic

_SIBLINGS = str(Path(__file__).resolve().parent)
if _SIBLINGS not in sys.path:
    sys.path.insert(0, _SIBLINGS)

from _daemon_runner import artifacts_root, mobe_executable, short_temp_root  # noqa: E402
from _service_grant_fixture import supports_unix_bridge  # noqa: E402
from _service_grant_scenario import SCENARIO, TAILCAT, Scenario  # noqa: E402


class PrerequisiteUnavailable(RuntimeError):
    """An authored prerequisite message safe to include in evidence."""


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        super().error("invalid arguments; use --issuer with --client-id or use --profile")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = _ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--issuer", help="Approved staging OIDC issuer (HTTPS).")
    source.add_argument("--profile", type=Path, help="Copy an approved staging profile.json into each test home.")
    parser.add_argument("--client-id", help="Public OIDC client id for --issuer.")
    args = parser.parse_args(argv)
    if (args.issuer is None) != (args.client_id is None):
        parser.error("issuer and client id must be supplied together")
    return args


def load_staging_profile(args: argparse.Namespace) -> NetworkProfile:
    if args.profile is None and args.issuer is None:
        raise PrerequisiteUnavailable("requires an explicit staging profile or issuer and client id")
    try:
        profile = (
            read_profile(args.profile) if args.profile is not None
            else NetworkProfile(org="e2e-033", issuer=args.issuer, client_id=args.client_id)
        )
        validate_profile(profile, source="E2E-033 staging profile")
        issuer = urlsplit(profile.issuer)
        host = issuer.hostname
        production = urlsplit(DEFAULT_PROFILE.issuer).hostname
        if not host or issuer.username is not None or issuer.password is not None:
            raise ValueError("invalid issuer authority")
    except (OSError, ValueError):
        raise PrerequisiteUnavailable("invalid staging profile") from None
    if host.rstrip(".") == production:
        raise PrerequisiteUnavailable("requires a non-production OIDC issuer")
    return profile


def _binaries() -> tuple[Path, str, str]:
    names = (TAILCAT["TAILCAT_BINARY_ENV"], TAILCAT["LABRELAY_ENV"])
    binaries: list[str] = []
    for name in names:
        value = os.environ.get(name, "").strip()
        if not value or not Path(value).is_file() or not os.access(value, os.X_OK):
            raise PrerequisiteUnavailable(f"missing executable: {name}")
        binaries.append(str(Path(value).resolve()))
    try:
        executable = mobe_executable().resolve()
    except (AssertionError, OSError, RuntimeError):
        raise PrerequisiteUnavailable("mobe executable unavailable; configure MOBE_BIN") from None
    return executable, binaries[0], binaries[1]


def _verdict(steps: list[dict[str, Any]]) -> str:
    statuses = {row["status"] for row in steps}
    return "FAIL" if "FAIL" in statuses else "BLOCKED" if "BLOCKED" in statuses else "PASS"


def _publish(evidence: dict[str, Any], protected: Iterable[str]) -> Path:
    payload = json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False)
    if any(value and json.dumps(value, ensure_ascii=False)[1:-1] in payload for value in protected):
        raise AssertionError("evidence contained a protected value")
    target = artifacts_root()
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    directory = Path(mkdtemp(prefix=f"e2e-033-{stamp}-", dir=target))
    path = directory / "e2e-033-evidence.json"
    write_private_file_atomic(path, (payload + "\n").encode(), exclusive=True)
    return path


def _start_relay(path: str) -> tuple[subprocess.Popen[str], dict[str, Any]]:
    def expired(_signum: int, _frame: object) -> None:
        raise TimeoutError()

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.alarm(20)
        return TAILCAT["_start_labrelay"](path)
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError):
        raise PrerequisiteUnavailable("owned labrelay did not become ready") from None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def main(argv: Sequence[str] | None = None) -> int:
    """Publish a verdict after the owned daemons and relay have been checked."""

    args = parse_args(argv)
    started = time.monotonic()
    root = None
    scenario = None
    relay = None
    relay_exit = None
    relay_ready = False
    failed_roles: list[str] = []
    shutdown_unconfirmed = False
    steps: list[dict[str, Any]] = []

    def record(step: str, status: str, detail: str) -> None:
        steps.append({"step": step, "status": status, "detail": detail})

    try:
        profile = load_staging_profile(args)
        if not hasattr(signal, "SIGALRM") or not supports_unix_bridge():
            raise PrerequisiteUnavailable("requires a POSIX host with Unix sockets")
        executable, binary, labrelay = _binaries()
        try:
            terminal = open("/dev/tty", "w", encoding="utf-8")
        except OSError:
            raise PrerequisiteUnavailable("requires an attended terminal") from None
        with terminal:
            root = Path(mkdtemp(prefix="mobe-033-", dir=short_temp_root()))
            relay, derp = _start_relay(labrelay)
            if derp.get("host") != "127.0.0.1":
                raise PrerequisiteUnavailable("owned labrelay must advertise loopback")
            relay_ready = True
            scenario = Scenario(root, executable, binary, derp, profile)
            scenario.run(terminal)
    except PrerequisiteUnavailable as error:
        record("prerequisite", "BLOCKED", str(error))
    except (Exception, KeyboardInterrupt):
        record("runner", "FAIL", "scenario execution failed")
    finally:
        if scenario is not None:
            steps[:0] = scenario.results
            try:
                failed_roles = scenario.close()
            except (Exception, KeyboardInterrupt):
                shutdown_unconfirmed = True
                record("daemon-teardown", "FAIL", "scenario resource stop unverified")
            if failed_roles:
                shutdown_unconfirmed = True
                record("daemon-teardown", "FAIL", "daemon stop unverified")
        if relay is not None:
            try:
                TAILCAT["_stop_labrelay"](relay)
                relay_exit = relay.returncode
            except (Exception, KeyboardInterrupt):
                shutdown_unconfirmed = True
                record("relay-teardown", "FAIL", "owned labrelay stop unverified")
            finally:
                for stream in (relay.stdin, relay.stdout, relay.stderr):
                    if stream is not None:
                        stream.close()
            if relay_exit not in (None, 0):
                record("relay-teardown", "FAIL", "owned labrelay did not exit normally")

    evidence = dict(scenario.evidence) if scenario is not None else {"scenario": SCENARIO}
    if scenario is not None and _verdict(steps) != "PASS":
        try:
            evidence["diagnostics"] = scenario.diagnostics()
        except (OSError, UnicodeError):
            evidence["diagnosticsUnavailable"] = True
    if root is not None and not shutdown_unconfirmed:
        try:
            shutil.rmtree(root)
        except OSError:
            record("root-cleanup", "FAIL", "private root cleanup incomplete")
    root_retained = root is not None and root.exists()
    verdict = _verdict(steps)
    evidence.update(
        result=verdict,
        elapsedSeconds=round(time.monotonic() - started, 3),
        steps=steps,
        teardown={
            "unconfirmedDaemonRoles": failed_roles,
            "labrelayReady": relay_ready,
            "labrelayExitCode": relay_exit,
            "shutdownUnconfirmed": shutdown_unconfirmed,
            "rootRetained": root_retained,
        },
    )
    try:
        path = _publish(evidence, scenario.protected if scenario is not None else ())
    except (AssertionError, OSError, ValueError):
        verdict = "FAIL"
        print(f"RESULT info {SCENARIO} evidence publication failed", flush=True)
    else:
        print(f"RESULT evidence {SCENARIO} written to {path}", flush=True)
    if root_retained:
        print(f"RESULT info {SCENARIO} private root retained at {root}", flush=True)
    print(f"RESULT {verdict} {SCENARIO} service-grant complete", flush=True)
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 3}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
