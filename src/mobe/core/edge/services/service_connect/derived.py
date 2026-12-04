# Decision notes (service grant recipient side, 2026-11-26):
# - A derived source contributes catalog entries and protected devices the way
#   a hand-placed catalog entry plus a protected record would, without either
#   being written: the source re-derives them from the org directory and keeps
#   the result in memory only.
# - Source precedence is fixed and the existing rule is untouched: a
#   hand-placed OrgFS entry beats a shipped declaration, and both beat a
#   derived entry. A derived entry that collides with an occupied service name
#   takes its alternative name; one that still collides is not merged at all,
#   and the source is told so it can report the grant.
# - Two derived devices that disagree about one device id would be a
#   conflict with no fair winner: the source never contributes both (it
#   rejects every grant that depends on such a device instead).
# - Recipient side fix (2026-11-27): a hand-placed protected device and a
#   derived device with the same device id are one device only when they
#   agree about server public key, address and generation; then the
#   hand-placed one is used, as before. When they disagree, neither silently
#   wins: the derived device is dropped, the hand-placed record keeps serving
#   its own entries, and the source is told the contested ids so it rejects
#   every grant that depends on them. The seam tells the source on every read
#   of the access snapshot (an empty answer included, also with no record),
#   so a conflict that is resolved lets the grants back in. The source's own
#   device list stays the full candidate list: the seam is the only judge.
# - A derived entry only stands in for a home whose protected record is
#   missing. A record that exists but cannot be read or validated keeps
#   failing closed, exactly as before. With no record and a source, the
#   access snapshot is the derived devices even when there are none: an
#   empty one still lets a reconciliation withdraw the connections whose
#   grants are gone, where "no protected record" alone would stop earlier.
# - Catalog assignment carries the grant's immutable origin. The manager
#   restores a derived connection from that origin even if its catalog alias
#   changes, using the saved mapping name and port.
# - No event name is added to the frozen service.connect.* set: a failing
#   source is diagnosed by the source itself, and service-connect only makes
#   sure one failure does not stop reconciliation.
# - Without a source nothing changes: every function takes the source as an
#   argument and answers "nothing to do" for None, so a manager constructed
#   the old way behaves exactly as before.
# - Recipient side fix (2026-11-27): the alternative name always differs from
#   the name and is a valid service name. ``<name>-<grantor slug>`` is kept
#   when it fits; otherwise the name is shortened to make room for a suffix
#   of at most 16 characters. A grantor with no slug character gets an
#   8-hex-digit SHA-256 digest of its owner instead, and a shortened name
#   that would read back as the name itself falls back to that digest.
"""Second source for service-connect: entries and devices derived from grants."""

from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Protocol

from mobe.core.runtime.agent.desired_state import ServiceGrantOrigin

from .models import AccessSnapshot, CatalogEntry, ProtectedDevice, RegistrySnapshot


_SLUG = re.compile(r"[^a-z0-9_-]+")
_NAME_LIMIT = 63
_SUFFIX_LIMIT = 16
_DIGEST_LENGTH = 8


class DerivedSource(Protocol):
    """What service-connect needs from a second, non-persistent source."""

    def refresh(self) -> None:
        """Re-derive after the directory changed; bounded, and never raises."""

    def catalog_entries(
        self,
    ) -> tuple[
        tuple[DerivedEntry, ...], frozenset[ServiceGrantOrigin], frozenset[tuple[str, str]], frozenset[str],
    ]:
        """Read entries, pending origins, unknown grantor pairs, and unknown orgs from one snapshot."""
        ...

    def devices(self) -> tuple[ProtectedDevice, ...]:
        """The protected devices this source currently contributes."""

    def grant_origins(self) -> Collection[ServiceGrantOrigin]:
        """Current grant-derived origins, read without refreshing."""
        ...

    def unresolved(self, origins: tuple[ServiceGrantOrigin, ...]) -> None:
        """Report all grant origins whose names are both taken in this allocation."""

    def contested(self, device_ids: tuple[str, ...]) -> None:
        """Device ids on which a hand-placed record disagrees with this source, now."""


@dataclasses.dataclass(frozen=True, slots=True)
class DerivedEntry:
    """One derived catalog entry with the name it takes when its own is occupied."""

    name: str
    alternative: str
    entry: CatalogEntry
    origin: ServiceGrantOrigin


