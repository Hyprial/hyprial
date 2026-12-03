"""Independent production composition close proof; no owned-app fixture import."""
from __future__ import annotations

import socket
import threading
from pathlib import Path

import pytest

from tests.conftest import _fd_set
from hyprial.daemon.impl.application import DaemonApplication
from hyprial.daemon.impl.inbox.authority.facade import DeliveryCustodyFacade


from hyprial.shell.impl.daemon_wiring import daemon_dependencies as _app_injections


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


def test_real_application_closes_inbox_graph_threads_and_descriptors(
    tmp_path: Path,
) -> None:
    baseline = _owned_snapshot()
    app = _open_real_application(tmp_path)
    try:
        retry_timer = getattr(app, "_cell_runtime_retry_timer", None)
        assert isinstance(retry_timer, threading.Timer), "BLOCKED: expected app retry Timer before close"
        assert app._agent_session_domains is not None
        assert app._inbox is not None
    finally:
        try:
            app._close()
        finally:
            app._close_home_lease()
    _assert_returned(baseline, retry_timer)


def test_resource_assertion_detects_skipped_agent_domain_then_owner_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = _owned_snapshot()
    app = _open_real_application(tmp_path)
    domains = app._agent_session_domains
    assert domains is not None
    try:
        # The mutant lies about one owned domain closing. The independent
        # resource assertion must reject it before we restore that owner.
        with monkeypatch.context() as patch:
            patch.setattr(
                domains,
                "close",
                lambda timeout=5.0, shutdown_hosts=True: True,
            )
            try:
                app._close()
            finally:
                app._close_home_lease()
        with pytest.raises(AssertionError, match="application retained"):
            _assert_returned(baseline)
    finally:
        # Cleanup uses the real domain owner; never hard-close observed FDs.
        assert domains.close()
    _assert_returned(baseline)
