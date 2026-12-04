"""The startup answer and the periodic load are bounded per grantor, per org and by a deadline.

Decision (service grant recipient side fix, 2026-11-27): a grant scan never
reads without bound. Over a limit or out of time is "unknown", never "no
grant": the startup answer is "do not start" unless another grant already
answers yes, and the periodic path keeps its previous result. Each emits one
fixed diagnostic event, ``service.grant.scan_limited``.

Decision (2026-11-27, revising the first fix): the
document and byte limits apply to each grantor's directory on its own (256
documents, 512 KiB), so one member writing junk documents only makes their
own grants unknown. Such a grantor keeps their previous result and the event
names them; every other grantor of the org is read as usual, new grants and
revocations included. The org keeps a limit on how many grantor directories
it may hold (1024) and its deadline; those two still make the whole org
unknown, and their event names no grantor.

The limits are module constants read at call time, so these tests lower them
instead of writing hundreds of documents (one OrgFS write costs ~35 ms).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mobe.core.runtime.agent.desired_state import DesiredStateStore, ServiceGrantOrigin
from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore
from mobe.core.domain.cells.service_grants import queries
from mobe.core.domain.cells.service_grants.consumer import GrantConsumer, has_effective_grant
from mobe.core.domain.cells.service_grants.consumer import keys as keys_module
from mobe.core.domain.cells.service_grants.consumer import maintenance as maintenance_module
from mobe.core.domain.cells.service_grants.consumer import startup as startup_module
from mobe.identity import org_space_name, read_user_provider_value
from tests.daemon.service_connect.support import FakeController
from tests.daemon.service_grants.consumer.support import KEY_FIELD, ORG, SECRET, as_author, device_row, grantor
from tests.daemon.service_grants.consumer_fixes.support import close, consumer_arguments, manager_for, world_at

SCAN_LIMITED = "service.grant.scan_limited"
PORTS = (8447, 8448, 8449)
CAROL_PORTS = (9447, 9448)


@pytest.fixture
def world(tmp_path: Path, actor_host) -> dict[str, Any]:
    made = world_at(tmp_path, actor_host)
    yield made
    close(made)


def three_grants(world: dict[str, Any]) -> list[str]:
    side = grantor(world, world["clock"], ports=PORTS)
    return [
        side.grant(org=ORG, port=port, device="bob/device-b", name=name)["grant"]["grantId"]
        for port, name in zip(PORTS, ("magpie", "relay", "otter"))
    ]


def carol_grants(world: dict[str, Any], grant_id: str, *, name: str, port: int, revoked: bool = False) -> None:
    """Carol, a second grantor of the org, writes a grant to "@members" by hand."""

    with as_author(world["runtime"], "carol"):
        world["store"].put_service_grant(
            ORG, "carol", grant_id,
            {
                "schemaVersion": 1,
                "grantId": grant_id,
                "service": {"deviceId": "device-c", "port": port, "name": name, "protocol": "tcp", "note": None},
                "recipient": "@members",
                "grantedAtMs": 1,
                "expiresAtMs": None,
                "revokedAtMs": 2 if revoked else None,
                "credential": None,
            },
        )


CAROL_FIRST = "sg.cccccccccccccccccccccccccc"
CAROL_SECOND = "sg.dddddddddddddddddddddddddd"


class Steps:
    """A monotonic clock that stands still for ``still`` readings, then jumps far ahead."""

    def __init__(self, still: int) -> None:
        self.still = still
        self.readings = 0

    def __call__(self) -> float:
        self.readings += 1
        return 0.0 if self.readings <= self.still else 1_000.0


def count_reads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    reads: list[tuple[str, str]] = []
    original = OrgFsDirectoryStore.read_service_grant

    def counting(self: Any, org: str, owner: str, grant_id: str) -> Any:
        reads.append((owner, grant_id))
        return original(self, org, owner, grant_id)

    monkeypatch.setattr(OrgFsDirectoryStore, "read_service_grant", counting)
    return reads


def listed_bytes(world: dict[str, Any], owner: str) -> int:
    facade = world["runtime"].facade
    [space] = [space for space in facade.spaces() if space.name == org_space_name(ORG)]
    return sum(
        node.size or 0
        for node in facade.listdir(space.space_id, f"directory/service-grants/{owner}", recursive=True)
        if node.kind == "doc"
    )


def startup_answer(world: dict[str, Any], **extra: Any) -> bool:
    return has_effective_grant(
        orgfs=world["runtime"].facade,
        home=world["bob_home"],
        owner="bob",
        device_id="device-b",
        now_ms=world["clock"],
        logger=world["events"],
        **extra,
    )


def entry_names(source: GrantConsumer) -> list[str]:
    return sorted(item.name for item in source.entries())


def test_the_limits_are_the_ruled_values() -> None:
    assert queries.MAX_GRANTOR_GRANT_DOCUMENTS == 256
    assert queries.GRANTOR_READ_BYTES_LIMIT == 512 * 1024
    assert queries.MAX_ORG_GRANTORS == 1024


def test_a_scan_within_the_limits_equals_the_default_load(world: dict[str, Any]) -> None:
    three_grants(world)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    store = world["store"]

    scan = queries.scan_org_service_grants(store, ORG, queries.ScanLimits(world["runtime"].facade))

    assert scan.grants == queries.load_org_service_grants(store, ORG)
    assert scan.limited == {}
    assert len(scan.grants) == 4
    assert queries.scan_org_service_grants(
        store, ORG, queries.ScanLimits(world["runtime"].facade), owner="alice"
    ).grants == queries.load_org_service_grants(store, ORG, owner="alice")


@pytest.mark.parametrize("reason", ["documents", "bytes"])
def test_a_grantor_over_a_limit_is_left_unread_and_named_while_the_others_are_read(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    three_grants(world)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    if reason == "documents":
        bound = {"max_documents": 2}
    else:
        assert listed_bytes(world, "carol") < listed_bytes(world, "alice")
        bound = {"max_bytes": listed_bytes(world, "carol")}
    reads = count_reads(monkeypatch)

    scan = queries.scan_org_service_grants(
        world["store"], ORG, queries.ScanLimits(world["runtime"].facade, **bound)
    )

    assert scan.limited == {"alice": reason}
    assert [item.grantor for item in scan.grants] == ["carol"]
    assert reads == [("carol", CAROL_FIRST)]


def test_too_many_grantor_directories_limit_the_whole_org_before_any_read(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    three_grants(world)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    reads = count_reads(monkeypatch)

    with pytest.raises(queries.GrantScanLimited) as limited:
        queries.scan_org_service_grants(
            world["store"], ORG, queries.ScanLimits(world["runtime"].facade, max_grantors=1)
        )

    assert limited.value.reason == "grantors"
    assert reads == []


def test_the_deadline_reaches_the_document_reads(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    three_grants(world)
    reads = count_reads(monkeypatch)
    clock = Steps(still=3)

    with pytest.raises(queries.GrantScanLimited) as limited:
        queries.scan_org_service_grants(
            world["store"], ORG, queries.ScanLimits(world["runtime"].facade, deadline=0.5, clock=clock)
        )

    assert limited.value.reason == "deadline"
    assert 0 < len(reads) < 3


def test_the_default_load_reads_no_clock_and_has_no_limit(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """The exposing side calls the loader without limits; that call keeps today's behaviour."""

    three_grants(world)
    monkeypatch.setattr(queries, "MAX_GRANTOR_GRANT_DOCUMENTS", 1)
    monkeypatch.setattr(queries, "GRANTOR_READ_BYTES_LIMIT", 1)
    monkeypatch.setattr(queries, "MAX_ORG_GRANTORS", 0)

    assert len(queries.load_org_service_grants(world["store"], ORG)) == 3


