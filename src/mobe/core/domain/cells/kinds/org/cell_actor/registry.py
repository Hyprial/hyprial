# Decision notes (OC2 org cell actor registry):
# - Manages one `OrgCellActor` per known org on `app._org_cell_actors`, backed
#   by `app._actor_hosts.host_for("org-cell")` when an `ActorHostRegistry` is
#   present and clean in-process locking when running under minimal fakes.
# - Maintenance retires transient actors once they are unused and idle. A
#   committed leave closes borrowing on its own generation, then drains work
#   already admitted. A single tracked worker completes drains past the exit
#   budget. Both paths retain the entry until the native key is reusable.
"""Per-app registry and lifecycle helpers for ``OrgCellActor`` instances."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from mobe.core.domain.cells.kinds.org.cell_actor.actor import (
    DEFAULT_STOP_TIMEOUT_S,
    ORG_CELL_ACTOR_GROUP,
    OrgCellActor,
    OrgCellActorSnapshot,
)
from mobe.core.domain.cells.kinds.org.cell_actor.sync import (
    list_live_org_names,
    org_ownership,
)
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError


@dataclass(slots=True)
class _Entry:
    actor: OrgCellActor
    users: int = 0
    closing: bool = False
    closed: bool = False


def _host_for_app(app: Any) -> Any:
    hosts = getattr(app, "_actor_hosts", None)
    host_for = getattr(hosts, "host_for", None)
    if not callable(host_for):
        return None
    return host_for(ORG_CELL_ACTOR_GROUP)


class OrgCellActorRegistry:
    """Thread-safe holder of per-org ``OrgCellActor`` instances for one daemon app."""

    def __init__(
        self,
        app: Any,
        *,
        service_factory: Callable[[], Any],
        actor_host: Any = None,
    ) -> None:
        self._app = app
        self._service_factory = service_factory
        self._actor_host = actor_host if actor_host is not None else _host_for_app(app)
        self._changed = threading.Condition()
        self._closed = False
        self._actors: dict[str, _Entry] = {}
        self._deferred: deque[tuple[str, _Entry]] = deque()
        self._retirement_worker: threading.Thread | None = None

    def _key_released(self, org: str) -> bool:
        return (
            self._actor_host is None
            or self._actor_host.find(ORG_CELL_ACTOR_GROUP, org) is None
        )

    def _available(self, org: str) -> bool:
        entry = self._actors.get(org)
        if self._closed or entry is None:
            return True
        if entry.closing:
            return False
        return not entry.closed or self._key_released(org)

    def _entry_for_org(self, org: str) -> _Entry:
        if not self._changed.wait_for(lambda: self._available(org), DEFAULT_STOP_TIMEOUT_S):
            raise OrgNetworkError(
                "unavailable", f"org cell actor for {org!r} is still retiring",
            )
        if self._closed:
            raise OrgNetworkError("unavailable", f"org cell actor registry is closed for {org!r}")
        entry = self._actors.get(org)
        if entry is None or entry.closed:
            actor = OrgCellActor(
                org=org,
                app=self._app,
                service_factory=self._service_factory,
                actor_host=self._actor_host,
            )
            entry = _Entry(actor)
            self._actors[org] = entry
        return entry

    def for_org(self, org: str) -> OrgCellActor:
        with self._changed:
            return self._entry_for_org(org).actor

    @contextmanager
    def use_org(self, org: str) -> Iterator[OrgCellActor]:
        """Keep the current generation registered through dispatch and settlement."""
        with self._changed:
            entry = self._entry_for_org(org)
            entry.users += 1
        try:
            yield entry.actor
        finally:
            with self._changed:
                entry.users -= 1

    def read_network(self, org: str) -> dict[str, Any]:
        """Retire a lone missing-space read without mistaking other work for its native tail."""
        actor = None
        retirement = None
        active = True

        def claim() -> bool:
            nonlocal retirement
            with self._changed:
                entry = self._actors.get(org)
                if (not active or self._closed or entry is None or entry.actor is not actor
                        or entry.users != 1 or entry.closing):
                    return False
                entry.closing = True
                retirement = entry
                return True

        try:
            with self.use_org(org) as actor:
                try:
                    result = actor.org_network(claim_missing=claim)
                except BaseException:
                    with self._changed:
                        active = False
                    raise
        except BaseException as error:
            try:
                if retirement is not None:
                    self._complete_retirement(org, retirement)
                elif actor is not None:
                    self.prune_if_unowned(org, expected=actor)
            except Exception as cleanup_error:
                error.add_note(f"Org actor retirement failed: {type(cleanup_error).__name__}")
            raise
        self.prune_if_unowned(org, expected=actor)
        return result

    def evict(self, org: str, *, expected: OrgCellActor | None = None) -> bool:
        with self._changed:
            entry = self._actors.get(org)
            if entry is None or entry.users or entry.closing or (expected is not None and entry.actor is not expected):
                return False
            entry.closing = True
        closed = entry.closed
        retired = False
        try:
            closed = closed or entry.actor.begin_idle_retirement()
            retired = closed and self._drain_entry(org, entry)
            return retired
        finally:
            self._finish_close(org, entry, closed=closed, retired=retired)

    def _drain_entry(self, org: str, entry: _Entry) -> bool:
        return entry.actor.close() and self._key_released(org)

    def _finish_close(self, org: str, entry: _Entry, *, closed: bool, retired: bool) -> None:
        with self._changed:
            if retired and self._actors.get(org) is entry:
                del self._actors[org]
            entry.closed = closed
            entry.closing = False
            self._changed.notify_all()

    @contextmanager
    def retire_after_leave(self, actor: OrgCellActor) -> Iterator[None]:
        """Fence a committed leave's generation before publishing its access change."""
        org = actor.org
        with self._changed:
            entry = self._actors.get(org)
            if entry is not None and entry.actor is not actor:
                entry = None
            initiate = entry is not None and not entry.closing
            if initiate:
                entry.closing = True
        try:
            yield
        finally:
            if initiate and entry is not None:
                self._complete_retirement(org, entry)
            elif entry is not None:
                with self._changed:
                    self._changed.wait_for(
                        lambda: self._closed or self._actors.get(org) is not entry,
                        timeout=DEFAULT_STOP_TIMEOUT_S,
                    )

    def _complete_retirement(self, org: str, entry: _Entry) -> None:
        if self._drain_entry(org, entry):
            self._finish_close(org, entry, closed=True, retired=True)
            return
        with self._changed:
            if self._closed:
                return
            self._deferred.append((org, entry))
            if self._retirement_worker is None:
                self._retirement_worker = threading.Thread(
                    target=self._complete_deferred_retirements,
                    name="org-cell-retirement",
                    daemon=True,
                )
                self._retirement_worker.start()

    def _complete_deferred_retirements(self) -> None:
        while True:
            with self._changed:
                if self._closed or not self._deferred:
                    self._retirement_worker = None
                    self._changed.notify_all()
                    return
                org, entry = self._deferred.popleft()
            if self._drain_entry(org, entry):
                self._finish_close(org, entry, closed=True, retired=True)
            else:
                with self._changed:
                    if not self._closed:
                        self._deferred.append((org, entry))

    def prune_if_unowned(self, org: str, *, expected: OrgCellActor | None = None) -> bool:
        """Evict *org* unless it is a live local org space owned or joined by this node."""

        live = set(list_live_org_names(self._app))
        if org in live:
            ownership = org_ownership(self._app, org)
            if ownership.space_id is not None and ownership.role is not None:
                return False
        return self.evict(org, expected=expected)

    def reconcile(self) -> dict[str, OrgCellActorSnapshot]:
        """Synchronize actors to current live local orgs; never keeps unknown or left ones."""

        live = set(list_live_org_names(self._app))
        with self._changed:
            if self._closed:
                return {}
            stale = [name for name in self._actors if name not in live]
        for name in stale:
            self.evict(name)
        for name in sorted(live):
            ownership = org_ownership(self._app, name)
            if ownership.space_id is not None and ownership.role is not None:
                self.for_org(name)
            else:
                self.evict(name)
        return self.snapshots()

    def snapshots(self) -> dict[str, OrgCellActorSnapshot]:
        with self._changed:
            items = list(self._actors.items())
        return {name: entry.actor.snapshot() for name, entry in items}

    def close(self) -> None:
        with self._changed:
            self._closed = True
            actors = list(self._actors.values())
            worker = self._retirement_worker
            self._actors.clear()
            self._deferred.clear()
            self._changed.notify_all()
        for entry in actors:
            entry.actor.close()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=DEFAULT_STOP_TIMEOUT_S)


