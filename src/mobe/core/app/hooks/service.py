"""Per-agent hook configuration and daemon turn-event publication."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from mobe.core.app.api import (
    HarnessDelivery,
    HarnessResult,
    HarnessResultStatus,
)
from mobe.core.runtime.harness.turn_delivery.turn.turn_ports import (
    TurnDeliveryProjection,
)
from mobe.kernel import (
    DEFAULT_LANE_QUEUE,
    HookBus,
    HookEvent,
    HookRegistration,
    HooksConfig,
    LaneProjection,
    ObserverHook,
    turn_event_payload,
    usage_refreshed_payload,
)


_TURN_EVENTS = ("turn.started", "turn.completed", "turn.failed")
_DELIVERY_EVENTS = ("delivery.prepared", "delivery.dispatched", "delivery.settled")
_ROUTED_EVENTS = (*_TURN_EVENTS, *_DELIVERY_EVENTS)
USAGE_REFRESHED_EVENT = "usage.refreshed"
HOOK_CONFIG_REFRESH_SECONDS = 1.0
HOOK_CONFIG_REFRESH_CAPACITY = 64
HOOK_CONFIG_ERROR_LOG_INTERVAL_SECONDS = 60.0
HOOK_CONFIG_ERROR_TRACKING_CAPACITY = 256


class HookConsumer(Protocol):
    def observe(self, event: HookEvent, options: Mapping[str, Any]) -> None: ...


HandlerNotifier = Callable[..., None]


class _MemberTurnInbox(Protocol):
    def pending_member_turns(self) -> Iterable[Mapping[str, Any]]: ...

    def ack_member_turn(self, event_id: str) -> bool: ...


def _carrier_payload(
    phase: str, at_ms: int, started_at_ms: int | None, delivery_id: str
) -> dict[str, Any]:
    return dict(
        turn_event_payload(
            delivery_id=delivery_id,
            sender="",
            conversation="",
            started_at_ms=started_at_ms if started_at_ms is not None else at_ms,
            ended_at_ms=at_ms,
            status=phase,
            tool_names=(),
            output="",
            prompt="",
            tool_calls=(),
            fidelity="observed",
        )
    )


class ConfigPending:
    """Sentinel: this agent's hooks.json has not finished its first load."""


CONFIG_PENDING = ConfigPending()


def _frozen_union(current: frozenset[str], added: Iterable[str]) -> frozenset[str]:
    merged = current | frozenset(added)
    return current if merged == current else merged


@dataclass(frozen=True, slots=True)
class _CachedConfig:
    path: Path | None
    signature: tuple[int, int] | None
    config: HooksConfig | None
    dependencies: tuple[_ConfigDependency, ...]
    refresh_after: float


@dataclass(frozen=True, slots=True)
class _ConfigDependency:
    actor: str
    path: Path | None
    signature: tuple[int, int] | None


class _ConsumerLane:
    def __init__(
        self, service: DaemonHookService, name: str, consumer: HookConsumer
    ) -> None:
        self._service = service
        self._name = name
        self._consumer = consumer

    def observe(self, event: HookEvent) -> None:
        for registration in self._service.registrations(event):
            if registration.consumer == self._name:
                self._consumer.observe(event, dict(registration.options))


class _HandlerLane:
    def __init__(self, service: DaemonHookService) -> None:
        self._service = service

    def observe(self, event: HookEvent) -> None:
        for registration in self._service.registrations(event):
            if registration.handler is None:
                continue
            try:
                self._service._notify_registered_handler(event, registration)
            except Exception as error:  # noqa: BLE001 - hooks never own turns
                self._service.log_handler_failure(event, registration, error)


