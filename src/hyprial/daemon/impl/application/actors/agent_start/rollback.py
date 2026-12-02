"""Compensate only the Agent mutation made by this resume attempt."""

from dataclasses import replace

from hyprial.identity import Agent
from hyprial.kernel import DaemonRequestError, ipc_errors


def take_snapshots(created):
    if not isinstance(created.get("resumePreviousSnapshot"), dict):
        raise DaemonRequestError(
            ipc_errors.RESUME_AGENT_RESTORE_FAILED,
            "The existing Agent changed before resume admission.",
        )
    before = Agent.from_json(created["resumePreviousSnapshot"], "before")
    after = Agent.from_json(created["resumeSnapshot"], "after")
    return before, after


def restore_agent(app, snapshots, primary, operation_id, spec):
    before, after = snapshots
    try:
        with app._interactive_route_effect(after.uri):
            journal = app._state_persistence.settled_journal
            if spec.member in (None, spec.name) and "agent.bind" in journal.compensable_forward(operation_id):
                after = replace(
                    after,
                    last_harness=spec.harness,
                    last_session_id=spec.session_ref,
                    preferred_harness=after.preferred_harness or spec.harness,
                )
            if primary.code != ipc_errors.LIFECYCLE_OPERATION_UNSETTLED:
                if app.agents.compare_and_swap(after, before):
                    return
    except Exception:
        pass
    detail = {
        "code": ipc_errors.RESUME_AGENT_RESTORE_FAILED,
        "message": "The Agent could not be restored to its previous snapshot. Inspect the current Agent before retrying.",
    }
    raise DaemonRequestError(
        primary.code, str(primary), {**(primary.data or {}), "restoreError": detail}
    ) from primary
