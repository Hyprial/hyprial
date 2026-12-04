"""Read-only inventory of isolated routines with a known registration history."""

from contextlib import closing
from pathlib import Path

import pytest
import yaml

from mobe.core.domain.pac.routine.storage.store import RoutineStore
from tests.identity.agents.registry.entity.support import (
    OWNER,
    _close_test_applications as _close_test_applications,
    application,
    enable_routines,
    legacy_home_template,
)


@pytest.mark.parametrize("source", ["legacy agent.create", "routine.set", "routine.add"])
def test_inventory_distinguishes_content_from_registration_history(
    tmp_path: Path, source: str,
) -> None:
    app = application(tmp_path)
    enable_routines(app, tmp_path)
    operator = f"user:{OWNER}"
    agent = app.agents.create("worker")
    name, template = legacy_home_template(agent)
    template_spec = yaml.safe_load(template)
    expected = template_spec.copy()
    if source == "routine.add":
        app.handle("routine.add", {"actor": operator, "yaml": template})
    else:
        assert app._routine_service is not None
        app._routine_service.add(yaml_text=template, owner=operator, enabled=True)
    if source == "routine.set":
        expected["task"] = "Summarize the weekly backlog"
        app.handle(
            "routine.set", {"actor": operator, "name": name, "yaml": yaml.safe_dump(expected)},
        )

    with closing(RoutineStore(tmp_path / "routines.sqlite3")) as store:
        if source == "routine.set":
            store.put_in_flight(
                routine=name, task_uuid="inventory-task", run_id="wf-inventory",
                target=agent.uri, started_at_ms=1,
            )
        before = store.snapshots()
        (listing,) = app.handle("routine.list", {"actor": operator})["routines"]
        status = app.handle("routine.status", {"actor": operator, "name": listing["name"]})
        assert app._routine_service is not None
        exported = app._routine_service.export(name=listing["name"])
        assert store.snapshots() == before

    assert listing["name"] == name
    assert listing["actor"] == status["actor"] == agent.uri
    assert exported["owner"] == operator and exported["enabled"] is True
    stored = yaml.safe_load(exported["yaml"])
    assert stored["version"] == 2 and stored == expected
    assert (stored == template_spec) == (source != "routine.set")
    flights = [{"runId": "wf-inventory", "taskUuid": "inventory-task", "target": agent.uri}]
    assert status["inFlight"] == (flights if source == "routine.set" else [])
