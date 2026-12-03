"""A8 holds when a resume's rollback fails: the neutral code still carries its harness.

Decision record (A8 contract surface zeroing, 2026-12-03; S4 merge review 2026-12-03)
- A start-with-resume that the lifecycle funnel refuses first restores the
  Agent from the snapshot the create returned.  When a concurrent write makes
  that restoration fail, the caller receives the original code with
  ``restoreError`` added (``rollback.restore_agent``).
- The independent review of the S4 merge found that this second raise
  replaced the wrapped error with the bare one, so a neutral harness code
  arrived without ``data.harness`` whenever the rollback failed.
- This file locks both neutral codes on that path: the code, ``harness``, the
  ``lastError`` of the refusal and ``restoreError.code`` are all present at
  the application's ``handle`` boundary.  A neutral code names no harness, so
  one harness serves both; Pi is used because its resume precondition is a
  transcript file the test can write.
- The neutral codes are written as literals for the reason given in
  ``test_start_failure_harness.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hyprial.kernel import DaemonRequestError

NEUTRAL_CREDENTIAL_MISSING = "HARNESS_CREDENTIAL_MISSING"
NEUTRAL_LAUNCH_UNTRUSTED = "HARNESS_LAUNCH_UNTRUSTED"

_HARNESS_BINARIES = frozenset({"claude", "pi", "codex", "agy"})


class _StubHarnesses:
    def status(self):
        return ()

    def session_refs(self):
        return {}


def _application(root: Path):
    from hyprial.daemon.impl.application import DaemonApplication
    from hyprial.shell.impl.daemon_wiring import daemon_dependencies

    app = DaemonApplication(
        state_dir=root,
        socket_path=root / "d.sock",
        owner="inventory-owner",
        node_id="inventory-node",
        **daemon_dependencies(),
    )
    app._inbox = type("_Unused", (), {})()  # type: ignore[assignment]
    app._harnesses = _StubHarnesses()  # type: ignore[assignment]
    app._presence = type("_Unused", (), {})()  # type: ignore[assignment]
    return app


@pytest.fixture
def app(monkeypatch, tmp_path):
    import shutil as shutil_module

    real_which = shutil_module.which
    monkeypatch.setattr(
        shutil_module,
        "which",
        lambda name, *args, **kwargs: (
            f"/fake/bin/{name}"
            if name in _HARNESS_BINARIES
            else real_which(name, *args, **kwargs)
        ),
    )
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    application = _application(state_dir)
    try:
        yield application
    finally:
        application._close()
        application._close_home_lease()


@pytest.mark.parametrize("code", [NEUTRAL_LAUNCH_UNTRUSTED, NEUTRAL_CREDENTIAL_MISSING])
def test_neutral_code_keeps_its_harness_when_the_resume_rollback_fails(
    app, monkeypatch, tmp_path, code
) -> None:
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    before = app.agents.create("worker", model="prior")
    agent_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent_dir))
    _pi_transcript(agent_dir, tmp_path, "session-1")

    def refuse(_method, params, **_fence):
        app.agents.rename(before.actor, "newer-name")
        raise DaemonRequestError(
            code, "fixture refusal", {"lastError": "fixture last error"}
        )

    monkeypatch.setattr(app, "_ipc_lifecycle_start", refuse)
    with pytest.raises(DaemonRequestError) as refused:
        app.handle(
            "agent.start",
            {
                "name": before.actor,
                "harness": "pi",
                "cwd": str(tmp_path),
                "sessionRef": "session-1",
            },
        )
    error = refused.value
    assert error.code == code
    assert error.data["harness"] == "pi"
    assert error.data["lastError"] == "fixture last error"
    assert error.data["restoreError"]["code"] == "RESUME_AGENT_RESTORE_FAILED"
    assert app.agents.current(before.actor).display_name == "newer-name"


def test_failed_resume_restores_the_directory_a_plain_start_would_keep(
    app, monkeypatch, tmp_path
) -> None:
    """The ``cwd`` contract: a plain start keeps its selection, a resume undoes it."""
    from tests.daemon.lifecycle.primitives.test_resume import _pi_transcript

    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    before = app.agents.create("worker", cwd=str(old))
    agent_dir = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent_dir))
    _pi_transcript(agent_dir, new, "session-1")
    seen = []

    def refuse(_method, params, **_fence):
        seen.append(app.agents.current(before.actor).cwd)
        raise DaemonRequestError(
            NEUTRAL_LAUNCH_UNTRUSTED, "fixture refusal", {"lastError": "fixture"}
        )

    monkeypatch.setattr(app, "_ipc_lifecycle_start", refuse)
    with pytest.raises(DaemonRequestError) as refused:
        app.handle(
            "agent.start",
            {
                "name": before.actor,
                "harness": "pi",
                "cwd": str(new),
                "sessionRef": "session-1",
            },
        )
    assert refused.value.code == NEUTRAL_LAUNCH_UNTRUSTED
    assert seen == [str(new)]
    assert "restoreError" not in (refused.value.data or {})
    assert app.agents.current(before.actor).cwd == str(old)
