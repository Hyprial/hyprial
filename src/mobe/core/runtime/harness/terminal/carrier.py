"""Member-scoped turn observations for one verified terminal launch."""

import time
from dataclasses import dataclass
from threading import RLock

from mobe import __version__
from mobe.kernel import CHANNEL_PROTOCOL_VERSION, DaemonRequestError, ipc_errors


@dataclass(frozen=True, slots=True)
class MemberCarrierBinding:
    actor: str
    member: str
    launch_id: str
    session_ref: str
    process_pid: int
    process_identity: str

    def __post_init__(self):
        if (
            not all(
                isinstance(s, str) and s
                for s in (
                    self.actor,
                    self.member,
                    self.launch_id,
                    self.session_ref,
                    self.process_identity,
                )
            )
            or type(self.process_pid) is not int
            or self.process_pid <= 1
        ):
            raise ValueError("Incomplete member launch identity")


class MemberCarrierReports:
    """One serialized relay owns these receipts for its bound member."""

    def __init__(self, binding, daemon_epoch, ledger, *, observe=None):
        self.binding = binding
        self.daemon_epoch = daemon_epoch
        self.observe = observe
        self.ledger = ledger
        self.ledger.advance_mount(binding)
        self.producer = None
        self.retired = set()
        self.ready = False
        self.started = {}
        self.ended = {}
        self._lock = RLock()

    def snapshot(self):
        with self._lock:
            return self.ledger.snapshot(self.binding)

    def _bound_producer(self, params):
        binding = self.binding
        if (params["actor"], params["member"], params["sessionRef"]) != (
            binding.actor,
            binding.member,
            binding.session_ref,
        ):
            raise DaemonRequestError(
                ipc_errors.SESSION_SUPERSEDED, "Member binding changed"
            )
        return params["producerEpoch"]

    def _require_ready(self, params):
        producer = self._bound_producer(params)
        if self.producer is not None and self.producer != producer:
            raise DaemonRequestError(
                ipc_errors.SESSION_SUPERSEDED, "Producer was superseded"
            )
        if not self.ready:
            raise DaemonRequestError(
                ipc_errors.STALE_SESSION, "Carrier handshake required"
            )

    def _require_boundary_epoch(self, params):
        self._require_ready(params)
        if params["daemonEpoch"] != self.daemon_epoch:
            raise DaemonRequestError(
                ipc_errors.STALE_SESSION, "Confirm current daemon generation"
            )

    def turn_started(self, params):
        with self._lock:
            self._require_boundary_epoch(params)
            report = params["reportId"]
            if report not in self.started and report not in self.ended:
                now = time.time_ns() // 1_000_000
                self.started[report] = now
                self._boundary(report, "start", now, time.monotonic_ns() // 1_000_000, params)
            return {
                "ok": True,
                "startedAtMs": self.started.get(report, self.ended.get(report)),
            }

    def turn_ended(self, params):
        with self._lock:
            self._require_boundary_epoch(params)
            now = time.time_ns() // 1_000_000
            mono = time.monotonic_ns() // 1_000_000
            for report in params["reportIds"]:
                if report not in self.ended:
                    self.ended[report] = now
                    self._boundary(report, "end", now, mono, params)
            return {
                "ok": True,
                "endedAtMs": self.ended[params["reportIds"][0]],
                "turnCount": len(self.ended),
            }

    def hello(self, params):
        with self._lock:
            producer = self._bound_producer(params)
            if producer in self.retired or (
                producer != self.producer
                and len(self.retired) >= self.ledger.producer_capacity
            ):
                raise DaemonRequestError(
                    ipc_errors.SESSION_SUPERSEDED, "Producer was superseded"
                )
            if self.producer != producer and self.producer is not None:
                self.retired.add(self.producer)
            self.producer = producer
            self.ready = (
                params["channelBuildVersion"] == __version__
                and params["channelProtocolVersion"] == CHANNEL_PROTOCOL_VERSION
            )
            return {
                "ok": True,
                "daemonEpoch": self.daemon_epoch,
                "ready": self.ready,
                "refreshRequired": self.ready
                and (self.ledger.producer_epoch != producer or self.ledger.gap),
            }

    def _boundary(self, report, phase, now, mono, params):
        self.ledger.record(self.binding, report, phase, at_ms=now, monotonic_ms=mono)
        if self.observe is not None:
            self.observe(
                actor=self.binding.actor,
                phase="started"
                if phase == "start"
                else params.get("status", "completed"),
                at_ms=now,
                started_at_ms=None if phase == "start" else self.started.get(report),
                delivery_id=params.get("deliveryId", ""),
            )

    def turn_refresh(self, params):
        with self._lock:
            self._require_ready(params)
            now = time.time_ns() // 1_000_000
            mono = time.monotonic_ns() // 1_000_000
            if params["daemonEpoch"] != self.daemon_epoch:
                applied, cleared, reason = False, False, "stale_daemon_epoch"
            else:
                applied, cleared = self.ledger.refresh(
                    self.binding,
                    producer_epoch=self.producer,
                    seq=params["seq"],
                    runs=[
                        (row["reportId"], row["phase"], row.get("elapsedMs"))
                        for row in params["openRuns"]
                    ],
                    capabilities=params["capabilities"],
                    at_ms=now,
                    monotonic_ms=mono,
                )
                reason = self.ledger.refresh_rejection_reason
            return {
                "ok": True,
                "schemaVersion": 1,
                "refreshedAtMs": now,
                "applied": applied,
                "resyncCleared": cleared,
                "observationGapCleared": cleared,
                "rejectionReason": reason,
            }
