"""Control mailbox admission and native key release for org cell actors."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from mobe.core.app.composition.actors import ActorHostRegistry
from mobe.core.domain.cells.kinds.org.cell_actor import OrgCellActor, OrgCellActorRegistry
from mobe.core.domain.cells.kinds.org.cell_actor import registry as registry_module
from mobe.core.domain.cells.kinds.org.network import ipc
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.kernel import ActorCell, ActorState, AdmissionResult, DaemonRequestError
from tests.daemon.orgfs.runtime_state.support import eventually

ORG = "group-acme"
GROUP = "org-cell"


@pytest.fixture
def actors():
    hosts = ActorHostRegistry()
    app = SimpleNamespace()
    service = SimpleNamespace(network=lambda org: {"org": org})
    registry = OrgCellActorRegistry(app, service_factory=lambda: service, actor_host=hosts.host_for(GROUP))
    try:
        yield app, registry
    finally:
        registry.close()
        hosts.shutdown()


def test_prune_leaves_request_between_lookup_and_admission(actors, monkeypatch):
    app, registry = actors
    monkeypatch.setattr(ipc, "_org_actors", lambda _app: registry)
    actor = registry.for_org(ORG)
    cell = actor._cell
    assert cell is not None
    entered, release = Event(), Event()
    network = OrgCellActor.org_network

    def delayed_network(actor, **kwargs):
        entered.set()
        assert release.wait(4)
        return network(actor, **kwargs)

    monkeypatch.setattr(OrgCellActor, "org_network", delayed_network)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(ipc.ipc_org_network, app, {"org": ORG})
        try:
            assert entered.wait(3)
            assert not registry.prune_if_unowned(ORG)
        finally:
            release.set()
        assert request.result(timeout=3)["org"] == ORG
    eventually(lambda: _assert_native_idle(cell), timeout=3)
    registry.prune_if_unowned(ORG, expected=actor)
    assert ORG not in registry.snapshots()
    assert registry._actor_host.find(GROUP, ORG) is None


def test_prune_checks_native_work_after_the_caller_times_out(actors, monkeypatch):
    _, registry = actors
    actor = registry.for_org(ORG)
    cell = actor._cell
    entered, release = Event(), Event()
    monkeypatch.setattr(actor, "_call_timeout_s", 0.1)

    def held():
        entered.set()
        assert release.wait(4)

    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(actor._dispatch, held)
        try:
            assert entered.wait(3)
            with pytest.raises(OrgNetworkError, match="did not respond"):
                request.result(timeout=3)
            assert cell.snapshot().in_flight == 1
            assert not registry.prune_if_unowned(ORG)
        finally:
            release.set()
    eventually(lambda: _assert_native_idle(cell), timeout=3)
    assert registry.prune_if_unowned(ORG, expected=actor)
    assert ORG not in registry.snapshots()
    assert registry._actor_host.find(GROUP, ORG) is None


def _assert_native_idle(cell):
    snapshot = cell.snapshot()
    assert snapshot.queued == snapshot.in_flight == 0


@pytest.mark.parametrize("host_stops", [False, True], ids=["drain", "host-stop"])
def test_explicit_shutdown_settles_already_accepted_commands(actors, monkeypatch, host_stops):
    app, registry = actors
    monkeypatch.setattr(ipc, "_org_actors", lambda _app: registry)
    actor = registry.for_org(ORG)
    cell = actor._cell
    running, queued, releasing, draining, stopping = (Event() for _ in range(5))
    tell, stop, drain = ActorCell.tell, ActorCell.stop, ActorCell.drain
    monkeypatch.setattr(actor, "_call_timeout_s", 5.0)

    def held():
        running.set()
        assert releasing.wait(4)
        return "first"

    def observe_admission(target, message):
        result = tell(target, message)
        if target is cell and running.is_set() and result is AdmissionResult.ACCEPTED:
            queued.set()
        return result

    def observe_drain(target, timeout):
        if target is cell:
            draining.set()
        return drain(target, timeout)

    def observe_stop(target, timeout):
        if target is cell:
            stopping.set()
        return stop(target, timeout)

    def assert_shutdown_started():
        if stopping.is_set():
            assert cell.snapshot().state is ActorState.STOPPING
        else:
            assert draining.is_set()

    monkeypatch.setattr(ActorCell, "tell", observe_admission)
    monkeypatch.setattr(ActorCell, "stop", observe_stop)
    monkeypatch.setattr(ActorCell, "drain", observe_drain)
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(actor._dispatch, held)
        try:
            assert running.wait(3)
            if host_stops:
                second = pool.submit(METHOD_REGISTRY.invoke, app, "org.network", {"org": ORG})
            else:
                second = pool.submit(actor._dispatch, lambda: "second")
            assert queued.wait(3)
            assert cell.snapshot().queued == 1
            closing = pool.submit(registry.close)
            eventually(assert_shutdown_started, timeout=3)
            if host_stops:
                assert not stop(cell, timeout=0.0)
        finally:
            releasing.set()
        assert first.result(timeout=3) == "first"
        if host_stops:
            with pytest.raises(DaemonRequestError) as unavailable:
                second.result(timeout=3)
            assert (unavailable.value.code, unavailable.value.data) == ("unavailable", None)
        else:
            assert second.result(timeout=3) == "second"
        closing.result(timeout=3)
        assert registry._actor_host.find(GROUP, ORG) is None


@pytest.mark.parametrize("outcome", ["released", "deadline", "registry-closed"])
def test_same_key_lookup_waits_for_native_release(actors, monkeypatch, outcome):
    app, registry = actors
    monkeypatch.setattr(ipc, "_org_actors", lambda _app: registry)
    old = registry.for_org(ORG)
    cell = old._cell
    closing, release, waiting = Event(), Event(), Event()
    close, lookup = OrgCellActor.close, OrgCellActorRegistry.for_org
    monkeypatch.setattr(
        registry_module, "DEFAULT_STOP_TIMEOUT_S", 0.4 if outcome == "deadline" else 4.0,
        raising=False,
    )
    condition = getattr(registry, "_changed", None)
    if condition is not None:
        wait = condition.wait

        def observe_wait(timeout):
            waiting.set()
            return wait(timeout)

        monkeypatch.setattr(condition, "wait", observe_wait)

    def delayed_close(actor):
        if actor is old and not closing.is_set():
            closing.set()
            assert release.wait(4)
        return close(actor)

    def lookup_same_key():
        if condition is None:
            waiting.set()
        if outcome != "released":
            return METHOD_REGISTRY.invoke(app, "org.network", {"org": ORG})
        return lookup(registry, ORG)

    monkeypatch.setattr(OrgCellActor, "close", delayed_close)
    with ThreadPoolExecutor(max_workers=3) as pool:
        retiring = pool.submit(registry.prune_if_unowned, ORG)
        try:
            assert closing.wait(3)
            next_actor = pool.submit(lookup_same_key)
            assert waiting.wait(3)
            unrelated = pool.submit(lookup, registry, "group-other")
            assert unrelated.result(timeout=1).org == "group-other"
            assert registry._actor_host.find(GROUP, ORG).handle == cell.handle
            if outcome == "released":
                assert not next_actor.done()
            else:
                if outcome == "registry-closed":
                    pool.submit(registry.close).result(timeout=2)
                with pytest.raises(DaemonRequestError) as unavailable:
                    next_actor.result(timeout=1)
                assert (unavailable.value.code, unavailable.value.data) == ("unavailable", None)
                expected = "still retiring" if outcome == "deadline" else "registry is closed"
                assert expected in str(unavailable.value)
        finally:
            release.set()
        assert retiring.result(timeout=3)
        if outcome == "registry-closed":
            assert registry._actor_host.find(GROUP, ORG) is None
        else:
            replacement = next_actor.result(timeout=3) if outcome == "released" else registry.for_org(ORG)
            assert replacement._cell.handle != cell.handle
            assert registry._actor_host.find(GROUP, ORG).handle == replacement._cell.handle


@pytest.mark.parametrize("before_dispatch", [True, False], ids=["before-dispatch", "native-admission"])
def test_request_racing_shutdown_returns_declared_unavailable(actors, monkeypatch, before_dispatch):
    app, registry = actors
    monkeypatch.setattr(ipc, "_org_actors", lambda _app: registry)
    actor = registry.for_org(ORG)
    cell = actor._cell
    reached, release = Event(), Event()
    network, tell = OrgCellActor.org_network, ActorCell.tell

    def pause():
        reached.set()
        assert release.wait(4)

    def delayed_network(target, **kwargs):
        assert target is actor
        pause()
        return network(target, **kwargs)

    def delayed_tell(target, command):
        assert target is cell
        pause()
        result = tell(target, command)
        assert result is AdmissionResult.CLOSED
        return result

    if before_dispatch:
        monkeypatch.setattr(OrgCellActor, "org_network", delayed_network)
    else:
        monkeypatch.setattr(ActorCell, "tell", delayed_tell)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(METHOD_REGISTRY.invoke, app, "org.network", {"org": ORG})
        try:
            assert reached.wait(3)
            registry.close()
        finally:
            release.set()
        with pytest.raises(DaemonRequestError) as unavailable:
            request.result(timeout=3)
        assert (unavailable.value.code, unavailable.value.data) == ("unavailable", None)


def test_incomplete_retirement_keeps_the_key_reserved_until_later_prune(actors, monkeypatch):
    _, registry = actors
    cell = registry.for_org(ORG)._cell

    def incomplete(target, timeout):
        assert target is cell
        return SimpleNamespace(complete=False)

    monkeypatch.setattr(registry_module, "DEFAULT_STOP_TIMEOUT_S", 0.1, raising=False)
    with monkeypatch.context() as hooks:
        hooks.setattr(ActorCell, "drain", incomplete)
        assert not registry.prune_if_unowned(ORG)
        assert registry._actor_host.find(GROUP, ORG).handle == cell.handle
        with pytest.raises(OrgNetworkError) as timed_out:
            registry.for_org(ORG)
        assert timed_out.value.code == "unavailable"
    assert registry.prune_if_unowned(ORG)
    assert registry._actor_host.find(GROUP, ORG) is None
    assert registry.for_org(ORG)._cell.handle != cell.handle
