"""RD08 replay on private SQLite copies with a stopped scheduler and a single writer."""

from contextlib import closing
from pathlib import Path
import json
import sqlite3

import pytest
import yaml

from mobe.core.domain.pac.routine.storage.store import RoutineCycleRow, RoutineStore
from mobe.kernel import PortAdmission
from tests.identity.agents.registry.entity.support import (
    _close_test_applications as _close_test_applications,
    application,
    enable_routine_coordinator,
    enable_routines,
    legacy_home_template,
)


def _backup(source: Path, destination: Path) -> None:
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader,
        closing(sqlite3.connect(destination)) as writer,
    ):
        reader.backup(writer)


def _inventory(store, journal, agent, name):
    row = store.get_routine(name)
    operation = f"agent-default-routine:{agent.entity_token}"
    receipt = journal.execute(
        "SELECT payload_json FROM routine_coordinator_operations "
        "WHERE operation_id=? AND name=? AND kind='add' AND state='completed'",
        (operation, name),
    ).fetchone()
    if not receipt or row is None:
        return "unconfirmed"
    original = json.loads(receipt[0])
    if (
        original["registrationId"] != row.registration_id
        or original.get("agentCompensation") != {
            "actor": agent.actor, "expectedEntityToken": agent.entity_token,
            "settlementId": f"agent-default-compensation:{agent.entity_token}",
        }
        or yaml.safe_load(original["yaml"])["actor"] != agent.uri
    ):
        return "unconfirmed"
    if original["yaml"] != row.yaml_text or original["owner"] != row.owner:
        return "changed"
    if store.has_in_flight(name) or store.cycle_for_routine(name) is not None:
        return "pending"
    if row.quarantine_reason:
        return "quarantined"
    return "eligible" if row.enabled else "paused"


@pytest.fixture
def retirement_copy(tmp_path, request):
    """Create the old producer's journal and registry, then work on their backups."""
    source_dir = tmp_path / "source"
    source = application(source_dir)
    enable_routines(source, source_dir)
    enable_routine_coordinator(source, source_dir)
    agent = source.agents.create("worker")
    name, text = legacy_home_template(agent)
    owner = f"user:{agent.owner}"
    operation = f"agent-default-routine:{agent.entity_token}"
    if request.param == "unjournaled":
        source._routine_service.add(yaml_text=text, owner=owner, enabled=True)
    elif request.param == "manual":
        source.handle("routine.add", {"yaml": text, "actor": owner, "operationId": "manual-add"})
    else:
        result = source._routine_coordinator.begin_add(
            operation_id=operation, name=name, yaml_text=text, owner=owner, produces=None,
            agent_compensation={
                "actor": agent.actor, "expected_entity_token": agent.entity_token,
                "settlement_id": f"agent-default-compensation:{agent.entity_token}",
            },
        )
        assert result == PortAdmission.ACCEPTED
        source._routine_coordinator.wait(operation, timeout=5)
    if request.param == "already paused":
        source._routine_service.pause(name=name)
    baseline = source._routine_service.export(name=name)
    source_db = source_dir / "routines.sqlite3"
    with closing(RoutineStore(source_db)) as source_store:
        before = source_store.snapshots()
        archive = tmp_path / "backup"
        archive.mkdir(mode=0o700)
        _backup(source_db, archive / source_db.name)
        journal_path = archive / "routine-coordinator.sqlite3"
        _backup(source_dir / journal_path.name, journal_path)
        replica = tmp_path / "rehearsal"
        app = application(replica)
        _backup(archive / source_db.name, replica / source_db.name)
        enable_routines(app, replica)
        with (
            closing(RoutineStore(replica / source_db.name)) as store,
            closing(sqlite3.connect(journal_path.as_uri() + "?mode=ro", uri=True)) as journal,
        ):
            assert app._routine_service.export(name=name) == baseline
            yield app._routine_service, store, journal, agent, name
        assert source_store.snapshots() == before
        with closing(sqlite3.connect((archive / source_db.name).as_uri() + "?mode=ro", uri=True)) as saved:
            assert saved.execute(
                "SELECT name, owner, yaml_text, enabled, registration_id, version FROM routines"
            ).fetchall() == [(name, baseline["owner"], baseline["yaml"], baseline["enabled"],
                              before[0].routine.registration_id, before[0].routine.version)]


