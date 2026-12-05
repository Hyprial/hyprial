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
    """Project current-run facts for a relay bound to one terminal launch."""

    def __init__(self, binding, daemon_epoch, ledger, *, inbox, drain_member_turns, observe=None):
        self.binding = binding
        self.daemon_epoch = daemon_epoch
        self.observe = observe
        self.ledger = ledger
        self.ledger.advance_mount(binding)
        self.producer = None
        self.retired = set()
        self.ready = False
        self.started = {}
        self._inbox = inbox
        self._drain_member_turns = drain_member_turns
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

    def _completed_start_times(self, report_ids):
        return self._inbox.member_completed_start_times(
            self.binding.actor, self.binding.member, self.binding.launch_id, report_ids,
        )

    def turn_started(self, params):
        with self._lock:
            self._require_boundary_epoch(params)
            report = params["reportId"]
            completed = self._completed_start_times([report])
            if report in completed:
                return {"ok": True, "startedAtMs": completed[report]}
            if report not in self.started:
                now = time.time_ns() // 1_000_000
                self.started[report] = now
                self.ledger.record(self.binding, report, "start", at_ms=now,
                                   monotonic_ms=time.monotonic_ns() // 1_000_000)
                if self.observe is not None:
                    self.observe(
                        actor=self.binding.actor, member=self.binding.member,
                        launch_id=self.binding.launch_id, report_id=report, phase="started",
                        at_ms=now, started_at_ms=None, delivery_id=params.get("deliveryId", ""),
                    )
            return {"ok": True, "startedAtMs": self.started[report]}

    def turn_ended(self, params):
        with self._lock:
            self._require_boundary_epoch(params)
            report_ids = params["reportIds"]
            result, recorded = self._inbox.complete_member_turns(
                self.binding.actor, self.binding.member, self.binding.launch_id, report_ids,
                status=params.get("status", "completed"), at_ms=time.time_ns() // 1_000_000,
                starts={r: self.started[r] for r in report_ids if r in self.started},
                delivery_id=params.get("deliveryId", ""), with_recorded=True,
            )
            mono = time.monotonic_ns() // 1_000_000
            self.ledger.confirm_completed(self.binding, report_ids, recorded, mono)
            for report in report_ids:
                self.started.pop(report, None)
        if recorded:
            self._drain_member_turns()
        return result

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

    def turn_refresh(self, params):
        with self._lock:
            self._require_ready(params)
            now = time.time_ns() // 1_000_000
            mono = time.monotonic_ns() // 1_000_000
            if params["daemonEpoch"] != self.daemon_epoch:
                applied, cleared, reason = False, False, "stale_daemon_epoch"
            else:
                runs = params["openRuns"]
                completed = self._completed_start_times([row["reportId"] for row in runs]) if runs else {}
                applied, cleared = self.ledger.refresh(
                    self.binding,
                    producer_epoch=self.producer,
                    seq=params["seq"],
                    runs=[
                        (row["reportId"], row["phase"], row.get("elapsedMs"))
                        for row in runs if row["reportId"] not in completed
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