def test_startup_with_the_only_grantor_over_a_limit_answers_do_not_start_and_names_them(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    three_grants(world)
    assert startup_answer(world) is True
    monkeypatch.setattr(startup_module, "MAX_GRANTOR_GRANT_DOCUMENTS", 2)

    assert startup_answer(world) is False
    assert world["events"].of(SCAN_LIMITED) == [
        {"org": ORG, "phase": "startup", "reason": "documents", "grantor": "alice"}
    ]


def test_startup_still_finds_another_grantors_grant_past_a_limited_one(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    three_grants(world)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    monkeypatch.setattr(startup_module, "MAX_GRANTOR_GRANT_DOCUMENTS", 2)

    assert startup_answer(world) is True


def test_startup_with_too_many_grantors_answers_do_not_start(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    three_grants(world)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    monkeypatch.setattr(startup_module, "MAX_ORG_GRANTORS", 1)

    assert startup_answer(world) is False
    assert world["events"].of(SCAN_LIMITED) == [{"org": ORG, "phase": "startup", "reason": "grantors"}]


def test_startup_out_of_time_inside_one_org_answers_do_not_start(world: dict[str, Any]) -> None:
    """Before the fix the deadline was only read between orgs, so one large org ran unbounded."""

    three_grants(world)

    assert startup_answer(world, monotonic=Steps(still=3)) is False
    assert world["events"].of(SCAN_LIMITED) == [{"org": ORG, "phase": "startup", "reason": "deadline"}]


def test_periodic_a_grantor_over_a_limit_keeps_their_previous_result_and_says_why_once(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    side = grantor(world, world["clock"], ports=PORTS)
    side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")
    source = GrantConsumer(**consumer_arguments(world))
    source.refresh()
    assert entry_names(source) == ["magpie"]

    side.grant(org=ORG, port=PORTS[1], device="bob/device-b", name="relay")
    side.grant(org=ORG, port=PORTS[2], device="bob/device-b", name="otter")
    monkeypatch.setattr(maintenance_module, "MAX_GRANTOR_GRANT_DOCUMENTS", 2)
    for _ in range(3):
        source.refresh()

    assert entry_names(source) == ["magpie"]
    assert world["events"].of(SCAN_LIMITED) == [
        {"org": ORG, "phase": "periodic", "reason": "documents", "grantor": "alice"}
    ]


def test_another_grantors_new_grant_and_revocation_are_seen_while_one_grantor_is_over_a_limit(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ruling's case: alice's junk does not freeze carol's grants."""

    side = grantor(world, world["clock"], ports=PORTS)
    side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    source = GrantConsumer(**consumer_arguments(world))
    source.refresh()
    assert entry_names(source) == ["harbor", "magpie"]

    side.grant(org=ORG, port=PORTS[1], device="bob/device-b", name="relay")
    side.grant(org=ORG, port=PORTS[2], device="bob/device-b", name="otter")
    monkeypatch.setattr(maintenance_module, "MAX_GRANTOR_GRANT_DOCUMENTS", 2)
    source.refresh()
    assert entry_names(source) == ["harbor", "magpie"]

    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0], revoked=True)
    carol_grants(world, CAROL_SECOND, name="lantern", port=CAROL_PORTS[1])
    source.refresh()

    assert entry_names(source) == ["lantern", "magpie"]
    assert world["events"].of(SCAN_LIMITED) == [
        {"org": ORG, "phase": "periodic", "reason": "documents", "grantor": "alice"}
    ]


def test_a_limited_grantor_with_no_earlier_answer_derives_nothing_and_keeps_their_key(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a restart there is no previous result; "unknown" must still not withdraw the Key."""

    grant_id = grantor(world, world["clock"]).grant(
        org=ORG, port=PORTS[0], device="bob/device-b", name="magpie",
        credential={"entryId": "gateway", "fieldName": "API_KEY"},
    )["grant"]["grantId"]
    entry_id = keys_module.entry_id_for_grant(ORG, "alice", grant_id)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    GrantConsumer(**consumer_arguments(world)).refresh()
    assert read_user_provider_value(world["bob_home"], entry_id, KEY_FIELD) == SECRET

    assert listed_bytes(world, "carol") < listed_bytes(world, "alice")
    monkeypatch.setattr(maintenance_module, "GRANTOR_READ_BYTES_LIMIT", listed_bytes(world, "carol"))
    restarted = GrantConsumer(**consumer_arguments(world))
    restarted.refresh()

    assert entry_names(restarted) == ["harbor"]
    assert read_user_provider_value(world["bob_home"], entry_id, KEY_FIELD) == SECRET
    assert restarted.owns_entry(entry_id)
    assert world["events"].of(SCAN_LIMITED) == [
        {"org": ORG, "phase": "periodic", "reason": "bytes", "grantor": "alice"}
    ]


def test_cold_limited_grantor_preserves_its_connection_intent_until_confirmed_revoked(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, record_property,
) -> None:
    state_path = world["bob_state"] / "desired.json"
    world["state"] = DesiredStateStore(state_path)
    side = grantor(world, world["clock"], ports=PORTS)
    first_id = side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")["grant"]["grantId"]
    extra_id = side.grant(org=ORG, port=PORTS[1], device="bob/device-b", name="relay")["grant"]["grantId"]
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    source = GrantConsumer(**consumer_arguments(world))
    manager = manager_for(world, source)
    for name, port in (("magpie", 18080), ("harbor", 18081)):
        world["controller"].assigned_port = port
        row = manager.handle("service.connect", {"name": name})["service"]
        assert row["localPort"] == port

    def sqlite_intents():
        with world["state"].state_db.read() as db:
            rows = db.execute(
                "SELECT c.name, c.local_port, o.grant_origin_json FROM service_connections c "
                "LEFT JOIN service_connection_origins o ON c.name = o.name ORDER BY c.name"
            ).fetchall()
        return {name: [port, json.loads(origin) if origin is not None else None] for name, port, origin in rows}

    kept = {"magpie": [18080, ServiceGrantOrigin(ORG, "alice", first_id).to_json()]}
    other = {"harbor": [18081, ServiceGrantOrigin(ORG, "carol", CAROL_FIRST).to_json()]}
    assert sqlite_intents() == kept | other
    assert manager.close(2.0)
    monkeypatch.setattr(maintenance_module, "MAX_GRANTOR_GRANT_DOCUMENTS", 1)
    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0], revoked=True)

    world["state"] = DesiredStateStore(state_path)
    controller = world["controller"] = FakeController(assigned_port=18082)
    source = GrantConsumer(**consumer_arguments(world))
    manager = manager_for(world, source)
    assert sqlite_intents() == kept | other
    assert source.entries() == () and controller.services == {}
    reads = count_reads(monkeypatch)

    def reconcile(phase):
        reads.clear()
        controller.calls.clear()
        manager.reconcile()
        observed = {
            "phase": phase, "intents": sqlite_intents(), "entries": entry_names(source),
            "mappings": {name: value["localPort"] for name, value in controller.services.items()},
            "calls": [[op, value[0], value[-1]] if isinstance(value, tuple) else [op, value]
                      for op, value in controller.calls],
            "grantReads": list(reads),
        }
        record_property("scan_unknown_intent_observation", json.dumps(observed, sort_keys=True))
        return observed

    limited = reconcile("cold-limited")
    stable = reconcile("unchanged-limited")
    assert world["store"].remove_service_grant(ORG, "alice", extra_id)
    restored = reconcile("readable")
    assert side.revoke(org=ORG, grant_id=first_id)["revoked"] is True
    ended = reconcile("confirmed-revoked")

    assert limited["grantReads"] == [("carol", CAROL_FIRST)]
    assert world["events"].of(SCAN_LIMITED) == [
        {"org": ORG, "phase": "periodic", "reason": "documents", "grantor": "alice"}
    ]
    assert limited["entries"] == stable["entries"] == []
    assert limited["mappings"] == stable["mappings"] == {}
    assert limited["calls"] == [["unmap", "harbor"]]
    assert stable["grantReads"] == stable["calls"] == []
    assert limited["intents"] == stable["intents"] == restored["intents"] == kept
    assert restored["entries"] == ["magpie"]
    assert restored["mappings"] == {"magpie": 18080}
    assert restored["calls"] == [["map", "magpie", 18080]]
    assert ended["grantReads"] == [("alice", first_id), ("carol", CAROL_FIRST)]
    assert ended["intents"] == ended["mappings"] == {}
    assert ended["entries"] == []
    assert ended["calls"] == [["unmap", "magpie"]]


def test_periodic_with_too_many_grantors_keeps_the_previous_result(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    side = grantor(world, world["clock"], ports=PORTS)
    side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")
    source = GrantConsumer(**consumer_arguments(world))
    source.refresh()

    carol_grants(world, CAROL_FIRST, name="harbor", port=CAROL_PORTS[0])
    monkeypatch.setattr(maintenance_module, "MAX_ORG_GRANTORS", 1)
    for _ in range(2):
        source.refresh()

    assert entry_names(source) == ["magpie"]
    assert world["events"].of(SCAN_LIMITED) == [{"org": ORG, "phase": "periodic", "reason": "grantors"}]


def test_periodic_out_of_time_keeps_the_previous_result(world: dict[str, Any]) -> None:
    side = grantor(world, world["clock"], ports=PORTS)
    side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")
    clock = Steps(still=10_000)
    source = GrantConsumer(**consumer_arguments(world), monotonic=clock)
    source.refresh()

    side.grant(org=ORG, port=PORTS[1], device="bob/device-b", name="relay")
    clock.still = clock.readings + 2
    source.refresh()

    assert entry_names(source) == ["magpie"]
    assert world["events"].of(SCAN_LIMITED) == [{"org": ORG, "phase": "periodic", "reason": "deadline"}]


@pytest.mark.parametrize("reason", ["grantors", "deadline"])
def test_cold_limited_org_preserves_intent_while_readable_org_settles(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, record_property, reason: str,
) -> None:
    state_path = world["bob_state"] / "desired.json"
    world["state"] = DesiredStateStore(state_path)
    side = grantor(world, world["clock"], ports=PORTS)
    kept_id = side.grant(org=ORG, port=PORTS[0], device="bob/device-b", name="magpie")["grant"]["grantId"]
    carol_grants(world, CAROL_FIRST, name="relay", port=CAROL_PORTS[0])
    readable_org = "group-readable"
    facade = world["runtime"].facade
    space = facade.create_space(readable_org)
    facade.invite(space.space_id, "user:bob", "rw")
    world["store"].ensure_org_directory_roots(readable_org)
    world["store"].put_device(readable_org, device_row("device-a", "alice"))
    revoked_id = side.grant(org=readable_org, port=PORTS[1], device="@members", name="harbor")["grant"]["grantId"]

    manager = manager_for(world, GrantConsumer(**consumer_arguments(world)))
    for name, port in (("magpie", 18080), ("harbor", 18081)):
        world["controller"].assigned_port = port
        assert manager.handle("service.connect", {"name": name})["service"]["localPort"] == port

    def persisted():
        return {intent.name: intent.to_json() for intent in world["state"].load().service_connections}

    kept = {"magpie": {
        "name": "magpie", "localPort": 18080, "grantOrigin": ServiceGrantOrigin(ORG, "alice", kept_id).to_json(),
    }}
    other = {"harbor": {
        "name": "harbor", "localPort": 18081,
        "grantOrigin": ServiceGrantOrigin(readable_org, "alice", revoked_id).to_json(),
    }}
    assert persisted() == kept | other
    assert manager.close(2.0)
    assert side.revoke(org=readable_org, grant_id=revoked_id)["revoked"] is True

    if reason == "grantors":
        monkeypatch.setattr(maintenance_module, "MAX_ORG_GRANTORS", 1)
    spend_budget = reason == "deadline"
    budget_clock = 0.0
    reads = []
    original_read = OrgFsDirectoryStore.read_service_grant

    def read_grant(store, org, owner, grant_id):
        nonlocal budget_clock
        result = original_read(store, org, owner, grant_id)
        reads.append((org, owner, grant_id))
        if spend_budget and (org, owner, grant_id) == (ORG, "alice", kept_id):
            budget_clock += maintenance_module.PERIODIC_BUDGET_SECONDS + 1
        return result

    monkeypatch.setattr(OrgFsDirectoryStore, "read_service_grant", read_grant)
    world["state"] = DesiredStateStore(state_path)
    controller = world["controller"] = FakeController(assigned_port=18082)
    source = GrantConsumer(**consumer_arguments(world), monotonic=lambda: budget_clock)
    manager = manager_for(world, source)
    assert persisted() == kept | other
    assert source.entries() == () and controller.services == {}

    def reconcile(phase):
        reads.clear()
        controller.calls.clear()
        manager.reconcile()
        observed = {
            "phase": phase, "reason": reason, "intents": persisted(), "entries": entry_names(source),
            "mappings": {name: value["localPort"] for name, value in controller.services.items()},
            "calls": [[op, value[0], value[-1]] if isinstance(value, tuple) else [op, value]
                      for op, value in controller.calls],
            "grantReads": list(reads),
        }
        record_property("org_scan_unknown_intent_observation", json.dumps(observed, sort_keys=True))
        return observed

    limited = reconcile("cold-limited")
    stable = reconcile("unchanged-limited")
    spend_budget = False
    with as_author(world["runtime"], "carol"):
        assert world["store"].remove_service_grant(ORG, "carol", CAROL_FIRST)
    restored = reconcile("readable")
    assert side.revoke(org=ORG, grant_id=kept_id)["revoked"] is True
    ended = reconcile("confirmed-revoked")

    kept_read = (ORG, "alice", kept_id)
    other_read = (readable_org, "alice", revoked_id)
    assert limited["grantReads"] == ([kept_read, other_read] if reason == "deadline" else [other_read])
    assert world["events"].of(SCAN_LIMITED) == [{"org": ORG, "phase": "periodic", "reason": reason}]
    assert limited["intents"] == stable["intents"] == restored["intents"] == kept
    assert limited["entries"] == stable["entries"] == ended["entries"] == []
    assert limited["mappings"] == stable["mappings"] == ended["mappings"] == {}
    assert limited["calls"] == [["unmap", "harbor"]]
    assert stable["grantReads"] == stable["calls"] == []
    assert restored["grantReads"] == ended["grantReads"] == [kept_read]
    assert restored["entries"] == ["magpie"]
    assert restored["mappings"] == {"magpie": 18080}
    assert restored["calls"] == [["map", "magpie", 18080]]
    assert ended["intents"] == {}
    assert ended["calls"] == [["unmap", "magpie"]]
