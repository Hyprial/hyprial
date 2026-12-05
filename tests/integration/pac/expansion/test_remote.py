"""Remote expansion custody binds text, digest, attempt, and frame size."""

import json
from pathlib import Path
import sqlite3
from types import MethodType

import pytest
import yaml

from mobe.core.domain.messaging.dispatch.remote.expansion import (
    enqueue_outcome_row,
    expansion_outcome_fields,
    validate_expansion_outcome,
)
from mobe.core.domain.pac.graphs.authority import PacGraphAuthority
from mobe.core.domain.pac.graphs.reactor import NullSender
from mobe.core.domain.pac.storage.store import PacGraphStore
from mobe.identity import PAC_EXPANSION_INVALID, PacError
from mobe.kernel import DaemonRequestError

from .support import assert_expansion_unpublished, child_document
from .support import policy_home, repository


def test_remote_expansion_round_trip_and_digest_mismatch_refusal():
    raw = child_document(1)
    fields = expansion_outcome_fields(raw, attempt_no=3)
    assert fields["expansion"] == raw
    assert fields["attemptNo"] == 3
    assert validate_expansion_outcome(fields) == raw

    with pytest.raises(PacError) as caught:
        validate_expansion_outcome({**fields, "expansionDigest": "0" * 64})
    assert caught.value.code == PAC_EXPANSION_INVALID
    assert caught.value.data == {"field": "expansionDigest", "reason": "transport-size"}


def test_remote_expansion_rejects_invalid_attempt_and_oversize_text():
    with pytest.raises(PacError):
        expansion_outcome_fields(child_document(1), attempt_no=-1)
    with pytest.raises(PacError):
        expansion_outcome_fields("x" * 65_537, attempt_no=0)


def test_only_definitive_invalid_result_allows_corrected_attempt():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE remote_workflow_outbox (request_id TEXT PRIMARY KEY,"
        "action TEXT,reason_ref TEXT,result_json TEXT,attempted_at INTEGER,"
        "output_text TEXT,expansion_text TEXT,expansion_digest TEXT,"
        "attempt_no INTEGER NOT NULL DEFAULT 0)"
    )
    first = expansion_outcome_fields(child_document(1), attempt_no=0)
    enqueue_outcome_row(
        db,
        request_id="request-1",
        action="complete",
        reason="evidence:first",
        output_text=None,
        expansion_text=first["expansion"],
        expansion_digest_value=first["expansionDigest"],
    )
    db.execute(
        "UPDATE remote_workflow_outbox SET result_json=? WHERE request_id=?",
        (
            json.dumps(
                {
                    "returnState": "rejected",
                    "error": {"code": PAC_EXPANSION_INVALID},
                }
            ),
            "request-1",
        ),
    )
    corrected = child_document(1).replace("do work 1", "corrected work")
    corrected_fields = expansion_outcome_fields(corrected, attempt_no=1)
    enqueue_outcome_row(
        db,
        request_id="request-1",
        action="complete",
        reason="evidence:corrected",
        output_text=None,
        expansion_text=corrected,
        expansion_digest_value=corrected_fields["expansionDigest"],
    )
    row = db.execute("SELECT * FROM remote_workflow_outbox").fetchone()
    assert row["attempt_no"] == 1
    assert row["result_json"] is None
    assert row["expansion_digest"] == corrected_fields["expansionDigest"]

    db.execute(
        "UPDATE remote_workflow_outbox SET result_json=?",
        (json.dumps({"returnState": "accepted"}),),
    )
    with pytest.raises(PacError, match="queued or accepted"):
        enqueue_outcome_row(
            db,
            request_id="request-1",
            action="complete",
            reason="evidence:third",
            output_text=None,
            expansion_text=child_document(1).replace("do work 1", "third"),
            expansion_digest_value="f" * 64,
        )
    db.close()