_REGISTRY_GUARD = threading.Lock()


def ensure_org_cell_actors(
    app: Any,
    *,
    service_factory: Callable[[], Any] | None = None,
) -> OrgCellActorRegistry:
    """Return or lazily attach the ``OrgCellActorRegistry`` for *app*."""

    existing = getattr(app, "_org_cell_actors", None)
    if existing is not None:
        if service_factory is not None:
            existing._service_factory = service_factory
        return existing
    with _REGISTRY_GUARD:
        existing = getattr(app, "_org_cell_actors", None)
        if existing is not None:
            if service_factory is not None:
                existing._service_factory = service_factory
            return existing
        factory = service_factory
        if factory is None:
            from mobe.core.domain.cells.kinds.org.network.ipc import _request_service

            def factory() -> Any:
                return _request_service(app)
        registry = OrgCellActorRegistry(app, service_factory=factory)
        if getattr(app, "_org_cell_actors_closed", False):
            registry.close()
            return registry
        try:
            app._org_cell_actors = registry
        except AttributeError:
            pass
        return registry


def org_cell_actors(app: Any) -> OrgCellActorRegistry | None:
    """Return the already-attached ``OrgCellActorRegistry`` on *app*, or ``None``."""

    return getattr(app, "_org_cell_actors", None)


def close_org_cell_actors(app: Any) -> None:
    """Detach and close the app's ``OrgCellActorRegistry`` if present."""

    try:
        app._org_cell_actors_closed = True
    except AttributeError:
        pass
    registry = getattr(app, "_org_cell_actors", None)
    try:
        app._org_cell_actors = None
    except AttributeError:
        pass
    if registry is not None:
        registry.close()


__all__ = [
    "OrgCellActorRegistry",
    "close_org_cell_actors",
    "ensure_org_cell_actors",
    "org_cell_actors",
]
