# Decision notes (service grant recipient side, 2026-11-26):
# - The consumer is the derived source service-connect talks to. It keeps one
#   immutable snapshot in memory (entries + protected devices) and replaces
#   it atomically; nothing it derives is ever written under service-connect.
# - refresh() is the only maintenance entry. service-connect drives it on
#   every reconcile tick and before every list/guide/connect. It is bounded
#   and never raises: on any failure the previous snapshot stays, and nothing
#   is written or deleted.
# - Which orgs count as "this device's": the orgs the directory store knows,
#   minus the ones this home left, and only where this owner is a current
#   member. Membership is re-checked every tick (one members() call), so a
#   removed member stops deriving at once. An org marked deleted derives
#   nothing; that is read when its fingerprint changes, not every tick.
# - Cost per unchanged tick, per org: one recursive listdir of the grants tree,
#   one of the devices tree, one stat of the org meta document and one
#   members() call; plus one lstat per stored Key entry and one local read of
#   the left-org list. No document is read, nothing is written or opened. A
#   changed fingerprint reloads that org whole: all its grants through the
#   grant documents loader and all its device rows through the store. Expiry
#   changes no bytes, so an answer also carries the earliest expiry of the
#   grants it derives from and is re-read when that moment has passed.
# - The credential is opened only behind can_open_grant_credential
#   (docs/design/service-grant-2026-11-27.md, Recipient side). For a grant that
#   carries a credential and is effective for this device the only way it
#   answers no is "@members", which service.grant already refuses to write;
#   such a grant is treated as having no Key.
# - "Could not read" is not "no grant". A Key entry is withdrawn only when
#   every live org answered; while any org is unreadable and has no earlier
#   answer to fall back on, nothing is withdrawn.
# - Events are service.grant.received (a Key entry was written, or
#   written again after it went missing) and service.grant.rejected (a grant
#   yields no Key, and the fixed reason). A rejection is reported once per
#   (org, grantor, grant id, reason) for as long as it lasts, so a steady tick emits
#   nothing. service.grant.withdrawn, below, is the third.
# - The connections bookkeeping (connected/forget/retain/remembers) is the
#   ledger's connection set: service-connect reports which derived names are
#   mapped, so a connection is withdrawn together with its grant, also after
#   a restart.
# - Only the directory store's and the OrgFS facade's public surface is used.
#   GRANTS_DIR is the one path this package has to spell itself; a guard test
#   pins it to the store's own constant.
# - Recipient side fix (2026-11-27): service-connect's seam tells the consumer
#   which device ids a hand-placed record disagrees about (contested). Every
#   grant on such a device is left out of the snapshot and rejected with
#   device-conflict, exactly like two disagreeing derived devices; its Key
#   entry is withdrawn like any grant that yields nothing. A changed set
#   re-derives at once, so the seam's own read already sees the result. The
#   device list keeps every candidate: the seam alone decides what conflicts.
# - Recipient side fix (2026-11-27, bounded scan):
#   an org's grants are scanned with bounds. Each grantor directory may hold
#   MAX_GRANTOR_GRANT_DOCUMENTS documents and GRANTOR_READ_BYTES_LIMIT listed
#   bytes; a grantor over either is "unknown" on its own: that grantor's part
#   of the previous answer stays (minus grants expired since, which needs no
#   read) while every other grantor is read afresh, new grants and
#   revocations included. A grantor that is unknown with no earlier answer to
#   keep derives nothing, and its Key entries are not withdrawn. More than
#   MAX_ORG_GRANTORS grantor directories, or PERIODIC_BUDGET_SECONDS spent, is
#   "unknown" for the whole org: the previous answer stays, or nothing is
#   derived and nothing withdrawn when there is none, and the same fingerprint
#   is not scanned again until it changes. service.grant.scan_limited (org,
#   phase "periodic", reason, and grantor for a grantor's limit) is emitted
#   when a limit starts or its reason changes, not on every tick it lasts.
# - Integration fix (2026-11-27): when a grant's Key entry is withdrawn, or a
#   grant leaves what is offered to service-connect (which then takes its
#   mapping down), service.grant.withdrawn is emitted once for that grant,
#   with org, grantId, grantor and a fixed reason: revoked or expired (the
#   grant itself ended), credential-cleared (still offered, no Key any more),
#   grantor-device-gone (the grantor's device row is gone), left-org,
#   not-org-member, org-deleted, grant-removed (the document is gone), or the
#   fixed rejection reason that now stops the grant (device-conflict among
#   them). A grant that only became unreadable is not withdrawn and so not
#   reported. A Key entry withdrawn after a restart is reported then; a
#   mapping that came down while the daemon was stopped is not. A home that
#   cannot prove who it is offers nothing and reports nothing.
# - Received status (2026-11-27): grant_origins is a locked snapshot read. It
#   never refreshes, opens a credential or persists anything.
"""The recipient side of service grants: derive, keep and withdraw what grants give this device."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mobe.core.domain.cells.kinds.org.network.directory import InvalidDeviceQuarantine, OrgFsDirectoryStore
from mobe.core.domain.cells.kinds.org.network.state import read_left_orgs
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFs, OrgFsError
from mobe.core.runtime.agent.desired_state import ServiceGrantOrigin
from mobe.core.edge.services.service_connect.derived import DerivedEntry, alternative_name
from mobe.core.edge.services.service_connect.models import ProtectedDevice
from mobe.core.domain.cells.service_grants.models import StoredServiceGrant, bare_owner_or_none
from mobe.core.domain.cells.service_grants.queries import (
    GRANTOR_READ_BYTES_LIMIT,
    MAX_GRANTOR_GRANT_DOCUMENTS,
    MAX_ORG_GRANTORS,
    SERVICE_GRANTS_DIR,
    GrantScanLimited,
    ScanLimits,
    can_open_grant_credential,
    scan_org_service_grants,
)
from mobe.identity import DIRECTORY_DIR, ORG_META_DOC, org_space_name
from mobe.kernel import canonical_user_uri

from .derive import (
    DEVICE_CONFLICT,
    DEVICE_UNKNOWN,
    KEY_GRANTED,
    KEY_NONE,
    KEY_UNAVAILABLE_STATE,
    NAME_CONFLICT,
    DerivedGrant,
    Rejection,
    assemble,
    derive_org,
)
from .keys import (
    CREDENTIAL_UNOPENABLE,
    KEY_UNAVAILABLE,
    LEDGER_RELPATH,
    Ledger,
    default_opener,
    sync_entry,
    withdraw_entry,
)
from .startup import SCAN_LIMITED_EVENT

RECEIVED_EVENT = "service.grant.received"
REJECTED_EVENT = "service.grant.rejected"
WITHDRAWN_EVENT = "service.grant.withdrawn"
REVOKED = "revoked"
EXPIRED = "expired"
CREDENTIAL_CLEARED = "credential-cleared"
GRANTOR_DEVICE_GONE = "grantor-device-gone"
LEFT_ORG = "left-org"
NOT_ORG_MEMBER = "not-org-member"
ORG_DELETED = "org-deleted"
GRANT_REMOVED = "grant-removed"
GRANTS_DIR = SERVICE_GRANTS_DIR
PERIODIC_BUDGET_SECONDS = 2.0
_COMPONENT = "service"
_UNKNOWN = object()


@dataclass(frozen=True, slots=True)
class Snapshot:
    """What the grants give this device right now."""

    grants: tuple[DerivedGrant, ...] = ()
    devices: tuple[ProtectedDevice, ...] = ()
    pending_origins: frozenset[ServiceGrantOrigin] = frozenset()
    unknown_grantors: frozenset[tuple[str, str]] = frozenset()
    unknown_orgs: frozenset[str] = frozenset()

    def entries(self) -> tuple[DerivedEntry, ...]:
        return tuple(
            DerivedEntry(
                grant.name, alternative_name(grant.name, grant.grantor), grant.entry,
                grant.origin,
            )
            for grant in self.grants
        )


@dataclass(slots=True)
class _OrgAnswer:
    """One org's last complete answer, with the fingerprint it answers for.

    ``expires_at_ms`` is the earliest expiry among the grants this answer
    derives from: an expiring grant changes nothing in the directory, so the
    answer is re-read when that moment passes even though the fingerprint is
    the same. ``unknown`` names the grantors this answer could not read and
    had no earlier answer for: their Key entries are not withdrawn.
    ``pending`` holds effective grants blocked on a specific device body.
    Their origins can preserve existing state while no verified entry is available.
    ``ended`` maps the grant ids this org holds that are revoked or expired
    to which of the two, and ``deleted`` says the org is marked deleted; both
    only explain a withdrawal.
    """

    fingerprint: object = _UNKNOWN
    wanted: tuple[tuple[DerivedGrant, ProtectedDevice], ...] = ()
    rejected: tuple[Rejection, ...] = ()
    expires_at_ms: int | None = None
    unknown: frozenset[str] = frozenset()
    ended: tuple[tuple[ServiceGrantOrigin, str], ...] = ()
    deleted: bool = False
    pending: dict[ServiceGrantOrigin, StoredServiceGrant] = field(default_factory=dict)

    def expired(self, now_ms: int) -> bool:
        return self.expires_at_ms is not None and self.expires_at_ms <= now_ms

    def unexpired(self, now_ms: int) -> _OrgAnswer:
        """The same answer without the grants that have expired since it was read."""

        if not self.expired(now_ms):
            return self
        wanted = tuple(
            pair for pair in self.wanted
            if pair[0].stored.grant.expires_at_ms is None or pair[0].stored.grant.expires_at_ms > now_ms
        )
        pending = {
            origin: stored for origin, stored in self.pending.items()
            if stored.grant.expires_at_ms is None or stored.grant.expires_at_ms > now_ms
        }
        lapsed = tuple((pair[0].origin, EXPIRED) for pair in self.wanted if pair not in wanted)
        lapsed += tuple((origin, EXPIRED) for origin in self.pending.keys() - pending.keys())
        return _OrgAnswer(
            self.fingerprint, wanted, self.rejected, _earliest(wanted, pending.values()),
            self.unknown, self.ended + lapsed, self.deleted, pending,
        )


@dataclass(slots=True)
class _KeyPass:
    states: dict[ServiceGrantOrigin, tuple[str, str | None]] = field(default_factory=dict)
    rejected: list[Rejection] = field(default_factory=list)
    received: list[tuple[str, str, str, str]] = field(default_factory=list)
    withdrawn: list[ServiceGrantOrigin] = field(default_factory=list)


class GrantConsumer:
    """Derive service-connect entries and Key entries from the grants addressed to this device."""

    def __init__(
        self,
        *,
        orgfs: OrgFs | None,
        home: Path,
        state_dir: Path,
        owner: str | None,
        device_id: str | None,
        now_ms: Callable[[], int] | None = None,
        logger: Callable[..., None] | None = None,
        open_credential: Callable[..., bytes] | None = None,
        monotonic: Callable[[], float] | None = None,
        invalid_devices: InvalidDeviceQuarantine | None = None,
    ) -> None:
        self._fs = orgfs
        self._store = None if orgfs is None else OrgFsDirectoryStore(orgfs, invalid_devices=invalid_devices)
        self._home = Path(home).absolute()
        self._state_dir = Path(state_dir).absolute()
        self._owner = bare_owner_or_none(owner)
        self._device_id = device_id
        self._now = now_ms or (lambda: time.time_ns() // 1_000_000)
        self._monotonic = monotonic or time.monotonic
        self._logger = logger
        self._open_credential = open_credential
        self._ledger = Ledger(self._home / LEDGER_RELPATH)
        self._lock = threading.RLock()
        self._snapshot = Snapshot()
        self._answers: dict[str, _OrgAnswer] = {}
        self._reported: set[tuple[str, str, str, str]] = set()
        self._name_conflicts: set[ServiceGrantOrigin] = set()
        self._contested: frozenset[str] = frozenset()
        self._limited: dict[str, tuple[object, str]] = {}
        self._grantor_limits: dict[tuple[str, str], str] = {}
        self._offered: set[ServiceGrantOrigin] = set()

    @property
    def active(self) -> bool:
        """Whether this home can prove who it is; otherwise nothing is derived, not even "@members"."""

        return self._store is not None and bool(self._owner) and bool(self._device_id)

    @property
    def has_key_ownership(self) -> bool:
        """Whether ownership or pending publication requires recipient maintenance."""

        return self.active and bool(self._ledger.rows or self._ledger.publications)

    def refresh(self) -> None:
        """Re-derive; bounded, never raises, and keeps the last snapshot on failure."""

        if not self.active:
            with self._lock:
                self._snapshot = Snapshot()
                self._offered.clear()
            return
        try:
            self._refresh()
        except Exception:
            return

    def _refresh(self) -> None:
        with self._lock:
            left = set(read_left_orgs(self._home))
            known = list(self._store.orgs())
            answers = {
                org: self._answer_for(org)
                for org in known
                if org not in left and self._store.is_member(org, canonical_user_uri(self._owner))
            }
            self._answers = answers
            items, devices, contested = assemble(answer.wanted for answer in answers.values())
            held = [grant for grant in items if grant.device_id in self._contested]
            items = tuple(grant for grant in items if grant.device_id not in self._contested)
            rejected = [
                *contested,
                *(Rejection(grant.org, grant.grant_id, grant.grantor, DEVICE_CONFLICT) for grant in held),
                *(item for answer in answers.values() for item in answer.rejected),
            ]
            unknown_orgs = frozenset(org for org, answer in answers.items() if answer.fingerprint is _UNKNOWN)
            unknown_grantors = frozenset((org, grantor) for org, answer in answers.items() for grantor in answer.unknown)
            pending = {origin: stored for answer in answers.values() for origin, stored in answer.pending.items()}
            pending_keys = {origin for origin, stored in pending.items() if stored.grant.credential is not None}
            keys = self._pass_keys(items, not unknown_orgs, unknown_grantors, pending_keys)
            grants = tuple(
                grant.with_key_state(*keys.states.get(grant.origin, (KEY_NONE, None)))
                if grant.has_credential
                else grant
                for grant in items
            )
            pending_origins = frozenset(pending)
            self._snapshot = Snapshot(grants, tuple(devices.values()), pending_origins, unknown_grantors, unknown_orgs)
            self._name_conflicts.intersection_update(grant.origin for grant in grants)
            withdrawn = self._withdrawals(items, keys.withdrawn, rejected, answers, left, set(known), pending_origins)
            self._report(sorted({*rejected, *keys.rejected}, key=_order), keys.received, withdrawn)

    def _withdrawals(
        self,
        items: tuple[DerivedGrant, ...],
        released: list[ServiceGrantOrigin],
        rejected: list[Rejection],
        answers: dict[str, _OrgAnswer],
        left: set[str],
        known: set[str],
        pending: frozenset[ServiceGrantOrigin],
    ) -> list[tuple[str, str, str, str]]:
        offered = {grant.origin: grant for grant in items}
        gone = self._offered.difference(offered, pending).union(released)
        self._offered = set(offered) | self._offered.intersection(pending)
        stopped: dict[ServiceGrantOrigin, str] = {}
        for item in rejected:
            stopped.setdefault(ServiceGrantOrigin(item.org, item.grantor, item.grant_id), item.reason)
        withdrawn = []
        for origin in sorted(gone):
            org, grant_id, grantor = origin.org, origin.grant_id, origin.grantor
            if origin in self._ledger.rows:
                continue
            if org in left:
                reason = LEFT_ORG
            elif org not in answers:
                reason = NOT_ORG_MEMBER if org in known else ORG_DELETED
            elif answers[org].deleted:
                reason = ORG_DELETED
            elif origin in dict(answers[org].ended):
                reason = dict(answers[org].ended)[origin]
            elif origin in stopped:
                found = stopped[origin]
                reason = GRANTOR_DEVICE_GONE if found == DEVICE_UNKNOWN else found
            elif origin in offered:
                reason = CREDENTIAL_UNOPENABLE if offered[origin].has_credential else CREDENTIAL_CLEARED
            else:
                reason = GRANT_REMOVED
            withdrawn.append((org, grant_id, grantor, reason))
        return withdrawn

    def _answer_for(self, org: str) -> _OrgAnswer:
        previous = self._answers.get(org)
        try:
            fingerprint = _fingerprint(self._fs, org)
        except Exception:
            return previous if previous is not None else _OrgAnswer()
        if previous is not None and previous.fingerprint == fingerprint and not previous.expired(self._now()):
            return previous
        kept = previous.unexpired(self._now()) if previous is not None else _OrgAnswer()
        stopped = self._limited.get(org)
        if stopped is not None and stopped[0] == fingerprint:
            return kept
        try:
            answer, limited = self._load(org, fingerprint, previous)
        except GrantScanLimited as error:
            if stopped is None or stopped[1] != error.reason:
                self._emit("warn", SCAN_LIMITED_EVENT, org=org, phase="periodic", reason=error.reason)
            self._limited[org] = (fingerprint, error.reason)
            return kept
        except Exception:
            return previous if previous is not None else _OrgAnswer()
        self._limited.pop(org, None)
        self._note_grantor_limits(org, limited)
        return answer

    def _load(
        self, org: str, fingerprint: object, previous: _OrgAnswer | None
    ) -> tuple[_OrgAnswer, dict[str, str]]:
        assert self._store is not None and self._fs is not None
        assert self._owner is not None and self._device_id is not None
        now = self._now()
        if self._store.org_state(org) == "deleted":
            return _OrgAnswer(fingerprint, deleted=True), {}
        limits = ScanLimits(
            self._fs,
            deadline=self._monotonic() + PERIODIC_BUDGET_SECONDS,
            max_documents=MAX_GRANTOR_GRANT_DOCUMENTS,
            max_bytes=GRANTOR_READ_BYTES_LIMIT,
            max_grantors=MAX_ORG_GRANTORS,
            clock=self._monotonic,
        )
        scan = scan_org_service_grants(self._store, org, limits)
        devices, status = self._store.scan_devices(org)
        pending_devices = {
            (bare_owner_or_none(item["owner"]), item["deviceId"])
            for item in status["contentPending"]
        }
        pending_answers = {
            (grant.grantor, grant.grant_id): (grant, device)
            for grant, device in (previous.wanted if previous is not None else ())
            if (grant.grantor, grant.device_id) in pending_devices
        }
        wanted, rejected = derive_org(
            scan.grants,
            devices,
            owner=self._owner,
            device_id=self._device_id,
            now_ms=now,
            pending_answers=pending_answers,
        )
        missing_devices = {
            ServiceGrantOrigin(item.org, item.grantor, item.grant_id)
            for item in rejected if item.reason == DEVICE_UNKNOWN
        }
        pending = {}
        for stored in scan.grants:
            origin = ServiceGrantOrigin(stored.org, stored.grantor, stored.grant.grant_id)
            service = stored.grant.service
            if origin in missing_devices and service is not None and (stored.grantor, service.device_id) in pending_devices:
                pending[origin] = stored
        ended = tuple(
            (
                ServiceGrantOrigin(stored.org, stored.grantor, stored.grant.grant_id),
                REVOKED if stored.grant.revoked_at_ms is not None else EXPIRED,
            )
            for stored in scan.grants
            if stored.grant.revoked_at_ms is not None
            or (stored.grant.expires_at_ms is not None and stored.grant.expires_at_ms <= now)
        )
        unknown: frozenset[str] = frozenset()
        if scan.limited:
            base = previous.unexpired(now) if previous is not None else _OrgAnswer()
            if base.fingerprint is _UNKNOWN:
                unknown = frozenset(scan.limited)
            else:
                wanted = (*wanted, *(pair for pair in base.wanted if pair[0].grantor in scan.limited))
                rejected = (*rejected, *(item for item in base.rejected if item.grantor in scan.limited))
                pending.update({origin: stored for origin, stored in base.pending.items() if origin.grantor in scan.limited})
                unknown = frozenset(grantor for grantor in scan.limited if grantor in base.unknown)
        answer = _OrgAnswer(
            fingerprint, wanted, rejected, _earliest(wanted, pending.values()), unknown, ended, pending=pending,
        )
        return answer, scan.limited

    def _note_grantor_limits(self, org: str, limited: dict[str, str]) -> None:
        for grantor, reason in sorted(limited.items()):
            if self._grantor_limits.get((org, grantor)) != reason:
                self._emit("warn", SCAN_LIMITED_EVENT, org=org, phase="periodic", reason=reason, grantor=grantor)
        for key in [key for key in self._grantor_limits if key[0] == org and key[1] not in limited]:
            del self._grantor_limits[key]
        self._grantor_limits.update({(org, grantor): reason for grantor, reason in limited.items()})

    def _pass_keys(
        self,
        items: tuple[DerivedGrant, ...],
        settled: bool,
        unknown: Collection[tuple[str, str]],
        pending_devices: Collection[ServiceGrantOrigin],
    ) -> _KeyPass:
        keys = _KeyPass()
        pending = self._ledger.recover_publications(self._home)
        openable: dict[ServiceGrantOrigin, DerivedGrant] = {}
        for item in items:
            if not item.has_credential:
                continue
            if can_open_grant_credential(
                item.stored,
                recipient_owner=self._owner,
                recipient_device_id=self._device_id,
                now_ms=self._now(),
            ):
                openable[item.origin] = item
        if settled:
            finished = []
            for key, row in tuple(self._ledger.rows.items()):
                if key in openable or key in pending or key in pending_devices or (row.org, row.grantor) in unknown:
                    continue
                if withdraw_entry(row, self._home) != "retry":
                    self._ledger.release(key)
                    finished.append(row)
            if finished and self._ledger.save():
                keys.withdrawn.extend(row.key for row in finished)
            else:
                for row in finished:
                    self._ledger.claim(row)
        for key, item in openable.items():
            if key in pending:
                keys.rejected.append(Rejection(item.org, item.grant_id, item.grantor, KEY_UNAVAILABLE))
                keys.states[key] = (KEY_UNAVAILABLE_STATE, None)
                continue
            outcome = sync_entry(item, self._ledger, self._opener(), self._home)
            if outcome.rejection is not None:
                keys.rejected.append(outcome.rejection)
            if outcome.stored:
                keys.states[key] = (KEY_GRANTED, outcome.entry_id)
                if outcome.written:
                    keys.received.append((item.org, item.grant_id, item.grantor, outcome.entry_id))
            else:
                keys.states[key] = (KEY_UNAVAILABLE_STATE, None)
        return keys

    def _opener(self) -> Callable[[Any], bytes]:
        if self._open_credential is not None:
            return self._open_credential
        return lambda stored: default_opener(
            stored,
            home=self._home,
            state_dir=self._state_dir,
            owner=self._owner,
            device_id=self._device_id,
        )

    def _report(
        self,
        rejected: list[Rejection],
        received: list[tuple[str, str, str, str]],
        withdrawn: Collection[tuple[str, str, str, str]] = (),
    ) -> None:
        for org, grant_id, grantor, reason in withdrawn:
            self._emit("info", WITHDRAWN_EVENT, org=org, grantId=grant_id, grantor=grantor, reason=reason)
        current = {(item.org, item.grant_id, item.grantor, item.reason) for item in rejected}
        for key in sorted(current - self._reported):
            self._emit("warn", REJECTED_EVENT, org=key[0], grantId=key[1], grantor=key[2], reason=key[3])
        self._reported = current
        for org, grant_id, grantor, entry_id in sorted(received):
            self._emit("info", RECEIVED_EVENT, org=org, grantId=grant_id, grantor=grantor, entryId=entry_id)
        self._ledger.save()

    def _emit(self, level: str, event: str, **fields: Any) -> None:
        if self._logger is not None:
            try:
                self._logger(level, _COMPONENT, event, **fields)
            except Exception:
                pass

    def entries(self) -> tuple[DerivedEntry, ...]:
        return self._snapshot.entries()

    def catalog_entries(
        self,
    ) -> tuple[
        tuple[DerivedEntry, ...], frozenset[ServiceGrantOrigin], frozenset[tuple[str, str]], frozenset[str],
    ]:
        snapshot = self._snapshot
        return snapshot.entries(), snapshot.pending_origins, snapshot.unknown_grantors, snapshot.unknown_orgs

    def devices(self) -> tuple[ProtectedDevice, ...]:
        return self._snapshot.devices

    def grant_origins(self) -> tuple[ServiceGrantOrigin, ...]:
        """Read the effective grants' origins without refreshing anything."""

        with self._lock:
            return tuple(grant.origin for grant in self._snapshot.grants)

    def owns_entry(self, entry_id: str) -> bool:
        """Whether the ledger still claims this entry for some grant."""

        with self._lock:
            return any(row.entry_id == entry_id for row in self._ledger.rows.values())

    def unresolved(self, origins: tuple[ServiceGrantOrigin, ...]) -> None:
        with self._lock:
            current = set(origins).intersection(grant.origin for grant in self._snapshot.grants)
            new_origins = current - self._name_conflicts
            self._name_conflicts = current
            for origin in sorted(new_origins):
                self._emit("warn", REJECTED_EVENT, **origin.to_json(), reason=NAME_CONFLICT)

    def contested(self, device_ids: tuple[str, ...]) -> None:
        with self._lock:
            if frozenset(device_ids) == self._contested:
                return
            self._contested = frozenset(device_ids)
            self.refresh()