class DaemonHookService:
    """Route one application-owned bus using reloadable per-agent config."""

    def __init__(
        self,
        *,
        bus: HookBus,
        config_path_for_agent: Callable[[str], Path],
        consumers: Mapping[str, HookConsumer],
        handler_notifier: HandlerNotifier,
        member_turn_inbox: _MemberTurnInbox | None = None,
        logger: Callable[..., None] | None = None,
        clock_ms: Callable[[], int] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._bus = bus
        self._config_path_for_agent = config_path_for_agent
        self._consumers = dict(consumers)
        self.notify_handler = handler_notifier
        self._member_turn_inbox = member_turn_inbox
        self._member_drain_lock = threading.Lock()
        self._daemon_consumers: dict[str, tuple[ObserverHook, frozenset[str]]] = {}
        self._logger = logger
        self._clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._monotonic = monotonic
        self._sequence = 0
        self._sequence_lock = threading.Lock()
        #: All daemon ``turn.*`` events allocate their sequence and enter the
        #: bus under this one lock, so every lane sees them in seq order even
        #: when publishers race (review B8).  The critical section never waits
        #: for a consumer or holds a registry/inbox lock.
        self._publish_lock = threading.Lock()
        self._configs: dict[str, _CachedConfig] = {}
        self._config_refreshing: set[str] = set()
        self._config_error_logged_at: dict[tuple[str, str], float] = {}
        self._config_lock = threading.Lock()
        self._handler_lane_lock = threading.Lock()
        self._handler_lane_registered = False
        self._daemon_consumer_events: frozenset[str] = frozenset()
        for name, consumer in sorted(self._consumers.items()):
            bus.register(
                f"consumer:{name}",
                _ConsumerLane(self, name, consumer),
                _ROUTED_EVENTS,
            )

    def register_consumer(
        self,
        name: str,
        observer: ObserverHook,
        events: Iterable[str],
        *,
        queue: int = DEFAULT_LANE_QUEUE,
    ) -> None:
        """Register a daemon-level consumer lane (design §3).

        Unlike ``consumers`` entries, a daemon-level consumer is not gated by
        any agent's hooks.json: its events publish for every actor (the quota
        watchdog must hear every usage-limit turn, exactly as its deleted
        callbacks did).  Registration belongs to startup composition, before
        the first turn or refresh can publish.
        """

        subscribed = frozenset(events)
        self._bus.register(name, observer, subscribed, queue=queue)
        self._daemon_consumers[name] = (observer, subscribed)
        self._daemon_consumer_events = _frozen_union(
            self._daemon_consumer_events, subscribed
        )

    def observe_started(
        self, delivery: TurnDeliveryProjection, *, started_at_ms: int
    ) -> None:
        if delivery.hook_request or not self._publishes(
            delivery.recipient, "turn.started"
        ):
            return
        self._publish(
            event="turn.started",
            actor=delivery.recipient,
            payload=turn_event_payload(
                delivery_id=delivery.delivery_id,
                sender=delivery.sender,
                conversation=delivery.conversation_id,
                started_at_ms=started_at_ms,
                ended_at_ms=started_at_ms,
                status="started",
                tool_names=(),
                output="",
                prompt=delivery.message,
                tool_calls=(),
                fidelity="observed",
            ),
            emitted_at_ms=started_at_ms,
        )

    def observe_turn(
        self,
        delivery: HarnessDelivery,
        result: HarnessResult,
        *,
        started_at_ms: int,
        ended_at_ms: int,
        tool_names: tuple[str, ...] = (),
    ) -> None:
        if delivery.hook_request:
            return
        completed = result.status is HarnessResultStatus.COMPLETED
        event = "turn.completed" if completed else "turn.failed"
        if not self._publishes(delivery.recipient, event):
            return
        self._publish(
            event=event,
            actor=delivery.recipient,
            payload=turn_event_payload(
                delivery_id=delivery.delivery_id,
                sender=delivery.sender,
                conversation=delivery.conversation_id,
                started_at_ms=started_at_ms,
                ended_at_ms=ended_at_ms,
                status=result.status.value,
                tool_names=tool_names,
                output=result.output,
                prompt=delivery.message,
                tool_calls=tuple((name, completed) for name in tool_names),
                failure_code=(
                    result.failure_code
                    if result.status is HarnessResultStatus.FAILED
                    else None
                ),
                fidelity="inferred" if tool_names else "observed",
            ),
            emitted_at_ms=ended_at_ms,
        )

    def observe_carrier_turn(
        self,
        *,
        actor: str,
        phase: Literal["started", "completed", "failed"],
        at_ms: int,
        started_at_ms: int | None,
        delivery_id: str = "",
        member: str | None = None,
        launch_id: str | None = None,
        report_id: str | None = None,
    ) -> None:
        """Publish an interactive carrier's turn boundary (WP5-A §4.3).

        The daemon stamps the clock; the carrier's own times are never read.
        Same publish gate as headless turns: a routed agent or a daemon-level
        consumer lane hears it.
        """

        event = f"turn.{phase}"
        if not self._publishes(actor, event):
            return
        payload = _carrier_payload(phase, at_ms, started_at_ms, delivery_id)
        if member is not None:
            payload.update(member=member, launchId=launch_id, reportId=report_id)
        self._publish(event=event, actor=actor, payload=payload, emitted_at_ms=at_ms)

    def drain_member_turns(self) -> None:
        """Deliver the committed snapshot. Concurrent drains never reuse a stale read."""

        inbox = self._member_turn_inbox
        if inbox is None or not self._member_drain_lock.acquire(blocking=False):
            return
        try:
            for row in inbox.pending_member_turns():
                try:
                    if self._dispatch_member_turn(row) and not inbox.ack_member_turn(
                        row["eventId"]
                    ):
                        raise RuntimeError("member turn receipt no longer exists")
                except Exception as error:
                    self._log_member_failure(row["eventId"], "receipt", error)
        except Exception as error:
            self._log_member_failure(None, "read", error)
        finally:
            self._member_drain_lock.release()

    def _dispatch_member_turn(self, row: Mapping[str, Any]) -> bool:
        actor, at_ms, phase = row["actor"], row["atMs"], row["phase"]
        payload = _carrier_payload(phase, at_ms, row["startedAtMs"], row["deliveryId"])
        payload.update(
            (key, row[key]) for key in ("eventId", "member", "launchId", "reportId")
        )
        payload["reminderSinceMs"] = row["startedAtMs"]
        event = HookEvent(
            event=f"turn.{phase}",
            kind="observe",
            emitted_at_ms=at_ms,
            seq=row["seq"],
            source="daemon.member-turns",
            actor=actor,
            payload=payload,
        )
        complete = True
        try:
            config = self._load_configuration(actor, require_read=True)
        except Exception as error:
            self._log_member_failure(row["eventId"], "configuration", error)
            config, complete = None, False
        for registration in self._observe_routes(config, event.event):
            try:
                if registration.consumer is not None:
                    self._consumers[registration.consumer].observe(
                        event, dict(registration.options)
                    )
                else:
                    self._notify_registered_handler(event, registration, event_id=row["eventId"])
            except Exception as error:
                complete = False
                self._log_member_failure(
                    row["eventId"], registration.consumer or registration.handler, error
                )
        for name, (observer, subscribed) in self._daemon_consumers.items():
            if event.event in subscribed:
                try:
                    observer.observe(event)
                except Exception as error:
                    complete = False
                    self._log_member_failure(row["eventId"], name, error)
        return complete

    def _log_member_failure(
        self, event_id: str | None, target: str | None, error: Exception
    ) -> None:
        if self._logger is not None:
            self._logger(
                "warn",
                "daemon",
                "hooks.member_turn_retry",
                eventId=event_id,
                target=target,
                errorType=type(error).__name__,
            )

    def _notify_registered_handler(
        self, event: HookEvent, registration: HookRegistration, *, event_id: str | None = None
    ) -> None:
        document = {
            "event": event.event,
            "schemaVersion": event.schema_version,
            "emittedAtMs": event.emitted_at_ms,
            "seq": event.seq,
            "source": event.source,
            "actor": event.actor,
            "payload": dict(event.payload),
        }
        if event_id is not None:
            document["eventId"] = event_id
        self.notify_handler(
            registration.handler,
            document,
            timeout_seconds=registration.timeout_ms / 1_000,
        )

    def observe_delivery(
        self, *, event: str, actor: str, payload: Mapping[str, Any]
    ) -> None:
        """Publish one ``delivery.*`` fact when the actor routed it."""

        if event not in _DELIVERY_EVENTS:
            raise ValueError(f"not a delivery event: {event!r}")
        if not self._has_route(actor, event):
            return
        self._publish(
            event=event,
            actor=actor,
            payload=payload,
            emitted_at_ms=self._clock_ms(),
            source="daemon.delivery",
        )

    def intercept_registration(
        self, actor: str
    ) -> HookRegistration | ConfigPending | None:
        """The actor's ``delivery.prepared`` intercept entry, if any.

        Returns :data:`CONFIG_PENDING` until the first configuration load for
        this actor completes, so a delivery pump can hold the head briefly
        instead of racing past an intercept that is still being read.  After
        that first load the cached value answers (stale up to the refresh
        interval), and a missing or invalid config means no intercept.
        """

        config = self._configuration(actor)
        if config is None:
            # The first load may land between the cache miss above and this
            # check; use what it cached instead of calling the race "absent".
            with self._config_lock:
                cached = self._configs.get(actor)
            if cached is None:
                return CONFIG_PENDING
            config = cached.config
            if config is None:
                return None
        for registration in config.hooks:
            if (
                registration.mode == "intercept"
                and "delivery.prepared" in registration.events
            ):
                return registration
        return None

    def sequence(self) -> int:
        """Reserve the next event sequence number for an external emitter."""

        with self._sequence_lock:
            value = self._sequence
            self._sequence += 1
            return value

    def clock_ms(self) -> int:
        return self._clock_ms()

    def observe_usage_refreshed(self) -> None:
        """Emit ``usage.refreshed`` (design §4): the usage cache refreshed.

        Runs as the cache's refresh observer.  The event is actor-less (the
        readings belong to the daemon's own accounts), so per-agent
        registrations never match it -- only daemon-level consumer lanes see
        it.
        """

        self._publish(
            event=USAGE_REFRESHED_EVENT,
            actor=None,
            payload=usage_refreshed_payload(),
            emitted_at_ms=self._clock_ms(),
        )

    def registrations(self, event: HookEvent) -> tuple[HookRegistration, ...]:
        actor = event.actor
        if actor is None:
            return ()
        return self._observe_routes(self._configuration(actor), event.event)

    @staticmethod
    def _observe_routes(
        config: HooksConfig | None, event: str
    ) -> tuple[HookRegistration, ...]:
        if config is None:
            return ()
        return tuple(
            registration
            for registration in config.hooks
            if registration.mode == "observe" and event in registration.events
        )

    def _has_route(self, actor: str, event: str) -> bool:
        registrations = self._observe_routes(self._configuration(actor), event)
        if any(registration.handler is not None for registration in registrations):
            self._ensure_handler_lane()
        return bool(registrations)

    def _publishes(self, actor: str, event: str) -> bool:
        """A per-agent hooks.json route OR a daemon-level consumer lane."""

        if event in self._daemon_consumer_events:
            return True
        return self._has_route(actor, event)

    def _ensure_handler_lane(self) -> None:
        with self._handler_lane_lock:
            if self._handler_lane_registered:
                return
            try:
                self._bus.register(
                    "agent-handlers",
                    _HandlerLane(self),
                    _ROUTED_EVENTS,
                )
            except RuntimeError:
                # Shutdown may close the bus while a final turn settles. Hook
                # routing never changes that turn's outcome.
                return
            self._handler_lane_registered = True

    def projection(self) -> tuple[LaneProjection, ...]:
        return self._bus.projection()

    def _publish(
        self,
        *,
        event: str,
        actor: str,
        payload: Mapping[str, Any],
        emitted_at_ms: int,
        source: str = "daemon.turns",
    ) -> None:
        # Sequence allocation and bus enqueue share one critical section, so
        # no publisher can hand a lower seq to a lane after a higher one.  The
        # bus ``publish`` only offers to each lane and never waits for it.
        with self._publish_lock:
            seq = self.sequence()
            self._bus.publish(
                HookEvent(
                    event=event,
                    kind="observe",
                    emitted_at_ms=emitted_at_ms,
                    seq=seq,
                    source=source,
                    actor=actor,
                    payload=payload,
                )
            )

    def _configuration(self, actor: str) -> HooksConfig | None:
        now = self._monotonic()
        schedule_refresh = False
        with self._config_lock:
            cached = self._configs.get(actor)
            if (
                (cached is None or now >= cached.refresh_after)
                and actor not in self._config_refreshing
                and len(self._config_refreshing) < HOOK_CONFIG_REFRESH_CAPACITY
            ):
                self._config_refreshing.add(actor)
                schedule_refresh = True
            config = cached.config if cached is not None else None
        if schedule_refresh:
            thread = threading.Thread(
                target=self._refresh_configuration,
                args=(actor,),
                name="hook-config-refresh",
                daemon=True,
            )
            try:
                thread.start()
            except RuntimeError as error:
                with self._config_lock:
                    self._config_refreshing.discard(actor)
                self._log_config_invalid(actor, error)
        return config

    def _refresh_configuration(self, actor: str) -> None:
        try:
            self._load_configuration(actor)
        finally:
            with self._config_lock:
                self._config_refreshing.discard(actor)

    def _load_configuration(
        self, actor: str, *, require_read: bool = False
    ) -> HooksConfig | None:
        try:
            path = self._config_path_for_agent(actor)
        except Exception as error:  # noqa: BLE001 - hook config fails closed
            if require_read:
                raise
            self._log_config_invalid(actor, error)
            self._cache_configuration(actor, None, None, None, ())
            return
        try:
            stat = path.stat()
        except FileNotFoundError:
            self._cache_configuration(actor, path, None, None, ())
            return
        except OSError as error:
            if require_read:
                raise
            self._log_config_invalid(actor, error)
            self._cache_configuration(actor, path, None, None, ())
            return
        signature = (stat.st_mtime_ns, stat.st_size)
        with self._config_lock:
            cached = self._configs.get(actor)
        if (
            cached is not None
            and (not require_read or cached.config is not None)
            and cached.path == path
            and cached.signature == signature
            and self._dependencies_unchanged(cached.dependencies)
        ):
            self._cache_configuration(
                actor,
                path,
                signature,
                cached.config,
                cached.dependencies,
            )
            return cached.config
        try:
            value = json.loads(path.read_text("utf-8"))
            config, dependencies = self._parse_configuration(actor, value)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
            if require_read and isinstance(error, OSError):
                raise
            self._log_config_invalid(actor, error)
            config = None
            dependencies = ()
        self._cache_configuration(actor, path, signature, config, dependencies)
        return config

    def _cache_configuration(
        self,
        actor: str,
        path: Path | None,
        signature: tuple[int, int] | None,
        config: HooksConfig | None,
        dependencies: tuple[_ConfigDependency, ...],
    ) -> None:
        refresh_after = self._monotonic() + HOOK_CONFIG_REFRESH_SECONDS
        with self._config_lock:
            self._configs[actor] = _CachedConfig(
                path,
                signature,
                config,
                dependencies,
                refresh_after,
            )

    def _parse_configuration(
        self, actor: str, value: object
    ) -> tuple[HooksConfig, tuple[_ConfigDependency, ...]]:
        if not isinstance(value, dict) or value.get("schemaVersion") != 2:
            raise ValueError("hooks config requires schemaVersion 2")
        raw_hooks = value.get("hooks", [])
        if not isinstance(raw_hooks, list):
            raise ValueError("hooks config 'hooks' must be a list")
        hooks: list[HookRegistration] = []
        dependencies: dict[str, _ConfigDependency] = {}
        for index, item in enumerate(raw_hooks):
            try:
                parsed = HooksConfig.from_json(
                    {"schemaVersion": 2, "hooks": [item]}
                ).hooks[0]
                self._validate_registration(actor, parsed, dependencies)
            except (IndexError, ValueError) as error:
                self._log_config_invalid(
                    actor,
                    ValueError(f"hooks[{index}] disabled: {error}"),
                )
                continue
            hooks.append(parsed)
        return HooksConfig(tuple(hooks)), tuple(
            dependencies[key] for key in sorted(dependencies)
        )

    def _validate_registration(
        self,
        actor: str,
        registration: HookRegistration,
        dependencies: dict[str, _ConfigDependency],
    ) -> None:
        if registration.consumer is not None:
            if registration.consumer not in self._consumers:
                raise ValueError(
                    f"hook consumer {registration.consumer!r} is not registered"
                )
            return
        handler = registration.handler
        assert handler is not None
        if handler == actor:
            raise ValueError("hook handler must differ from the emitting agent")
        points_back, dependency = self._handler_points_back(handler, actor)
        dependencies[handler] = dependency
        if points_back:
            raise ValueError("hook handler configuration points back to the agent")

    def _handler_points_back(
        self, handler: str, actor: str
    ) -> tuple[bool, _ConfigDependency]:
        try:
            path = self._config_path_for_agent(handler)
        except Exception:  # noqa: BLE001 - remote handlers have no local path
            return False, _ConfigDependency(handler, None, None)
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
            value = json.loads(path.read_text("utf-8"))
        except Exception:  # noqa: BLE001 - absent handler config is not a loop
            return False, _ConfigDependency(handler, path, None)
        dependency = _ConfigDependency(handler, path, signature)
        if not isinstance(value, dict) or value.get("schemaVersion") != 2:
            return False, dependency
        raw_hooks = value.get("hooks", [])
        if not isinstance(raw_hooks, list):
            return False, dependency
        for item in raw_hooks:
            try:
                registrations = HooksConfig.from_json(
                    {"schemaVersion": 2, "hooks": [item]}
                ).hooks
            except ValueError:
                continue
            if registrations and registrations[0].handler == actor:
                return True, dependency
        return False, dependency

    def _dependencies_unchanged(
        self, dependencies: tuple[_ConfigDependency, ...]
    ) -> bool:
        return all(
            self._config_dependency(dependency.actor) == dependency
            for dependency in dependencies
        )

    def _config_dependency(self, actor: str) -> _ConfigDependency:
        try:
            path = self._config_path_for_agent(actor)
        except Exception:  # noqa: BLE001 - dependency stays unresolved
            return _ConfigDependency(actor, None, None)
        try:
            stat = path.stat()
        except OSError:
            return _ConfigDependency(actor, path, None)
        return _ConfigDependency(actor, path, (stat.st_mtime_ns, stat.st_size))

    def _log_config_invalid(self, actor: str, error: BaseException) -> None:
        now = self._monotonic()
        key = (actor, type(error).__name__)
        with self._config_lock:
            expired = tuple(
                candidate
                for candidate, logged_at in self._config_error_logged_at.items()
                if now - logged_at >= HOOK_CONFIG_ERROR_LOG_INTERVAL_SECONDS
            )
            for candidate in expired:
                self._config_error_logged_at.pop(candidate, None)
            previous = self._config_error_logged_at.get(key)
            if previous is not None:
                return
            if (
                len(self._config_error_logged_at)
                >= HOOK_CONFIG_ERROR_TRACKING_CAPACITY
            ):
                oldest = min(
                    self._config_error_logged_at,
                    key=self._config_error_logged_at.__getitem__,
                )
                self._config_error_logged_at.pop(oldest, None)
            self._config_error_logged_at[key] = now
        if self._logger is not None:
            self._logger(
                "warn",
                "daemon",
                "hooks.config_invalid",
                actor=actor,
                errorType=type(error).__name__,
                detail=str(error)[:300],
            )

    def log_handler_failure(
        self,
        event: HookEvent,
        registration: HookRegistration,
        error: BaseException,
    ) -> None:
        if self._logger is not None:
            self._logger(
                "warn",
                "daemon",
                "hooks.handler_failed",
                actor=event.actor,
                handler=registration.handler,
                event=event.event,
                errorType=type(error).__name__,
            )


class TurnObserver:
    """The turn-event surface the runtime dispatches to (duck-typed).

    ``turn_io`` calls the completed-turn observer as a callable and looks up
    ``turn_started`` on it for ``TurnStarted`` events, so one object routes
    both to :class:`DaemonHookService` (unified-hooks H2: the legacy v1 leg
    is gone, the routing shape stays).
    """

    def __init__(self, hooks: DaemonHookService) -> None:
        self._hooks = hooks

    def __call__(
        self,
        delivery: HarnessDelivery,
        result: HarnessResult,
        *,
        started_at_ms: int,
        ended_at_ms: int,
        tool_names: tuple[str, ...] = (),
    ) -> None:
        self._hooks.observe_turn(
            delivery,
            result,
            started_at_ms=started_at_ms,
            ended_at_ms=ended_at_ms,
            tool_names=tool_names,
        )

    def turn_started(
        self, delivery: TurnDeliveryProjection, *, started_at_ms: int
    ) -> None:
        self._hooks.observe_started(delivery, started_at_ms=started_at_ms)


__all__ = [
    "CONFIG_PENDING",
    "HOOK_CONFIG_ERROR_TRACKING_CAPACITY",
    "HOOK_CONFIG_ERROR_LOG_INTERVAL_SECONDS",
    "HOOK_CONFIG_REFRESH_CAPACITY",
    "HOOK_CONFIG_REFRESH_SECONDS",
    "ConfigPending",
    "USAGE_REFRESHED_EVENT",
    "DaemonHookService",
    "TurnObserver",
]