def alternative_name(name: str, grantor: str) -> str:
    """``<name>-<grantor>`` as a valid service name that always differs from ``name``."""

    digest = hashlib.sha256(grantor.encode("utf-8", "surrogatepass")).hexdigest()[:_DIGEST_LENGTH]
    slug = _SLUG.sub("-", grantor.lower()).strip("-")
    for suffix in (slug, digest):
        if not suffix:
            continue
        if len(name) + 1 + len(suffix) <= _NAME_LIMIT:
            return f"{name}-{suffix}"
        suffix = suffix[:_SUFFIX_LIMIT].rstrip("-") or digest
        shortened = f"{name[: _NAME_LIMIT - 1 - len(suffix)]}-{suffix}"
        if shortened != name:
            return shortened
    return name[:-1] + ("0" if name[-1] != "0" else "1")


def grant_statuses(
    source: DerivedSource | None,
    catalog_origins: Mapping[str, ServiceGrantOrigin],
    binding_origins: Collection[ServiceGrantOrigin | None],
) -> dict[ServiceGrantOrigin, dict[str, object]]:
    """Join current catalog names and live bindings by their full grant origin."""

    if source is None:
        return {}
    names = {origin: name for name, origin in catalog_origins.items()}
    statuses = {}
    for origin in source.grant_origins():
        name = names.get(origin)
        statuses[origin] = {"serviceName": name, "connected": name is not None and origin in binding_origins}
    return statuses


def merge_entries(snapshot: RegistrySnapshot, source: DerivedSource) -> RegistrySnapshot:
    """Add derived entries and their origins under the fixed catalog precedence."""

    entries = {entry.name: entry for entry in snapshot.entries}
    unresolved: list[ServiceGrantOrigin] = []
    origins: dict[str, ServiceGrantOrigin] = {}
    derived, pending_origins, unknown_grantors, unknown_orgs = source.catalog_entries()
    for item in derived:
        name = next((value for value in (item.name, item.alternative) if value not in entries), None)
        if name is None:
            unresolved.append(item.origin)
            continue
        entries[name] = dataclasses.replace(item.entry, name=name)
        origins[name] = item.origin
    source.unresolved(tuple(unresolved))
    return dataclasses.replace(
        snapshot, entries=tuple(entries[key] for key in sorted(entries)), grant_origins=origins,
        pending_grant_origins=pending_origins, unknown_grantors=unknown_grantors, unknown_orgs=unknown_orgs,
    )


def _shape(device: ProtectedDevice) -> tuple[object, ...]:
    return (device.server_public, device.address, device.generation)


def with_derived_devices(access: AccessSnapshot, source: DerivedSource) -> AccessSnapshot:
    """Hand-placed devices plus the derived ones that agree with them.

    A derived device whose id a hand-placed record already names is used
    only through that record, and only when both agree; a disagreeing one is
    dropped and the source is told its id.
    """

    devices = {device.device_id: device for device in access.devices}
    contested: set[str] = set()
    added: dict[str, ProtectedDevice] = {}
    for device in source.devices():
        placed = devices.get(device.device_id)
        if placed is None:
            added.setdefault(device.device_id, device)
        elif _shape(placed) != _shape(device):
            contested.add(device.device_id)
    source.contested(tuple(sorted(contested)))
    if not added:
        return access
    return AccessSnapshot(access.catalog_trust, (*access.devices, *added.values()))


def record_absent(path: Path) -> bool:
    """Whether the protected record is definitely missing (not merely unreadable)."""

    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def derived_access(source: DerivedSource | None, path: Path) -> AccessSnapshot | None:
    """The access snapshot of a home with no protected record, when a source is configured.

    ``None`` whenever there is no source or the record exists (whatever its
    state): the caller then keeps the existing fail-closed verdict. With a
    source and no record the answer is the derived devices, even when there
    are none: an empty snapshot lets reconciliation reach the loop that
    withdraws connections whose grant is gone, instead of stopping at "no
    protected record" and leaving them failed forever.
    """

    if source is None or not record_absent(path):
        return None
    source.contested(())
    return AccessSnapshot(None, source.devices())


def entry_for_origin(
    catalog: RegistrySnapshot, name: str, origin: ServiceGrantOrigin | None,
) -> CatalogEntry | None:
    """Resolve the saved authority, keeping the mapping name if its catalog alias changed."""

    if catalog.grant_origins.get(name) == origin:
        return catalog.find(name)
    if origin is not None:
        alias = next((alias for alias, value in catalog.grant_origins.items() if value == origin), None)
        if alias is not None:
            return dataclasses.replace(catalog.entry(alias), name=name)
    return None


def refresh_quietly(source: DerivedSource | None) -> None:
    """Run the source's maintenance; one failure must not stop the caller."""

    if source is None:
        return
    try:
        source.refresh()
    except Exception:
        pass


__all__ = [
    "DerivedEntry",
    "DerivedSource",
    "alternative_name",
    "derived_access",
    "entry_for_origin",
    "merge_entries",
    "record_absent",
    "refresh_quietly",
    "with_derived_devices",
]
