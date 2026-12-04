"""Run the create and lifecycle authorities under one daemon request.

Decision record (S4 unified start, 2026-12-02; A8 merge 2026-12-03)
- One request runs the registered ``agent.create`` authority and the lifecycle
  launch under a per-member gate, so two starts of the same member cannot
  interleave their create and launch.
- A resume compensates only the Agent mutation it made itself: on a refusal
  from the lifecycle funnel the Agent is restored from the snapshot the create
  returned before the refusal propagates.
- A8 (2026-12-03): the lifecycle result carries a bare neutral code, so a
  harness-related refusal from the funnel leaves through ``_with_harness``
  here.  The wrapper is the package's own (it is defined next to the other
  exit, the explicit Pi approval refusal); the import is local because the
  package imports this module.
- The wrapping precedes the rollback on purpose.  A rollback that fails
  raises its own error from the one it was handed, so an unwrapped refusal
  would reach the caller without ``data.harness`` exactly when the Agent
  could not be restored (merge review, 2026-12-03; locked by
  ``neutral_codes/test_start_failure_harness_rollback.py``).
"""

from threading import Lock
from uuid import uuid4
from weakref import WeakValueDictionary

from mobe.core.runtime.agent import (
    HarnessMemberOwnerConflict,
    check_harness_member_owner,
)
from mobe.identity import AgentAlreadyRunning
from mobe.kernel import DaemonRequestError, MemberLaunchKey, ipc_errors

from .rollback import restore_agent, take_snapshots


_member_gate_lock = Lock()
_member_gates = WeakValueDictionary()


def start_member(app, agent, launch, create, spec, *, retained, exclude_stored_pi_approval):
    key = MemberLaunchKey(spec.member or spec.name, spec.harness)
    with _member_gate_lock:
        gate = _member_gates.get((app, key))
        if gate is None:
            gate = Lock()
            _member_gates[(app, key)] = gate
    with gate:
        try:
            check_harness_member_owner(app.desired_state.load(), key, spec.name)
        except HarnessMemberOwnerConflict as error:
            raise DaemonRequestError(AgentAlreadyRunning.code, str(error)) from error
        return _start_claimed_member(app, agent, launch, create, spec,
                                     retained=retained, exclude_stored_pi_approval=exclude_stored_pi_approval)


def _start_claimed_member(app, agent, launch, create, spec, *, retained, exclude_stored_pi_approval):
    from mobe.core.edge.api import invoke_registered_request
    from . import _with_harness

    if spec.session_ref is not None:
        if agent is None:
            raise DaemonRequestError(
                ipc_errors.AGENT_NOT_FOUND, "Resume requires an existing Agent."
            )
        app._require_resumable_session(spec, spec.session_ref)
        create["includeResumeSnapshot"] = True
    try:
        if spec.session_ref is None:
            created = invoke_registered_request(app, "agent.create", create)
        else:
            created = app._handle_agent(
                "agent.create", create, resume_token=agent.entity_token
            )
    except DaemonRequestError as error:
        if (
            error.code == AgentAlreadyRunning.code
            and (error.data or {}).get("existing", {}).get("runtime") == "interactive"
        ):
            raise DaemonRequestError(
                error.code,
                "Member already running. Use 'mobe agent tui attach'.",
                error.data,
            ) from error
        raise
    snapshots = take_snapshots(created) if spec.session_ref is not None else None
    if snapshots is not None:
        launch["operationId"] = f"lifecycle-start:{uuid4().hex}"
    try:
        fence = (
            {"expected_entity_token": agent.entity_token}
            if snapshots is not None
            else {}
        )
        if retained is not None:
            fence["retained_stopped_launch"] = retained
        if exclude_stored_pi_approval:
            fence["exclude_stored_pi_approval"] = True
        started = app._ipc_lifecycle_start("lifecycle.start", launch, **fence)
        if (
            spec.session_ref is not None
            and started.get("sessionRef") != spec.session_ref
        ):
            raise DaemonRequestError(
                ipc_errors.STRICT_RESUME_FAILED,
                "The worker did not establish the requested session.",
                {
                    "harness": spec.harness,
                    "name": spec.name,
                    "sessionRef": spec.session_ref,
                    "established": started.get("sessionRef"),
                },
            )
    except DaemonRequestError as error:
        updated = _with_harness(error, spec.harness)
        if snapshots is not None:
            restore_agent(app, snapshots, updated, launch["operationId"], spec)
        if updated is error:
            raise
        raise updated from error
    if spec.harness == "claude" and not spec.headless:
        from mobe.core.app.terminals.members import started_member_refs

        started = {**started, **started_member_refs(app, spec)}
    warnings = [
        item for item in started.get("warnings", ()) if isinstance(item, str) and item
    ]
    return {
        "ok": True,
        "accepted": True,
        "running": started.get("readiness") != "unconfirmed",
        **({"warnings": warnings} if warnings else {}),
        **({"mode": "interactive"} if not spec.headless else {}),
        **{
            key: started[key]
            for key in ("sessionRef", "harnessHandover", "terminal")
            if key in started
        },
    }
