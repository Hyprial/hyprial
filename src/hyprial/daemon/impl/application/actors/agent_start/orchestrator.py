"""Run the create and lifecycle authorities under one daemon request."""

from uuid import uuid4

from hyprial.identity import AgentAlreadyRunning
from hyprial.kernel import DaemonRequestError, ipc_errors

from .rollback import restore_agent, take_snapshots


def start_member(app, agent, launch, create, spec):
    from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY

    if spec.session_ref is not None:
        if agent is None:
            raise DaemonRequestError(
                ipc_errors.AGENT_NOT_FOUND, "Resume requires an existing Agent."
            )
        app._require_resumable_session(spec, spec.session_ref)
        create["includeResumeSnapshot"] = True
    try:
        if spec.session_ref is None:
            created = METHOD_REGISTRY.invoke(app, "agent.create", create)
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
                "Member already running. Use 'hyprial agent tui attach'.",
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
        if snapshots is not None:
            restore_agent(app, snapshots, error, launch["operationId"], spec)
        raise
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
