"""Independent production composition close proof; no owned-app fixture import.

Decision (2026-12-03): process-wide thread and descriptor snapshots run inside
an isolated child Python process so background threads retained by unrelated
earlier tests in the same xdist worker cannot create false-positive timer
attributions while keeping strict FD and thread assertions on DaemonApplication.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from tests.conftest import _fd_set
from hyprial.daemon.impl.application import DaemonApplication
from hyprial.daemon.impl.inbox.authority.facade import DeliveryCustodyFacade


from hyprial.shell.impl.daemon_wiring import daemon_dependencies as _app_injections

REPO_ROOT = Path(__file__).resolve().parents[5]


def _loopback_endpoint() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"tcp/127.0.0.1:{probe.getsockname()[1]}"


def _open_real_application(root: Path) -> DaemonApplication:
    home = root / "home"
    home.mkdir()
    state = root / "state"
    app = DaemonApplication(
        state_dir=state,
        socket_path=state / "daemon.sock",
        node_id="cleanup-node",
        hyprial_home=home,
        owner="cleanup-owner",
        zenoh_listen=(_loopback_endpoint(),),
        zenoh_connect=(),
        **_app_injections(),
    )
    app.network_isolated = True
    assert app.network_isolated and app.zenoh_connect == ()
    try:
        app._start_runtime()
    except BaseException:
        try:
            app._close()
        finally:
            app._close_home_lease()
        raise
    assert isinstance(app._inbox, DeliveryCustodyFacade)
    assert app._transport is not None
    assert app.desired_state.load().harnesses == ()
    return app


def _owned_threads() -> dict[int, threading.Thread]:
    # A native worker thread registers a ``threading._DummyThread`` the first
    # time it calls into Python (logging, callbacks). That entry is a daemon
    # marker for a thread Python did not start and cannot join -- it is not an
    # application thread, and the native backend necessarily produces one. The
    # assertion below is about threads the application owned and must close.
    dummy_thread = getattr(threading, "_DummyThread", ())
    return {
        id(thread): thread
        for thread in threading.enumerate()
        if thread.is_alive() and not isinstance(thread, dummy_thread)
    }


def _owned_snapshot() -> tuple[set[int], dict[int, str]]:
    return _fd_set(), {key: thread.name for key, thread in _owned_threads().items()}


def _assert_returned(
    baseline: tuple[set[int], dict[int, str]], retry_timer: threading.Timer | None = None,
) -> None:
    before_fds, before_threads = baseline
    added_fds = _fd_set() - before_fds
    added_threads = [
        (thread.name, type(thread).__qualname__, thread is retry_timer)
        for thread_id, thread in _owned_threads().items()
        if thread_id not in before_threads
    ]
    assert not added_fds and not added_threads, (
        f"application retained fd={sorted(added_fds)} threads(name,type,is_retry_timer)={added_threads}"
    )


def _run_cleanup_proof(root: Path) -> None:
    baseline = _owned_snapshot()
    app = _open_real_application(root)
    try:
        retry_timer = getattr(app, "_cell_runtime_retry_timer", None)
        assert isinstance(retry_timer, threading.Timer), "BLOCKED: expected app retry Timer before close"
        assert retry_timer.name == "cell-runtime-compose-retry"
        assert app._agent_session_domains is not None
        assert app._inbox is not None
    finally:
        try:
            app._close()
        finally:
            app._close_home_lease()
    _assert_returned(baseline, retry_timer)


def _run_mutant_proof(root: Path) -> None:
    baseline = _owned_snapshot()
    app = _open_real_application(root)
    domains = app._agent_session_domains
    assert domains is not None
    original_close = domains.close
    try:
        domains.close = lambda timeout=5.0, shutdown_hosts=True: True
        try:
            app._close()
        finally:
            app._close_home_lease()
        with pytest.raises(AssertionError, match="application retained"):
            _assert_returned(baseline)
    finally:
        domains.close = original_close
        assert domains.close()
    _assert_returned(baseline)


def _run_in_clean_subprocess(proof_name: str, root: Path) -> None:
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{REPO_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(REPO_ROOT)
    )
    script = (
        "import sys; from pathlib import Path; "
        "from tests.daemon.application.composition.resource "
        "import test_application_resource_cleanup as mod; "
        f"getattr(mod, {proof_name!r})(Path(sys.argv[1]))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(root)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, (
        f"isolated proof {proof_name} failed (exit={completed.returncode})\n"
        f"stdout:\n{completed.stdout}\n"
        f"stderr:\n{completed.stderr}"
    )


def test_real_application_closes_inbox_graph_threads_and_descriptors(
    tmp_path: Path,
) -> None:
    _run_in_clean_subprocess("_run_cleanup_proof", tmp_path)


def test_resource_assertion_detects_skipped_agent_domain_then_owner_recovers(
    tmp_path: Path,
) -> None:
    _run_in_clean_subprocess("_run_mutant_proof", tmp_path)


def test_resource_cleanup_ignores_foreign_timer_spawned_in_parent_process(
    tmp_path: Path,
) -> None:
    spawned: list[threading.Timer] = []
    stop = threading.Event()

    def spawn_foreign_timer() -> None:
        while not stop.wait(0.02):
            timer = threading.Timer(60.0, lambda: None)
            timer.daemon = True
            timer.start()
            spawned.append(timer)
            break

    spawner = threading.Thread(target=spawn_foreign_timer, daemon=True)
    spawner.start()
    try:
        test_real_application_closes_inbox_graph_threads_and_descriptors(tmp_path)
    finally:
        stop.set()
        spawner.join(2.0)
        for timer in spawned:
            timer.cancel()
            timer.join(2.0)
