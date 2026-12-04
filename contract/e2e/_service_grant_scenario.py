"""Ordered, independently evidenced phases for the real service-grant E2E."""

from __future__ import annotations

import json
import re
import runpy
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from secrets import token_urlsafe
from typing import Any, Callable, TextIO

from mobe.daemon import NetworkProfile
from mobe.identity import DeviceRecord, read_onboarding_identity
from mobe.kernel import canonical_user_uri

_SIBLINGS = str(Path(__file__).resolve().parent)
if _SIBLINGS not in sys.path:
    sys.path.insert(0, _SIBLINGS)

from _daemon_runner import free_tcp_endpoint  # noqa: E402
from _service_grant_runtime import (  # noqa: E402
    ScenarioFailure,
    ServiceGrantDaemon,
    login_role,
    prepare_login,
    require_distinct_roles,
    require_role_profile,
)
from _tailcat_isolation import tailcat_forwarding_env  # noqa: E402
from _service_grant_fixture import (  # noqa: E402
    EchoBackend,
    catalog_document,
    daemon_events,
    directory_rows,
    echo_on_socket,
    echo_outcome,
    elapsed_since,
    free_port_from_endpoint,
    open_echo,
    probe_echo,
    provider_inventory,
    provider_matches,
    remove_manual_access,
    require_provider_entry_id,
    roster_key_matches,
    write_manual_access,
)

SCENARIO = "E2E-033"
ORG = "group-demo"
OVERALL_TIMEOUT_SECONDS = 900
WAIT_SECONDS = 75
TAILCAT = runpy.run_path(str(Path(__file__).with_name("run-tailcat-org-invite-join.py")))


class ScenarioTimeout(RuntimeError):
    """The post-login scenario deadline expired."""


def wait(description: str, probe: Callable[[], Any], accept: Callable[[Any], bool], *, timeout: float) -> Any:
    """Use the shared polling loop and report only the authored probe description."""

    def probe_safely() -> tuple[bool, Any]:
        try:
            return True, probe()
        except (OSError, subprocess.SubprocessError):
            return False, None

    try:
        _, value = TAILCAT["_wait"](
            description, probe_safely, lambda result: result[0] and accept(result[1]), timeout=timeout
        )
        return value
    except ScenarioFailure:
        raise
    except AssertionError:
        raise ScenarioFailure(f"{description} did not complete within {timeout:g}s") from None


class PhaseFailure(AssertionError):
    """A failed assertion with structured, secret-safe partial evidence."""

    def __init__(self, message: str, data: dict[str, Any]) -> None:
        super().__init__(message)
        self.data = data