@pytest.mark.parametrize("use_authority", [False, True])
@pytest.mark.parametrize("method", ["expansion_preview", "outcome"])
@pytest.mark.parametrize("selection", [{"tier": "fast"}, {
    "harness": "codex", "provider": "openai", "model": "gpt-5.6-luna",
}], ids=["tier", "explicit"])
def test_two_daemon_remote_expansion_is_preflighted_on_origin(
    tmp_path, actor_host, use_authority, method, selection
):
    from tests.daemon.pac.workflows.delivery.test_pac_remote_workflow import (
        Mesh,
        application,
    )
    from mobe.core.app.application.workflows import _WorkflowSurfaceMixin
    from mobe.core.domain.pac.contracts.expansion import (
        load_expansion_policy,
        validate_parent,
    )

    caller = "agent:test:executor:borrowed"
    mesh = Mesh()
    origin = application(tmp_path, "origin", mesh, actor_host)
    executor = application(tmp_path, "executor", mesh, actor_host)
    repo, _base = repository(tmp_path)
    home, _work_root = policy_home(tmp_path, repo)
    origin.mobe_home = home
    executor.mobe_home = tmp_path / "executor-home"
    origin._workflow_admit = MethodType(lambda _self, spec, _sender: spec, origin)
    origin._workflow_expansion_launch_error = _WorkflowSurfaceMixin._workflow_expansion_launch_error
    exact_selections = []

    def select_origin_tiers():
        exact_selections.append("origin")
        return _WorkflowSurfaceMixin._workflow_tier_launches()

    origin._workflow_tier_launches = select_origin_tiers
    executor._workflow_tier_launches = lambda: pytest.fail("executor chose the origin launch")
    executor._remote_workflow = executor.remote
    executor._workflow_caller = lambda _params: caller

    def admit(spec, _sender):
        validated = validate_parent(spec, policy=load_expansion_policy(home))
        for node in validated.nodes:
            if node.owner and origin.remote.remote(node.owner):
                origin.remote.admit(node)
        return validated

    origin._workflow_service.admit = admit
    authority = PacGraphAuthority(origin.remote.database, NullSender()) if use_authority else None
    origin._pac_graph_authority = origin.remote.graph_authority = authority
    try:
        graph_id = origin._workflow_service.start(
            yaml_text=yaml.safe_dump(
                {
                    "version": 2,
                    "name": "remote-expand",
                    "nodes": [
                        {
                            "id": "planner",
                            "owner": caller,
                            "role": "plan",
                            "expands": "slot",
                            "task": "plan",
                        },
                        {
                            "id": "slot",
                            "kind": "expansion",
                            "after": ["planner"],
                            "timeout": "5m",
                            "limits": {
                                "maxNodes": 1,
                                "worktree": {"repo": str(repo), "base": "HEAD"},
                            },
                        },
                    ],
                }
            ),
            sender="user:test",
        )["graphId"]
        origin._workflow_service._tick()
        grant = executor.remote._lookup(graph_id=graph_id, actor=caller)
        assert grant["features"] == ["pac-expansion-v1"]
        request_id = grant["requestId"]
        completion = {
            "graphId": graph_id,
            "nodeId": "planner",
            "requestId": request_id,
            "reasonRef": "evidence:remote-expansion",
        }
        invalid = child_document(1, launch={
            "harness": "codex", "provider": "other", "model": "gpt-5.6-luna",
        })
        if method == "expansion_preview":
            with pytest.raises(PacError) as error:
                _WorkflowSurfaceMixin._ipc_workflow_expansion_plan(executor, {
                    "graphId": graph_id, "nodeId": "slot", "yaml": invalid,
                })
            assert error.value.data == {"field": "nodes[0].launch", "reason": "syntax"}
        else:
            with pytest.raises(DaemonRequestError) as error:
                _WorkflowSurfaceMixin._ipc_workflow_complete_or_fail(
                    executor, "workflow.complete", {**completion, "expansion": invalid}
                )
            assert error.value.data is None
        assert error.value.code == PAC_EXPANSION_INVALID
        assert str(error.value) == "nodes[0].launch: codex supports model providers 'openai', 'deepseek' and 'mobe'"
        assert_expansion_unpublished(origin.remote.database, graph_id, request_id)
        assert origin.remote.current(grant)["current"]
        if method == "outcome":
            read = PacGraphStore(executor.remote.database, read_only=True)
            try:
                row = read._db.execute(
                    "SELECT result_json FROM remote_workflow_outbox WHERE request_id=?", (request_id,)
                ).fetchone()
                assert json.loads(row["result_json"]) == {
                    "requestId": request_id,
                    "ok": False,
                    "returnState": "rejected",
                    "error": {"code": PAC_EXPANSION_INVALID, "message": str(error.value)},
                }
            finally:
                read.close()
        valid = child_document(1, launch=selection)
        result = _WorkflowSurfaceMixin._ipc_workflow_complete_or_fail(
            executor, "workflow.complete", {**completion, "expansion": valid}
        )
        assert result["returnState"] == "accepted"
        parent = origin._workflow_service.status(run_id=graph_id)
        placeholder = next(node for node in parent["nodes"] if node["nodeId"] == "slot")
        child_id = placeholder["childGraphId"]
        assert child_id.startswith("wf-")
        assert exact_selections == ["origin", "origin"]
        read = PacGraphStore(origin.remote.database, read_only=True)
        try:
            row = read._db.execute(
                "SELECT specification_ref FROM workflow_graphs WHERE graph_id=?", (child_id,)
            ).fetchone()
            launch = json.loads(Path(row["specification_ref"]).read_text())["nodes"][0]["launch"]
            assert {key: launch[key] for key in ("harness", "provider", "model")} == {
                "harness": "codex", "provider": selection.get("provider"), "model": "gpt-5.6-luna",
            }
            assert ("tier" in launch) == ("tier" in selection)
            assert launch.get("tier") == selection.get("tier")
        finally:
            read.close()
    finally:
        for app in (origin, executor):
            app.remote.close()
            app._workflow_service.close()
        if authority is not None:
            authority.close()
