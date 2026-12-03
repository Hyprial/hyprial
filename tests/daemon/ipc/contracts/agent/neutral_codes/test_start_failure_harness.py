"""A8 (2026-12-03): a harness-related start failure is a neutral code plus ``data.harness``.

Decision record (contract surface zeroing plan, D1 and D5; owner approved
2026-12-03)
- The Daemon Request contract names no concrete harness.  A failure that used
  to be named after the harness that produced it is now one neutral code, and
  ``data.harness`` says which harness it was:
  ``CLAUDE_CREDENTIAL_MISSING`` and ``CODEX_CREDENTIAL_MISSING`` become
  ``HARNESS_CREDENTIAL_MISSING``; ``PI_P2_LAUNCH_UNTRUSTED`` becomes
  ``HARNESS_LAUNCH_UNTRUSTED``.
- This file locks the two paths by which such a failure reaches the caller of
  ``agent.start``, and it does so at the application's ``handle`` boundary, the
  same one the IPC and HTTP entries dispatch through:
  - Path A is the lifecycle funnel.  A credential preflight refuses inside the
    launch, the terminal lifecycle result carries only its code, and
    ``_run_lifecycle_operation`` rebuilds the error from ``result.error_code``
    without data.  The test replaces ``_ipc_lifecycle_start`` with a stub that
    raises the neutral code, which is the shape that rebuild produces.
  - Path B is the Pi approval refusal.  ``_ipc_agent_start`` raises directly,
    before the binary check and before ``agent.create``, and never runs a
    function of path A.  The test runs the real orchestration for that one.
- Both tests assert the code and the harness.  A neutral code that arrives
  without its harness, or a harness that still arrives inside the code, is a
  failure of this decision.
- The third test is the declaration side.  ``agent.start`` declares no error
  code named after a harness, matched as a leading underscore segment; ``PI``
  and ``AGY`` are matched as whole segments because two or three letters would
  otherwise match inside longer codes.  The name list is data, so a new
  harness is one added row.
- The behavior tests go through ``handle`` rather than calling
  ``_ipc_agent_start`` on purpose: the registry admits a handler's error code
  and error data only when the method declares them, so these tests stay red
  until the declaration and the behavior agree.
- Codes are written as string literals here.  The neutral ones do not exist as
  product constants yet, and a test that imported them would fail at import
  instead of at the assertion.
- The application fixture is a copy of the one in ``test_agent_start_walk.py``
  and ``inventory/enumeration.py``: a real ``DaemonApplication`` in a private
  temporary directory, with the inbox, harness and presence ports replaced by
  stubs.  The harness binaries are patched into PATH so the binary refusal does
  not depend on what the host has installed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY
from hyprial.kernel import DaemonRequestError

NEUTRAL_CREDENTIAL_MISSING = "HARNESS_CREDENTIAL_MISSING"
NEUTRAL_LAUNCH_UNTRUSTED = "HARNESS_LAUNCH_UNTRUSTED"

HARNESS_NAMES: tuple[str, ...] = (
    "CLAUDE",
    "CODEX",
    "PI",
    "AGY",
    "MAGPIE",
    "ANTHROPIC",
    "OPENAI",
    "GEMINI",
    "KIMI",
    "DEEPSEEK",
)

_HARNESS_BINARIES = frozenset({"claude", "pi", "codex", "agy"})


class _Unused:
    pass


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
    app._inbox = _Unused()  # type: ignore[assignment]
    app._harnesses = _StubHarnesses()  # type: ignore[assignment]
    app._presence = _Unused()  # type: ignore[assignment]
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


def _declared_codes() -> tuple[str, ...]:
    binding = METHOD_REGISTRY.get("agent.start")
    assert binding is not None, "agent.start must stay a registered method"
    return tuple(error.code for error in binding.spec.errors)


def _names_a_harness(code: str) -> bool:
    segments = code.split("_")
    for name in HARNESS_NAMES:
        if len(name) <= 3:
            if name in segments:
                return True
        elif segments[0] == name:
            return True
    return False


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_start_reports_the_neutral_credential_code_with_the_harness(
    app, monkeypatch, tmp_path, harness
) -> None:
    cwd = tmp_path / "project"
    cwd.mkdir()
    reached: list[dict] = []

    def raiser(_method, params):
        reached.append(dict(params))
        raise DaemonRequestError(
            NEUTRAL_CREDENTIAL_MISSING, "fixture credential is missing"
        )

    monkeypatch.setattr(app, "_ipc_lifecycle_start", raiser)
    with pytest.raises(DaemonRequestError) as refused:
        app.handle(
            "agent.start",
            {"name": "worker", "harness": harness, "cwd": str(cwd)},
        )
    assert reached, "the start must reach the lifecycle funnel"
    assert reached[0]["provider"] == harness
    error = refused.value
    assert error.code == NEUTRAL_CREDENTIAL_MISSING
    assert error.data["harness"] == harness


def test_unapproved_pi_start_reports_the_neutral_code_with_the_harness(
    app, monkeypatch, tmp_path
) -> None:
    cwd = tmp_path / "project"
    cwd.mkdir()
    launches: list[dict] = []
    monkeypatch.setattr(
        app, "_ipc_lifecycle_start", lambda _method, params: launches.append(params)
    )
    with pytest.raises(DaemonRequestError) as refused:
        app.handle(
            "agent.start",
            {"name": "worker", "harness": "pi", "approve": False, "cwd": str(cwd)},
        )
    error = refused.value
    assert error.code == NEUTRAL_LAUNCH_UNTRUSTED
    assert error.data["harness"] == "pi"
    assert launches == [], "an unapproved start never reaches the launch"


def test_agent_start_declares_no_code_named_after_a_harness() -> None:
    codes = _declared_codes()
    assert codes, "agent.start must declare its error set"
    named = sorted(code for code in codes if _names_a_harness(code))
    assert named == [], f"agent.start declares codes named after a harness: {named}"