class Scenario:
    """Own exactly three disposable daemons, one relay client set, and one echo backend."""

    def __init__(
        self, root: Path, executable: Path, binary: str, derp: dict[str, Any], profile: NetworkProfile,
    ) -> None:
        self.root = root
        self.binary = binary
        self.derp = derp
        self.profile = profile
        self.devices: dict[str, DeviceRecord] = {}
        self.subjects: dict[str, Any] = {}
        self.attempted_roles: set[str] = set()
        self.protected: set[str] = set()
        self.results: list[dict[str, Any]] = []
        self.evidence: dict[str, Any] = {
            "scenario": SCENARIO,
            "org": ORG,
            "isolation": {
                "identityEnvironment": "staging profile",
                "network": "staging OIDC login; loopback data plane via the owned local labrelay",
                "daemonRoles": ["a", "b", "c"],
            },
        }
        self.daemons = {
            role: ServiceGrantDaemon(executable, root / role, role, tailcat_forwarding=True)
            for role in ("a", "b", "c")
        }
        self.a = self.daemons["a"]
        self.b = self.daemons["b"]
        self.c = self.daemons["c"]
        self.backend: EchoBackend | None = None
        self.space_id = ""
        self.recipients_ready = False
        self.remote_port = 0
        self.direct_grant_id = ""
        self.provider_entry = ""
        self.secret = ""
        self.bob_mapping_port = 0
        self.carol_mapping_port = 0
        self.held_bob: socket.socket | None = None
        self.key_unavailable_at_grant: list[int] = []

    def login(self, terminal: TextIO) -> None:
        for role, daemon in self.daemons.items():
            prepare_login(daemon, self.profile, self.binary)
            self.attempted_roles.add(role)
            self.devices[role], self.subjects[role] = login_role(
                daemon, role.upper(), self.profile, terminal, self.protected,
            )
        require_distinct_roles(self.devices.values(), self.subjects.values())
        for role, daemon in self.daemons.items():
            device = self.devices[role]
            daemon.env.update(tailcat_forwarding_env())
            daemon.env["MOBE_USER_ID"] = self.subjects[role].user_id
            TAILCAT["_configure_tailcat"](
                daemon,
                owner=device.owner,
                listen=daemon.env["MOBE_ZENOH_LISTEN"],
                binary=self.binary,
                derp=self.derp,
            )

    def _start_role(self, role: str) -> None:
        daemon = self.daemons[role]
        require_role_profile(daemon, self.profile)
        daemon.start()

    def execute(self) -> None:
        """Run all independent phases and turn every outcome into a RESULT row."""

        phases = (
            ("01-org-and-device-keys", self.phase_org, ()),
            ("02-expose-default-deny", self.phase_expose, ("org",)),
            ("03-store-key-and-grant-bob", self.phase_grant, ("recipients", "exposure")),
            ("04-recipient-grant-service-key", self.phase_recipient, ("directGrant",)),
            ("05-echo-carol-deny-roster-key", self.phase_echo, ("directGrant",)),
            ("06-renew-same-grant", self.phase_renew, ("directGrant",)),
            ("07-revoke-direct-grant", self.phase_revoke, ("directGrant",)),
            ("08-members-grant-and-revoke", self.phase_members, ("recipients", "exposure")),
            ("09-unexpose-revokes-all", self.phase_unexpose, ("org", "exposure")),
            ("10-bob-restart-rederives", self.phase_restart, ("recipients",)),
        )
        for name, function, requirements in phases:
            missing = [item for item in requirements if not self._ready(item)]
            if missing:
                self._record(name, "BLOCKED", {"missingPrerequisites": missing}, "prerequisite unavailable")
                continue
            self._run_phase(name, function)

    def _ready(self, item: str) -> bool:
        return {
            "org": bool(self.space_id),
            "recipients": self.recipients_ready,
            "exposure": self.remote_port > 0,
            "directGrant": bool(self.direct_grant_id),
        }[item]

    def _run_phase(self, name: str, function: Callable[[], dict[str, Any]]) -> None:
        started = time.monotonic()
        try:
            data = function()
        except PhaseFailure as error:
            self._record(
                name,
                "FAIL",
                {"elapsedSeconds": elapsed_since(started), **error.data},
                str(error),
            )
            return
        except ScenarioTimeout:
            raise
        except ScenarioFailure as error:
            self._record(name, "FAIL", {"elapsedSeconds": elapsed_since(started)}, str(error))
            return
        except Exception:
            self._record(name, "FAIL", {"elapsedSeconds": elapsed_since(started)}, "unexpected phase failure")
            return
        self._record(name, "PASS", {"elapsedSeconds": elapsed_since(started), **data}, "assertions satisfied")

    def _record(self, name: str, status: str, data: dict[str, Any], detail: str) -> None:
        row = {"step": name, "status": status, "detail": detail, **data}
        self.results.append(row)
        print(f"RESULT info {SCENARIO} {status} {name} {row['detail']}", flush=True)

    def phase_org(self) -> dict[str, Any]:
        """Create the OrgFS org and verify replicated rows against committed devices."""

        for role, daemon in self.daemons.items():
            self._start_role(role)
            wait(
                f"{role} sidecar address",
                lambda d=daemon: TAILCAT["_read_address"](d),
                lambda value: isinstance(value, str),
                timeout=TAILCAT["ADDRESS_WAIT_SECONDS"],
            )
        created = self.a.command("org", "create", ORG, "--json")
        if created.get("ok") is not True or created.get("devicePublished") is not True:
            raise ScenarioFailure("org create did not publish Alice's device")
        space_id = created.get("spaceId")
        if not isinstance(space_id, str) or not space_id:
            raise ScenarioFailure("org create returned no spaceId")
        self.space_id = space_id
        join_counts = {}
        join_errors = {}
        for role in ("b", "c"):
            try:
                device = self.devices[role]
                invited = self.a.request("org.invite", {"org": ORG, "user": device.owner})
                link = invited.get("link")
                if not isinstance(link, str) or not link.startswith("https://"):
                    raise ScenarioFailure("invite returned no HTTPS link")
                self.protected.add(link)
                if isinstance(invited.get("invite"), str):
                    self.protected.add(invited["invite"])
                joined = self.daemons[role].command("org", "join", "-", "--json", stdin=link, timeout=120)
                if joined.get("org") != ORG or joined.get("spaceId") != self.space_id:
                    raise ScenarioFailure("role did not join the intended org and directory")
                steps = joined.get("steps")
                kinds = ["connect-inviter", "join-org", "register-device", "connect-members"]
                if not isinstance(steps, list) or [
                    step.get("kind") for step in steps if isinstance(step, dict) and step.get("ok") is True
                ] != kinds or len(steps) != len(kinds):
                    raise ScenarioFailure("org join did not complete its four bootstrap steps")
                join_counts[role] = len(steps)
            except ScenarioTimeout:
                raise
            except ScenarioFailure as error:
                join_errors[role] = str(error)
            except Exception:
                join_errors[role] = "unexpected join failure"
        directory_checks = {}
        committed = {}
        for role, daemon in self.daemons.items():
            try:
                directory_checks[role] = wait(
                    f"{role} replicated committed device rows",
                    lambda d=daemon: self._directory_matches(directory_rows(d, ORG)),
                    lambda matched: matched is True,
                    timeout=20 if join_errors else WAIT_SECONDS,
                )
            except AssertionError:
                directory_checks[role] = False
            _, device, subject = read_onboarding_identity(daemon.root / "home")
            committed[role] = device == self.devices[role] and subject == self.subjects[role]
        self.recipients_ready = not join_errors and all(directory_checks.values()) and all(committed.values())
        evidence = {
            "joinStepCounts": join_counts,
            "joinErrors": join_errors,
            "directoryMatchesCommittedDevices": directory_checks,
            "committedRoleSubjects": committed,
            "realLoginPerformed": True,
        }
        if not self.recipients_ready:
            raise PhaseFailure("org join or committed encrypted-device prerequisites failed", evidence)
        return evidence

    def _directory_matches(self, rows: list[dict[str, Any]]) -> bool:
        by_id = {row.get("deviceId"): row for row in rows}
        if len(rows) != len(self.devices) or set(by_id) != {d.device_id for d in self.devices.values()}:
            return False
        return all(
            row.get("owner") == device.owner
            and row.get("serverPublic") == device.server_public
            and row.get("clientPublic") == device.client_public
            and row.get("deviceUid") == device.device_uid
            and bool(row.get("encryptionKeyId") and row.get("encryptionPublicKey"))
            for device in self.devices.values()
            for row in (by_id[device.device_id],)
        )

    def phase_expose(self) -> dict[str, Any]:
        """Expose a real TCP echo through the key-observing Unix bridge and prove default deny."""

        backend = self.backend = EchoBackend(self.root)
        self.remote_port = free_port_from_endpoint(free_tcp_endpoint())
        exposed = self.a.command(
            "org",
            "service",
            "expose",
            str(self.remote_port),
            "--target",
            backend.target,
            "--proxy-protocol",
            "v2",
            "--json",
        )
        exposure = exposed.get("exposure")
        if not isinstance(exposure, dict) or exposure.get("port") != self.remote_port:
            raise ScenarioFailure("expose returned no matching exposure")
        if not self.recipients_ready:
            raise PhaseFailure(
                "exposure succeeded; Bob and Carol are unavailable for default-deny probes",
                {"remotePort": self.remote_port, "exposureCreated": True, "recipientsReady": False},
            )
        alice_device = self.devices["a"]
        catalog = self.a.request("orgfs.create", {"name": "e2e-033-manual-catalog"})
        catalog_space = catalog.get("space_id")
        catalog_owner = canonical_user_uri(alice_device.owner)
        if not isinstance(catalog_space, str) or not catalog_space or catalog.get("owner") != catalog_owner:
            raise ScenarioFailure("manual catalog space did not match the committed owner")
        text = catalog_document(self.remote_port, alice_device.device_id)
        self.a.request(
            "orgfs.write", {"spaceId": catalog_space, "path": "manual-echo.md", "text": text}
        )
        address = TAILCAT["_read_address"](self.a)
        if not address:
            raise ScenarioFailure("Alice's owned sidecar address is unavailable")
        invited = set()
        for role in ("b", "c"):
            daemon = self.daemons[role]
            member = canonical_user_uri(self.devices[role].owner)
            if member not in invited and member != catalog_owner:
                self.a.request("orgfs.invite", {"spaceId": catalog_space, "user": member, "mode": "ro"})
                invited.add(member)
            wait(
                f"{role} manual catalog space join",
                lambda d=daemon: d.request("orgfs.join", {"spaceId": catalog_space}),
                lambda value: value.get("space_id") == catalog_space and value.get("owner") == catalog_owner,
                timeout=WAIT_SECONDS,
            )
            rows = directory_rows(daemon, ORG)
            alice = next(row for row in rows if row.get("deviceId") == alice_device.device_id)
            if alice.get("serverPublic") != alice_device.server_public or alice.get("addressPresent") is not True:
                raise ScenarioFailure("manual routing record does not match Alice's published device")
            write_manual_access(daemon, catalog_space, catalog_owner, alice, address, self.remote_port)
            wait(
                f"{role} manual catalog replication",
                lambda d=daemon: d.command("org", "service", "guide", "manual-echo", "--json"),
                lambda value: value.get("entry", {}).get("remotePort") == self.remote_port,
                timeout=WAIT_SECONDS,
            )
        bob_port = self._connect(self.b, "manual-echo")
        carol_port = self._connect(self.c, "manual-echo")
        self.carol_mapping_port = carol_port
        before = backend.tcp_echo_count
        probes = {}
        for node, port in (("bob", bob_port), ("carol", carol_port)):
            probes[node] = wait(
                f"pre-grant {node} remote admission closure",
                lambda p=port: probe_echo(p, b"e2e-033-pre-grant"),
                lambda value: value == "closed",
                timeout=35,
            )
        if backend.tcp_echo_count != before:
            raise ScenarioFailure("a pre-grant denied connection reached the TCP echo backend")
        self.b.command("org", "service", "disconnect", "manual-echo", "--json")
        remove_manual_access(self.b)
        return {
            "remotePort": self.remote_port,
            "proxyProtocol": "v2",
            "preGrantProbes": probes,
            "deniedBackendConnections": backend.tcp_echo_count - before,
            "carolManualMappingRetained": True,
        }

    def phase_grant(self) -> dict[str, Any]:
        """Create the source through the product API and issue a named credentialed grant."""

        from mobe.identity import create_user_provider

        self.secret = token_urlsafe(32)
        self.protected.add(self.secret)
        create_user_provider(self.a.root / "home", "e2e-gateway", {"API_KEY": self.secret})
        granted = self._grant(self._device_target("b"), "echo-bob", credential=True)
        grant = granted.get("grant", {})
        grant_id = grant.get("grantId")
        if not isinstance(grant_id, str) or not grant_id.startswith("sg."):
            raise ScenarioFailure("grant returned no grant id")
        self.direct_grant_id = grant_id
        if granted.get("updated") is True or grant.get("hasCredential") is not True:
            raise ScenarioFailure("initial grant was updated or lost its credential marker")
        return {
            "grantId": grant_id,
            "serviceName": "echo-bob",
            "plaintextInGrantResponse": False,
        }

    def phase_recipient(self) -> dict[str, Any]:
        """Check grant, pre-connect list, derived guide, and sealed Key independently."""

        errors = []
        data: dict[str, Any] = {"grantId": self.direct_grant_id}
        try:
            received = wait(
                "Bob effective received grant",
                lambda: self._received(self.b, self.direct_grant_id),
                lambda value: isinstance(value, dict) and value.get("effective") is True,
                timeout=WAIT_SECONDS,
            )
            data["receivedGrant"] = self._grant_summary(received)
        except AssertionError as error:
            errors.append(str(error))
        try:
            guide = wait(
                "Bob derived service guide",
                lambda: self.b.command("org", "service", "guide", "echo-bob", "--json"),
                lambda value: value.get("entry", {}).get("name") == "echo-bob"
                and value.get("entry", {}).get("remotePort") == self.remote_port,
                timeout=WAIT_SECONDS,
            )
            data["derivedGuide"] = {
                "name": guide["entry"]["name"],
                "remotePort": guide["entry"]["remotePort"],
            }
        except AssertionError as error:
            errors.append(str(error))
        try:
            keyed = self._wait_key("Bob grant provider value", self.direct_grant_id)
            self.provider_entry = keyed["entryId"]
            if keyed.get("serviceName") != "echo-bob" or keyed.get("connected") is not False:
                raise ScenarioFailure("recipient did not report the derived service as unconnected")
            if self._service_row(self.b, "echo-bob") is not None:
                raise ScenarioFailure("grant unexpectedly appeared as a mapped service before connect")
            data["preConnectMappingAbsent"] = True
            data["receivedGrantWithKey"] = self._grant_summary(keyed)
            data["providerValueMatches"] = True
            data["providerInventory"] = provider_inventory(self.b.root / "home", self.provider_entry)
            if data["providerInventory"]["selectedCount"] != 1 or len(data["providerInventory"]["entries"]) != 1:
                raise ScenarioFailure("Bob does not have exactly one selected grant provider entry")
        except AssertionError as error:
            errors.append(str(error))
        self.key_unavailable_at_grant = daemon_events(self.a, "service.grant.key_unavailable", self.direct_grant_id)
        data["aliceKeyUnavailableAtGrant"] = self.key_unavailable_at_grant
        if errors:
            raise PhaseFailure("recipient checks failed", {**data, "checks": errors})
        return data

    def phase_echo(self) -> dict[str, Any]:
        """Prove Bob's echo, Carol's denial, and the actual PROXY key against Bob's roster."""

        if self.backend is None:
            raise ScenarioFailure("echo backend is unavailable")
        self.bob_mapping_port = self._connect(self.b, "echo-bob")
        self.held_bob = wait(
            "Bob held echo connection",
            lambda: open_echo(self.bob_mapping_port, b"e2e-033-bob-initial"),
            lambda value: value is not None,
            timeout=WAIT_SECONDS,
        )
        carol_probe = wait(
            "Carol remains denied after Bob's direct grant",
            lambda: probe_echo(self.carol_mapping_port, b"e2e-033-carol-direct"),
            lambda value: value == "closed",
            timeout=35,
        )
        if not self.backend.observed_keys:
            raise ScenarioFailure("the PROXY bridge observed no peer key")
        observed = self.backend.observed_keys[-1]
        roster = wait(
            "PROXY peer key equals Bob's roster entry",
            lambda: roster_key_matches(
                self.b, self.space_id, self.devices["b"], self.devices["a"].server_public, observed
            ),
            lambda value: value.get("matched") is True,
            timeout=35,
        )
        quiescence = self._key_unavailable_quiescence()
        return {
            "bobEcho": True,
            "heldConnectionOpen": True,
            "carolProbe": carol_probe,
            "proxyPeerEqualsRoster": roster,
            "aliceKeyUnavailable": quiescence,
        }

    def phase_renew(self) -> dict[str, Any]:
        """Rotate the source and renew in place while holding Bob's mapped stream."""

        from mobe.identity import SecretResolver

        if self.held_bob is None:
            raise ScenarioFailure("Bob has no held connection from the echo phase")
        previous_secret = self.secret
        self.secret = token_urlsafe(32)
        self.protected.add(self.secret)
        SecretResolver(self.a.root / "home", None).write_user_provider(
            "e2e-gateway", {"API_KEY": self.secret}
        )
        renewed = self._grant(self._device_target("b"), "echo-bob", credential=True)
        grant = renewed.get("grant", {})
        if renewed.get("updated") is not True or grant.get("grantId") != self.direct_grant_id:
            raise ScenarioFailure("renewal did not update the same grant id")
        if not self.provider_entry:
            raise ScenarioFailure("initial grant did not yield a stored provider entry")
        keyed = self._wait_key("renewed provider value through product reader", self.direct_grant_id)
        if keyed["entryId"] != self.provider_entry:
            raise ScenarioFailure("renewal changed the public provider entry")
        if provider_matches(self.b.root / "home", self.provider_entry, previous_secret):
            raise ScenarioFailure("renewed provider value did not replace the old value")
        inventory = provider_inventory(self.b.root / "home", self.provider_entry)
        if inventory["selectedCount"] != 1 or len(inventory["entries"]) != 1:
            raise ScenarioFailure("renewal duplicated the provider entry")
        if not echo_on_socket(self.held_bob, b"e2e-033-renewed-held"):
            raise ScenarioFailure("renewal interrupted Bob's established mapped connection")
        row = self._service_row(self.b, "echo-bob")
        if row is None or row.get("localPort") != self.bob_mapping_port:
            raise ScenarioFailure("renewal changed or removed Bob's mapping")
        return {
            "grantIdUnchanged": True,
            "providerEntryUnchanged": self.provider_entry,
            "receivedGrantWithKey": self._grant_summary(keyed),
            "providerValueUpdated": True,
            "selectedEntryCount": inventory["selectedCount"],
            "heldMappingEcho": True,
            "localPortUnchanged": True,
        }

    def phase_revoke(self) -> dict[str, Any]:
        """Measure exposing-side stream closure and recipient-side withdrawal independently."""

        started = time.monotonic()
        revoked = self.a.command(
            "org", "service", "revoke", self.direct_grant_id, "--org", ORG, "--json"
        )
        if revoked.get("revoked") is not True:
            raise ScenarioFailure("direct grant revoke returned false")
        timings: dict[str, Any] = {}
        errors = []
        held = self.held_bob
        if held is None:
            errors.append("held connection unavailable for withdrawal check")
        else:
            try:
                wait(
                    "Bob held connection closure after revoke",
                    lambda: echo_outcome(held, b"e2e-033-revoke-held"),
                    lambda value: value == "closed",
                    timeout=WAIT_SECONDS,
                )
                timings["exposingExistingConnectionClosedSeconds"] = elapsed_since(started)
            except AssertionError as error:
                errors.append(str(error))
        try:
            if not self.bob_mapping_port:
                raise ScenarioFailure("mapped port unavailable for withdrawal check")
            probe = wait(
                "Bob fresh connection after revoke",
                lambda: probe_echo(self.bob_mapping_port, b"e2e-033-revoke-fresh"),
                lambda value: value in {"closed", "connect-refused"},
                timeout=WAIT_SECONDS,
            )
            timings["freshConnectionResult"] = probe
            timings["freshConnectionDeniedSeconds"] = elapsed_since(started)
        except AssertionError as error:
            errors.append(str(error))
        checks = (
            (
                "recipientProviderRemovedSeconds",
                lambda: bool(self.provider_entry)
                and not (self.b.root / "home" / "secrets" / "providers" / f"{self.provider_entry}.json").exists(),
            ),
            (
                "recipientServiceRemovedSeconds",
                lambda: self._service_row(self.b, "echo-bob") is None,
            ),
            (
                "recipientWithdrawnEventSeconds",
                lambda: bool(self._withdrawn_events()),
            ),
        )
        for label, probe in checks:
            try:
                wait(label, probe, lambda value: value is True, timeout=WAIT_SECONDS)
                timings[label] = elapsed_since(started)
            except AssertionError as error:
                errors.append(str(error))
        timings["withdrawnEvents"] = self._withdrawn_events()
        if errors:
            raise PhaseFailure("withdrawal checks failed", {**timings, "checks": errors})
        return timings

    def _withdrawn_events(self) -> list[dict[str, Any]]:
        return daemon_events(
            self.b, "service.grant.withdrawn", self.direct_grant_id,
            org=ORG, grantor=self.devices["a"].owner,
        )

    def phase_members(self) -> dict[str, Any]:
        """Use Carol's retained manual mapping for the @members positive and revoked controls."""

        granted = self._grant("@members", None, credential=False)
        grant = granted.get("grant", {})
        grant_id = grant.get("grantId")
        if not isinstance(grant_id, str):
            raise ScenarioFailure("members grant returned no id")
        received = wait(
            "Carol receives members grant",
            lambda: self._received(self.c, grant_id),
            lambda value: isinstance(value, dict)
            and value.get("effective") is True
            and value.get("keyStored") is False
            and value.get("entryId") is None,
            timeout=WAIT_SECONDS,
        )
        positive = wait(
            "Carol echo under members grant",
            lambda: probe_echo(self.carol_mapping_port, b"e2e-033-carol-members"),
            lambda value: value == "echo",
            timeout=WAIT_SECONDS,
        )
        revoked = self.a.command("org", "service", "revoke", grant_id, "--org", ORG, "--json")
        if revoked.get("revoked") is not True:
            raise ScenarioFailure("members grant revoke returned false")
        negative = wait(
            "Carol denied after members revoke",
            lambda: probe_echo(self.carol_mapping_port, b"e2e-033-carol-members-revoked"),
            lambda value: value == "closed",
            timeout=WAIT_SECONDS,
        )
        return {
            "grantId": grant_id,
            "carolReceived": self._grant_summary(received),
            "membersProbe": positive,
            "afterRevokeProbe": negative,
        }

    def phase_unexpose(self) -> dict[str, Any]:
        """Create an effective grant, then require unexpose to revoke every grant on the port."""

        if self.backend is None:
            raise ScenarioFailure("echo backend is unavailable")
        active = self._grant("@members", None, credential=False)
        active_grant = active["grant"]
        active_id = active_grant["grantId"]
        if active_grant.get("effective") is not True:
            raise ScenarioFailure("members grant was not effective before unexpose")
        removed = self.a.command("org", "service", "unexpose", str(self.remote_port), "--json")
        if removed.get("port") != self.remote_port:
            raise ScenarioFailure("unexpose returned the wrong port")

        def revoked_grants() -> list[dict[str, Any]]:
            rows = self.a.command(
                "org", "service", "grants", "--org", ORG, "--port", str(self.remote_port),
                "--include-revoked", "--json",
            )["granted"]
            return rows

        listed = wait(
            "all port grants revoked by unexpose", revoked_grants,
            lambda rows: any(row.get("grantId") == active_id for row in rows)
            and all(type(row.get("revokedAtMs")) is int for row in rows),
            timeout=WAIT_SECONDS,
        )
        exposures = self.a.command("org", "service", "exposures", "--json").get("exposures", [])
        if any(row.get("port") == self.remote_port for row in exposures):
            raise ScenarioFailure("unexposed port remains in exposures")
        return {
            "effectiveGrantBeforeUnexpose": active_id,
            "grantCount": len(listed),
            "allRevoked": True,
            "exposureRemoved": True,
        }

    def phase_restart(self) -> dict[str, Any]:
        """Re-expose for a fresh valid grant, restart only Bob, and require idempotent derivation."""

        if self.backend is None:
            raise ScenarioFailure("echo backend is unavailable")
        self.a.command(
            "org", "service", "expose", str(self.remote_port), "--target", self.backend.target,
            "--proxy-protocol", "v2", "--json",
        )
        granted = self._grant(self._device_target("b"), "echo-restart", credential=True)
        grant_id = granted.get("grant", {}).get("grantId")
        if not isinstance(grant_id, str):
            raise ScenarioFailure("restart grant returned no id")
        keyed_before = self._wait_key("restart provider before daemon stop", grant_id)
        entry = keyed_before["entryId"]
        self._connect(self.b, "echo-restart")
        home = self.b.root / "home"
        before = provider_inventory(home, entry)
        identity_before = read_onboarding_identity(home)
        if identity_before[1:] != (self.devices["b"], self.subjects["b"]):
            raise ScenarioFailure("Bob committed identity differs from the logged-in role before restart")
        self.b.stop()
        self.b.wait_stopped()
        self._start_role("b")
        if read_onboarding_identity(home) != identity_before:
            raise ScenarioFailure("Bob committed identity changed across restart")
        wait(
            "Bob sidecar address after restart",
            lambda: TAILCAT["_read_address"](self.b),
            lambda value: isinstance(value, str),
            timeout=TAILCAT["ADDRESS_WAIT_SECONDS"],
        )
        keyed_after = self._wait_key("same provider value after Bob restart", grant_id)
        if keyed_after["entryId"] != entry:
            raise ScenarioFailure("Bob restart changed the public provider entry")
        wait(
            "same derived service after Bob restart",
            lambda: self.b.command("org", "service", "guide", "echo-restart", "--json"),
            lambda value: value.get("entry", {}).get("name") == "echo-restart",
            timeout=WAIT_SECONDS,
        )
        after = provider_inventory(self.b.root / "home", entry)
        if after["selectedCount"] != 1 or len(after["entries"]) != len(before["entries"]):
            raise ScenarioFailure("Bob restart duplicated grant provider entries")
        if [row["digest"] for row in after["entries"]] != [row["digest"] for row in before["entries"]]:
            raise ScenarioFailure("Bob restart changed the re-derived provider records")
        self._connect(self.b, "echo-restart")
        return {
            "grantId": grant_id,
            "providerEntry": entry,
            "receivedGrantBefore": self._grant_summary(keyed_before),
            "receivedGrantAfter": self._grant_summary(keyed_after),
            "before": before,
            "after": after,
            "sameEntryCount": True,
            "sameRecordDigests": True,
            "sameCommittedIdentity": True,
            "onlyBobRestarted": True,
        }

    def run(self, terminal: TextIO) -> None:
        """Record login and execution outcomes for the outer runner."""

        def timeout_handler(_signum: int, _frame: Any) -> None:
            raise ScenarioTimeout()

        try:
            self.login(terminal)
        except ScenarioFailure as error:
            self._record("login", "FAIL", {}, str(error))
            return
        self._record("login", "PASS", {"distinctUsersAndDevices": True}, "staging roles authenticated")

        previous = signal.signal(signal.SIGALRM, timeout_handler)
        try:
            signal.alarm(OVERALL_TIMEOUT_SECONDS)
            self.execute()
        except ScenarioTimeout:
            self._record("deadline", "FAIL", {}, "post-login scenario deadline expired")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def close(self) -> list[str]:
        """Stop owned resources and return the roles whose shutdown is unverified."""

        failed = []
        try:
            if self.held_bob is not None:
                self.held_bob.close()
        finally:
            for role, daemon in reversed(tuple(self.daemons.items())):
                if role not in self.attempted_roles:
                    continue
                try:
                    daemon.stop()
                    daemon.wait_stopped(timeout=30)
                except (Exception, KeyboardInterrupt):
                    failed.append(role)
            if self.backend is not None:
                self.backend.close()
        return failed

    def diagnostics(self) -> dict[str, Any]:
        """Summarize only the selected log events from the disposable roles."""

        return {
            role: {
                "keyUnavailableEvents": len(daemon_events(daemon, "service.grant.key_unavailable")),
                "withdrawnEvents": len(daemon_events(daemon, "service.grant.withdrawn")),
            }
            for role, daemon in self.daemons.items()
        }

    def _grant(self, device: str, name: str | None, *, credential: bool) -> dict[str, Any]:
        args = [
            "org", "service", "grant", str(self.remote_port), "--org", ORG, "--device", device,
        ]
        if name is not None:
            args.extend(["--name", name, "--protocol", "tcp"])
        if credential:
            args.extend(["--credential", "e2e-gateway:API_KEY"])
        args.append("--json")
        result = self.a.command(*args, timeout=45)
        grant = result.get("grant")
        if not isinstance(grant, dict) or not isinstance(grant.get("grantId"), str) or not re.fullmatch(r"sg\.[a-z2-7]{26}", grant["grantId"]):
            raise ScenarioFailure("service grant returned no grant id")
        if any(value in json.dumps(result) for value in self.protected):
            raise ScenarioFailure("service grant returned a protected value")
        return result

    @staticmethod
    def _connect(daemon: ServiceGrantDaemon, name: str) -> int:
        result = daemon.command("org", "service", "connect", name, "--json", timeout=45)
        service = result.get("service")
        port = service.get("localPort") if isinstance(service, dict) else None
        if not isinstance(port, int) or service.get("state") != "listening":
            raise ScenarioFailure(f"{name} did not return a listening mapping")
        return port

    def _device_target(self, role: str) -> str:
        device = self.devices[role]
        return f"{device.owner}/{device.device_id}"

    def _received(self, daemon: ServiceGrantDaemon, grant_id: str) -> dict[str, Any] | None:
        rows = daemon.command("org", "service", "grants", "--org", ORG, "--json").get("received")
        if not isinstance(rows, list):
            raise ScenarioFailure("received grants response did not contain rows")
        origin = (ORG, self.devices["a"].owner, grant_id)
        matched = [row for row in rows if (row.get("org"), row.get("grantor"), row.get("grantId")) == origin]
        if len(matched) > 1:
            raise ValueError("duplicate received rows for the exact grant origin")
        return matched[0] if matched else None

    def _wait_key(self, description: str, grant_id: str) -> dict[str, Any]:
        def matching_key(row: object) -> bool:
            if not isinstance(row, dict) or row.get("effective") is not True or row.get("keyStored") is not True:
                return False
            entry = require_provider_entry_id(row.get("entryId"))
            return provider_matches(self.b.root / "home", entry, self.secret)

        return wait(description, lambda: self._received(self.b, grant_id), matching_key, timeout=WAIT_SECONDS)

    @staticmethod
    def _service_row(daemon: ServiceGrantDaemon, name: str) -> dict[str, Any] | None:
        rows = daemon.command("org", "service", "list", "--json").get("services", [])
        return next((row for row in rows if row.get("name") == name), None)

    @staticmethod
    def _grant_summary(row: dict[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {}
        service = row.get("service")
        if not isinstance(service, dict):
            service = {}
        key_stored = row.get("keyStored") is True
        entry = row.get("entryId")
        validated_entry = require_provider_entry_id(entry) if key_stored or entry is not None else None
        return {
            "grantId": row.get("grantId"),
            "org": ORG,
            "grantorMatchesCommittedRole": True,
            "keyStored": key_stored,
            "entryId": validated_entry if key_stored else None,
            "serviceName": service.get("name") if service.get("name") in ("echo-bob", "echo-restart") else None,
            "remotePort": service.get("port") if type(service.get("port")) is int else None,
            "hasCredential": row.get("hasCredential") is True,
            "effective": row.get("effective") is True,
            "connected": row.get("connected") is True,
        }

    def _key_unavailable_quiescence(self) -> dict[str, Any]:
        initial = self.key_unavailable_at_grant
        if not initial:
            return {"initialEvents": [], "quiescentAfterRosterSeconds": 0, "newEventsAfterAdmission": []}
        baseline = len(daemon_events(self.a, "service.grant.key_unavailable", self.direct_grant_id))
        started = time.monotonic()
        time.sleep(31.0)
        current = daemon_events(self.a, "service.grant.key_unavailable", self.direct_grant_id)
        new = current[baseline:]
        if new or len(current) != baseline:
            raise ScenarioFailure("key_unavailable evidence changed after successful real admission")
        return {
            "initialEvents": initial,
            "quiescentAfterRosterSeconds": elapsed_since(started),
            "newEventsAfterAdmission": new,
            "appendOnlyEventsRemain": len(current),
        }