def _order(rejection: Rejection) -> tuple[str, str, str, str]:
    return (rejection.org, rejection.grant_id, rejection.grantor, rejection.reason)


def _earliest(
    wanted: Collection[tuple[DerivedGrant, ProtectedDevice]], pending: Collection[StoredServiceGrant],
) -> int | None:
    grants = (*(item.stored for item, _device in wanted), *pending)
    return min(
        (stored.grant.expires_at_ms for stored in grants if stored.grant.expires_at_ms is not None),
        default=None,
    )


def _fingerprint(fs: OrgFs, org: str) -> tuple[object, ...]:
    name = org_space_name(org)
    matches = [space for space in fs.spaces() if space.name == name]
    if len(matches) != 1:
        raise OrgFsError("unknown-space", {"org": org, "space": name})
    space_id = matches[0].space_id
    try:
        meta = fs.stat(space_id, ORG_META_DOC)
        org_meta: tuple[object, ...] = (meta.node_id, meta.version, meta.size)
    except OrgFsError as error:
        if error.code != "unknown-doc":
            raise
        org_meta = ()
    return (
        _tree(fs, space_id, GRANTS_DIR),
        _tree(fs, space_id, DIRECTORY_DIR),
        org_meta,
        matches[0].owner,
    )


def _tree(fs: OrgFs, space_id: str, path: str) -> tuple[object, ...]:
    try:
        nodes = fs.listdir(space_id, path, recursive=True)
    except OrgFsError as error:
        if error.code == "unknown-doc":
            return ()
        raise
    return tuple(
        (node.path, node.node_id, node.version, node.size, node.deleted, node.content_state)
        for node in sorted(nodes, key=lambda node: node.path)
    )


__all__ = ["RECEIVED_EVENT", "REJECTED_EVENT", "GrantConsumer", "Snapshot"]