def _pause_receipt(row):
    return {"name": row.name, "registrationId": row.registration_id, "version": row.version}


def _recheck_and_pause(service, store, journal, agent, name):
    if _inventory(store, journal, agent, name) == "eligible":
        service.pause(name=name)
        return _pause_receipt(store.get_routine(name))
    return None


def _restore(service, store, journal, agent, name, receipt):
    if not receipt or _inventory(store, journal, agent, name) != "paused":
        return
    if _pause_receipt(store.get_routine(name)) == receipt:
        service.resume(name=name)


@pytest.mark.parametrize(("retirement_copy", "expected"), [
    ("automatic", "eligible"), ("manual", "unconfirmed"),
    ("unjournaled", "unconfirmed"), ("already paused", "paused"),
], indirect=["retirement_copy"])
def test_backup_pause_and_restore_are_repeatable(retirement_copy, expected, tmp_path):
    service, store, journal, agent, name = retirement_copy
    original = service.export(name=name)
    before = store.snapshots()
    for _ in range(2):
        assert _inventory(store, journal, agent, name) == expected
    assert store.snapshots() == before
    paused = _recheck_and_pause(*retirement_copy)
    again = store.snapshots()
    assert _recheck_and_pause(*retirement_copy) is None
    assert store.snapshots() == again
    if expected == "eligible":
        assert paused == _pause_receipt(store.get_routine(name))
        assert service.export(name=name) == {**original, "enabled": False}
    else:
        assert paused is None and again == before
    receipt = tmp_path / "pause-result.json"
    receipt.write_text(json.dumps(paused))
    _restore(*retirement_copy, json.loads(receipt.read_text()))
    recovered = store.snapshots()
    assert service.export(name=name) == original
    assert recovered[0].routine.registration_id == before[0].routine.registration_id
    _restore(*retirement_copy, paused)
    assert store.snapshots() == recovered


@pytest.mark.parametrize("retirement_copy", ["automatic"], indirect=True)
@pytest.mark.parametrize("stage", ["before pause", "before restore"])
@pytest.mark.parametrize("change,decision", [
    ("rewrite", "changed"), ("dispatch", "pending"), ("cycle", "pending"),
    ("reregister", "unconfirmed"),
])
def test_recheck_preserves_intervening_change(retirement_copy, stage, change, decision):
    service, store, journal, agent, name = retirement_copy
    assert _inventory(store, journal, agent, name) == "eligible"
    paused = _recheck_and_pause(*retirement_copy) if stage == "before restore" else None
    row = store.get_routine(name)
    if change == "rewrite":
        spec = yaml.safe_load(row.yaml_text)
        spec["task"] = "Prepare the weekly report"
        service.set(name=name, yaml_text=yaml.safe_dump(spec))
    elif change == "dispatch":
        store.put_in_flight(routine=name, task_uuid="task", run_id="wf-live", target=agent.uri, started_at_ms=1)
    elif change == "cycle":
        store.apply(cycle=RoutineCycleRow("unsettled", name, 1, row.version, pending_status=1))
    else:
        service.remove(name=name)
        service.add(yaml_text=row.yaml_text, owner=row.owner, enabled=row.enabled)
    before = store.snapshots(), store.cycle_for_routine(name)
    assert _inventory(store, journal, agent, name) == decision
    assert _recheck_and_pause(*retirement_copy) is None
    _restore(*retirement_copy, paused)
    assert (store.snapshots(), store.cycle_for_routine(name)) == before


@pytest.mark.parametrize("retirement_copy", ["automatic"], indirect=True)
def test_restore_preserves_a_subsequent_operator_pause(retirement_copy):
    service, store, _, _, name = retirement_copy
    receipt = _recheck_and_pause(*retirement_copy)
    service.resume(name=name)
    service.pause(name=name)
    before = store.snapshots()
    assert receipt["version"] != before[0].routine.version
    _restore(*retirement_copy, receipt)
    assert store.snapshots() == before and not before[0].routine.enabled
