# Decision notes (Org Cell roster, 2026-12-04):
# - The bound directory space provides seats on both owner and replica reads.
# - The owner's Cell can supply metadata for an exact uid already on that roster.
# - Legacy names resolve through the serving home's committed account binding.
# - A directory device must match an active row in the ready bound Tailnet.
"""Owner org-cell persistence and OrgFS membership projection."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any

from mobe.core.domain.cells.model import (
    Cell,
    CellBinding,
    CellMember,
    CellPermissions,
    CellScope,
)
from mobe.core.domain.cells.org.params import MAX_ORG_MEMBERS
from mobe.core.domain.cells.ports import CellRuntimePort, CellSpec
from mobe.core.edge.services.forwarding.membership.hardening.left_orgs import read_left_orgs
from mobe.core.domain.cells.kinds.org.cell_actor.sub_org import (
    compute_sub_org_roster_status,
    read_sub_org_cell_binding,
    resolve_org_parent_param,
    verify_parent_chain_confirmed_member,
)
from mobe.core.domain.cells.kinds.org.document import is_person_name
from mobe.core.domain.cells.kinds.org.network.lifecycle.binding import NETWORK_STATUS_PROBE_SECONDS
from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError
from mobe.identity import (
    ORG_META_DOC,
    IdentityRecordError,
    normalize_issuer,
    org_from_space_name,
    org_space_name,
    read_device_record,
    read_home_binding,
)
from mobe.kernel import (
    canonical_user_uri,
    is_device_id_segment,
    is_user_id_segment,
    keyed_cell_id,
)


@dataclass(frozen=True, slots=True)
class OrgMemberWrite:
    """Validated owner-side mutation payload for one ``org`` cell member."""

    uid_ref: str
    username: str
    role: str = "member"
    invited_by: str | None = None
    joined_at_ms: int | None = None
    devices: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class OrgRosterMember:
    """A directory member, with a uid when the principal can be resolved."""

    uid_ref: str | None
    username: str
    role: str
    invited_by: str | None
    joined_at_ms: int | None
    devices: tuple[dict[str, Any], ...]
    in_parent: bool = True


@dataclass(frozen=True, slots=True)
class OrgCellRoster:
    """Org member roster snapshot with explicit mutability and authority source."""

    org: str
    space_id: str | None
    role: str | None
    writable: bool
    source: str
    members: tuple[OrgRosterMember, ...]
    cell_id: str | None = None
    parent_org: str | None = None
    tailnet_id: str | None = None
    out_of_parent_members: tuple[str, ...] = ()
    parent_missing: bool = False


@dataclass(frozen=True, slots=True)
class OrgOwnership:
    """Resolved local org space id, role, cell authority and write permission."""

    org: str
    space_id: str | None
    role: str | None
    authority: str | None
    writable: bool


def _now_ms() -> int:
    return int(time.time() * 1000)


def _local_authority(app: Any) -> str | None:
    user_id = getattr(app, "user_id", None)
    if not isinstance(user_id, str) or not user_id.strip():
        return None
    uid_ref = f"u.{user_id.strip()}"
    if not is_user_id_segment(uid_ref):
        return None
    return canonical_user_uri(uid_ref)


def _person_name_of(app: Any) -> str:
    raw = str(getattr(app, "owner", "") or "").strip()
    if raw.startswith("user:"):
        return raw.removeprefix("user:").strip()
    return raw


def _orgfs_facade(app: Any) -> Any | None:
    getter = getattr(app, "_require_orgfs_runtime", None)
    if not callable(getter):
        return None
    try:
        runtime = getter()
    except Exception:  # noqa: BLE001 - fake or stopped apps may lack orgfs
        return None
    return getattr(runtime, "facade", None)


def _find_org_space(fs: Any, org: str) -> Any | None:
    try:
        target = org_space_name(org)
    except ValueError:
        return None
    try:
        spaces = [space for space in fs.spaces() if space.name == target]
    except (OrgFsError, ValueError):
        return None
    return spaces[0] if len(spaces) == 1 else None


def _directory_roles(fs: Any, space_id: str, owner: str) -> dict[str, str]:
    roles = {owner.removeprefix("user:"): "owner"}
    for member in fs.members(space_id):
        if member.space_id == space_id and member.mode in {"ro", "rw"}:
            roles.setdefault(member.user.removeprefix("user:"), "member")
    return roles


def _local_role(
    authority: str | None, bindings: Mapping[str, str], roles: Mapping[str, str],
) -> str | None:
    if authority is None:
        return None
    local_roles = {roles.get(principal) for principal in (*bindings, authority.removeprefix("user:"))}
    if "owner" in local_roles:
        return "owner"
    return "member" if "member" in local_roles else None


def _left_org_set(app: Any) -> set[str]:
    home = getattr(app, "mobe_home", None)
    if not home:
        return set()
    try:
        return set(read_left_orgs(Path(home)))
    except OSError:
        return set()


def _org_meta_deleted(fs: Any, space_id: str) -> bool:
    for doc_path in (ORG_META_DOC, "org-meta.json"):
        try:
            raw = fs.read_text(space_id, doc_path)
            text = raw[0] if isinstance(raw, tuple) else raw
        except (OrgFsError, ValueError):
            continue
        if '"deleted"' in text:
            return True
    return False


def _is_org_space_name(name: str) -> bool:
    return name.startswith("group-") and not name.endswith("-acl")


def list_live_org_names(app: Any) -> list[str]:
    """Local non-left, non-deleted org names present on the node's OrgFS."""

    fs = _orgfs_facade(app)
    if fs is None:
        return []
    left = _left_org_set(app)
    orgs: list[str] = []
    try:
        spaces = fs.spaces()
    except (OrgFsError, ValueError):
        return []
    for space in spaces:
        if not _is_org_space_name(space.name):
            continue
        org = org_from_space_name(space.name)
        if org is None or org in left or _org_meta_deleted(fs, space.space_id):
            continue
        orgs.append(org)
    return sorted(orgs)


def org_ownership(app: Any, org: str) -> OrgOwnership:
    """Resolve space id, role and owner writeability for *org*."""

    authority = _local_authority(app)
    if org in _left_org_set(app):
        return OrgOwnership(org=org, space_id=None, role=None, authority=authority, writable=False)
    fs = _orgfs_facade(app)
    if fs is None:
        return OrgOwnership(org=org, space_id=None, role=None, authority=authority, writable=False)
    space = _find_org_space(fs, org)
    if space is None or _org_meta_deleted(fs, space.space_id):
        return OrgOwnership(org=org, space_id=None, role=None, authority=authority, writable=False)
    bindings = _local_legacy_binding(app, authority)
    role = _local_role(authority, bindings, {space.owner.removeprefix("user:"): "owner"})
    if role is None:
        try:
            roles = _directory_roles(fs, space.space_id, space.owner)
            role = _local_role(authority, bindings, roles)
        except (OrgFsError, ValueError):
            role = None
    writable = role == "owner"
    return OrgOwnership(
        org=org,
        space_id=space.space_id,
        role=role,
        authority=authority,
        writable=writable,
    )


def _owner_cell_runtime(app: Any) -> CellRuntimePort | None:
    if getattr(app, "state_dir", None) is None:
        return None
    if _local_authority(app) is None:
        return None
    if _orgfs_facade(app) is None:
        return None
    from mobe.core.app.composition.cells import cell_runtime

    return cell_runtime(app)


def _issuer_of(runtime: CellRuntimePort, app: Any) -> str:
    issuer = getattr(runtime.identity, "issuer", None)
    if isinstance(issuer, str) and issuer.strip():
        return issuer.strip()
    raw = getattr(app, "user_issuer", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return "local"


def _local_device_entries(app: Any, *, now_ms: int) -> list[dict[str, Any]]:
    home = getattr(app, "mobe_home", None)
    if not home:
        return []
    try:
        record = read_device_record(Path(home))
    except (OSError, ValueError):
        return []
    if record is None or not record.device_uid:
        return []
    device_uid = _device_segment(record.device_uid)
    if not is_device_id_segment(device_uid):
        return []
    entry = {
        "deviceUid": device_uid,
        "keyId": None,
        "publicKey": None,
        "verifiedAtMs": now_ms,
    }
    if record.client_public and record.server_public:
        entry["masterPublic"] = record.client_public
        entry["serverPublic"] = record.server_public
    return [entry]


def _device_segment(raw: str) -> str:
    if is_device_id_segment(raw):
        return raw
    if len(raw) == 32:
        return f"d.{raw.lower()}"
    return raw


def _normalize_devices(
    raw_devices: tuple[Mapping[str, Any], ...],
    *,
    now_ms: int,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_devices:
        if not isinstance(item, Mapping):
            raise OrgNetworkError("MEMBER_CONFLICT", "device entry must be an object")
        uid = _device_segment(str(item.get("deviceUid") or ""))
        key_id = item.get("keyId")
        public_key = item.get("publicKey")
        master_public = item.get("masterPublic")
        server_public = item.get("serverPublic")
        if (master_public is None) != (server_public is None):
            raise OrgNetworkError("MEMBER_CONFLICT", "master/server public keys must be paired")
        if master_public is not None:
            if (not isinstance(master_public, str) or not master_public.strip()
                    or not isinstance(server_public, str) or not server_public.strip()
                    or master_public == server_public):
                raise OrgNetworkError("MEMBER_CONFLICT", "master/server public keys must be distinct strings")
        verified = item.get("verifiedAtMs")
        verified_ms = int(verified) if isinstance(verified, int) and not isinstance(verified, bool) else now_ms
        if not is_device_id_segment(uid):
            raise OrgNetworkError("MEMBER_CONFLICT", f"invalid device uid {uid!r}")
        if uid in seen:
            raise OrgNetworkError("MEMBER_CONFLICT", f"duplicate device uid {uid!r}")
        seen.add(uid)
        normalized.append(
            {
                "deviceUid": uid,
                "keyId": key_id,
                "publicKey": public_key,
                "verifiedAtMs": verified_ms,
                **({"masterPublic": master_public, "serverPublic": server_public}
                   if master_public is not None else {}),
            }
        )
    return normalized


def lookup_owner_org_cell(
    app: Any, *, org: str, space_id: str | None = None
) -> Cell | None:
    """Return this node's already-loaded owner ``kind='org'`` cell without initializing runtime."""

    if getattr(app, "_cell_runtime_closed", False):
        return None
    runtime = getattr(app, "_cell_runtime", None)
    if runtime is None:
        return None
    ownership = org_ownership(app, org)
    if not ownership.writable or ownership.space_id is None:
        return None
    target_space_id = ownership.space_id if space_id is None else space_id
    if target_space_id != ownership.space_id:
        return None
    identity = getattr(runtime, "identity", None)
    authority = getattr(identity, "authority", None)
    if not isinstance(authority, str) or not authority:
        return None
    cell = runtime.lookup(keyed_cell_id("org", authority, target_space_id))
    if cell is None or cell.retired:
        return None
    return cell


def ensure_owner_org_cell(
    app: Any, *, org: str, space_id: str, parent: str | None = None
) -> Cell | None:
    """Create or return this owner node's ``kind='org'`` cell for *org*."""

    ownership = org_ownership(app, org)
    if not ownership.writable or ownership.space_id != space_id:
        return None
    runtime = _owner_cell_runtime(app)
    if runtime is None:
        return None
    username = _person_name_of(app)
    if not is_person_name(username):
        return None
    authority = runtime.identity.authority
    owner_ref = authority.removeprefix("user:")
    cell_id = keyed_cell_id("org", authority, space_id)
    binding_parent, binding_tailnet = read_sub_org_cell_binding(
        app, runtime=runtime, org=org, space_id=space_id
    )
    existing = runtime.lookup(cell_id)
    if existing is not None and not existing.retired:
        existing_parent = existing.param("org.parent")
        existing_tailnet = existing.param("org.tailnet")
        if parent is not None:
            parent_param, tailnet_id = resolve_org_parent_param(
                app,
                runtime=runtime,
                org=org,
                space_id=space_id,
                parent_org=parent,
                tailnet_hint=binding_tailnet,
            )
            if existing_parent != parent_param or existing_tailnet != tailnet_id:
                raise OrgNetworkError(
                    "ORG_ACTION_NOT_AUTHORIZED",
                    f"org {org!r} cell topology binding is immutable and conflicts with requested parent {parent!r}",
                )
            return existing
        if existing_parent is None:
            if binding_parent is not None or (
                binding_tailnet is not None and binding_tailnet != existing_tailnet
            ):
                raise OrgNetworkError(
                    "ORG_ACTION_NOT_AUTHORIZED",
                    f"org {org!r} top-level cell conflicts with sub-org metadata binding",
                )
            return existing
        if binding_tailnet is not None and binding_tailnet != existing_tailnet:
            raise OrgNetworkError(
                "ORG_ACTION_NOT_AUTHORIZED",
                f"org {org!r} sub-org cell tailnet conflicts with metadata binding",
            )
        if binding_parent is not None:
            parent_space = _find_org_space(_orgfs_facade(app), binding_parent)
            if (
                parent_space is not None
                and isinstance(existing_parent, Mapping)
                and existing_parent.get("directorySpace") != parent_space.space_id
            ):
                raise OrgNetworkError(
                    "ORG_ACTION_NOT_AUTHORIZED",
                    f"org {org!r} sub-org cell parent conflicts with metadata binding",
                )
        return existing
    if (
        parent is not None
        and binding_parent is not None
        and org_space_name(parent) != org_space_name(binding_parent)
    ):
        raise OrgNetworkError(
            "ORG_ACTION_NOT_AUTHORIZED",
            f"org {org!r} parent {parent!r} conflicts with recorded parent {binding_parent!r}",
        )
    effective_parent = parent if parent is not None else binding_parent
    if effective_parent is not None:
        parent_param, tailnet_id = resolve_org_parent_param(
            app,
            runtime=runtime,
            org=org,
            space_id=space_id,
            parent_org=effective_parent,
            tailnet_hint=binding_tailnet,
        )
    else:
        if binding_tailnet is not None and binding_tailnet != space_id:
            raise OrgNetworkError(
                "ORG_ACTION_NOT_AUTHORIZED",
                f"top-level org {org!r} cannot bind non-self tailnet {binding_tailnet!r}",
            )
        parent_param, tailnet_id = None, space_id
    now_ms = _now_ms()
    params: dict[str, Any] = {
        "org.name": org,
        "org.issuer": _issuer_of(runtime, app),
        "org.directorySpace": space_id,
        "org.tailnet": tailnet_id,
        "org.parent": parent_param,
        "org.members": {
            owner_ref: {
                "username": username,
                "joinedAtMs": now_ms,
                "invitedBy": owner_ref,
                "devices": _local_device_entries(app, now_ms=now_ms),
            }
        },
    }
    return runtime.ensure(
        CellSpec(
            kind="org",
            binding=CellBinding.keyed(space_id),
            scope=CellScope.of_org(org),
            name=org,
            members=(CellMember(owner_ref, "owner"),),
            permissions=CellPermissions(),
            params=params,
        )
    )


def _owner_cell_lookup(app: Any, org: str, space_id: str) -> tuple[bool, Cell | None]:
    ownership = org_ownership(app, org)
    if ownership.role != "owner" or ownership.authority is None:
        return False, None
    runtime = _owner_cell_runtime(app)
    if runtime is None:
        return False, None
    cell = runtime.lookup(keyed_cell_id("org", ownership.authority, space_id))
    return True, cell if cell is not None and not cell.retired else None


def owner_org_cell_bound(app: Any, *, org: str, space_id: str) -> bool | None:
    """D5 binding state: ``None`` when this node cannot tell (not the owner, no runtime)."""

    known, cell = _owner_cell_lookup(app, org, space_id)
    return (cell is not None) if known else None


def upsert_owner_org_member(
    app: Any,
    *,
    org: str,
    space_id: str,
    member: OrgMemberWrite,
) -> Cell:
    """Add or update *member* on the owner node's ``org`` cell."""

    runtime = _owner_cell_runtime(app)
    if runtime is None:
        raise OrgNetworkError(
            "ORG_CELL_UNAVAILABLE",
            f"owner cell runtime unavailable for {org}",
            {"org": org},
        )
    cell = ensure_owner_org_cell(app, org=org, space_id=space_id)
    if cell is None:
        raise OrgNetworkError(
            "ORG_CELL_UNAVAILABLE",
            f"owner cell could not be initialized for {org}",
            {"org": org},
        )
    if not is_user_id_segment(member.uid_ref):
        raise OrgNetworkError(
            "ORG_CELL_INVALID_MEMBER",
            f"member uid {member.uid_ref!r} is not a valid user uid segment",
            {"org": org, "uidRef": member.uid_ref},
        )
    username = member.username.removeprefix("user:").strip()
    if not is_person_name(username):
        raise OrgNetworkError(
            "ORG_CELL_INVALID_MEMBER",
            f"member username {member.username!r} is not a valid person name",
            {"org": org, "username": member.username},
        )
    verify_parent_chain_confirmed_member(
        app,
        runtime=runtime,
        org=org,
        space_id=space_id,
        uid_ref=member.uid_ref,
        username=username,
    )
    owner_ref = runtime.identity.authority.removeprefix("user:")
    role = "owner" if member.uid_ref == owner_ref else member.role
    now_ms = _now_ms()
    joined_at = member.joined_at_ms if member.joined_at_ms is not None else now_ms
    invited_by = member.invited_by or owner_ref
    devices = _normalize_devices(member.devices, now_ms=joined_at)
    current_refs = {item.ref for item in cell.members}
    if member.uid_ref not in current_refs and len(current_refs) >= MAX_ORG_MEMBERS:
        raise OrgNetworkError(
            "MEMBERSHIP_LIMIT_EXCEEDED",
            f"org member limit {MAX_ORG_MEMBERS} exceeded",
            {"limit": MAX_ORG_MEMBERS, "current": len(current_refs)},
        )
    existing_devices = {
        str(device.get("deviceUid"))
        for payload in (cell.param("org.members") or {}).values()
        if isinstance(payload, Mapping)
        for device in (payload.get("devices") or ())
        if isinstance(device, Mapping)
    }
    existing_public_keys = {
        str(device.get("publicKey"))
        for payload in (cell.param("org.members") or {}).values()
        if isinstance(payload, Mapping)
        for device in (payload.get("devices") or ())
        if isinstance(device, Mapping)
        and device.get("publicKey")
        and not device.get("serverPublic")
    }
    existing_public_keys.update(
        str(device.get(key))
        for payload in (cell.param("org.members") or {}).values()
        if isinstance(payload, Mapping)
        for device in (payload.get("devices") or ())
        if isinstance(device, Mapping)
        for key in ("masterPublic", "serverPublic")
        if device.get(key)
    )
    replacing_devices = {
        str(device.get("deviceUid")) for device in
        ((cell.param("org.members") or {}).get(member.uid_ref, {}) or {}).get("devices", ())
        if isinstance(device, Mapping)
    }
    collisions = (existing_devices - replacing_devices) & {
        str(device.get("deviceUid")) for device in devices
    }
    if collisions:
        raise OrgNetworkError(
            "MEMBER_CONFLICT", "device uid already belongs to another member",
            {"deviceUids": sorted(collisions)},
        )
    replacing_public_key_values = [
        str(device.get(key))
        for device in devices
        for key in (("masterPublic", "serverPublic") if device.get("serverPublic") else ("publicKey",))
        if device.get(key)
    ]
    replacing_public_keys = set(replacing_public_key_values)
    if len(replacing_public_keys) != len(replacing_public_key_values):
        raise OrgNetworkError(
            "MEMBER_CONFLICT", "public key is duplicated in the replacement roster",
            {"publicKeys": sorted(replacing_public_keys)},
        )
    old_public_keys = {
        str(device.get("publicKey"))
        for device in ((cell.param("org.members") or {}).get(member.uid_ref, {}) or {}).get("devices", ())
        if isinstance(device, Mapping) and device.get("publicKey") and not device.get("serverPublic")
    }
    old_public_keys.update(
        str(device.get(key))
        for device in ((cell.param("org.members") or {}).get(member.uid_ref, {}) or {}).get("devices", ())
        if isinstance(device, Mapping)
        for key in ("masterPublic", "serverPublic")
        if device.get(key)
    )
    public_collisions = (existing_public_keys - old_public_keys) & replacing_public_keys
    if public_collisions:
        raise OrgNetworkError(
            "MEMBER_CONFLICT", "public key already belongs to another member",
            {"publicKeys": sorted(public_collisions)},
        )
    updated_members = [item for item in cell.members if item.ref != member.uid_ref]
    updated_members.append(CellMember(member.uid_ref, role))
    params = dict(cell.params)
    raw_map = dict(params.get("org.members") or {})
    raw_map[member.uid_ref] = {
        "username": username,
        "joinedAtMs": joined_at,
        "invitedBy": invited_by,
        "devices": devices,
    }
    params["org.members"] = raw_map
    return runtime.update(
        cell.cell_id,
        members=updated_members,
        params=params,
        expect_revision=cell.revision,
    )


def remove_owner_org_member_by_uid(
    app: Any,
    *,
    org: str,
    space_id: str,
    uid_ref: str,
) -> Cell | None:
    """Remove non-owner *uid_ref* from the owner node's ``org`` cell if present."""

    runtime = _owner_cell_runtime(app)
    if runtime is None:
        return None
    cell_id = keyed_cell_id("org", runtime.identity.authority, space_id)
    cell = runtime.lookup(cell_id)
    if cell is None or cell.retired:
        return cell
    owner_ref = runtime.identity.authority.removeprefix("user:")
    if uid_ref == owner_ref:
        raise OrgNetworkError(
            "ORG_ACTION_NOT_AUTHORIZED",
            "cannot remove the org owner from the org cell roster",
            {"org": org, "uidRef": uid_ref},
        )
    if not cell.has_member(uid_ref):
        return cell
    updated_members = tuple(item for item in cell.members if item.ref != uid_ref)
    params = dict(cell.params)
    raw_map = dict(params.get("org.members") or {})
    raw_map.pop(uid_ref, None)
    params["org.members"] = raw_map
    return runtime.update(
        cell.cell_id,
        members=updated_members,
        params=params,
        expect_revision=cell.revision,
    )


def remove_owner_org_member_by_username(
    app: Any,
    *,
    org: str,
    space_id: str,
    username: str,
) -> Cell | None:
    """Remove non-owner member matching *username* from owner's ``org`` cell."""

    runtime = _owner_cell_runtime(app)
    if runtime is None:
        return None
    cell_id = keyed_cell_id("org", runtime.identity.authority, space_id)
    cell = runtime.lookup(cell_id)
    if cell is None or cell.retired:
        return cell
    target = username.removeprefix("user:").strip()
    owner_ref = runtime.identity.authority.removeprefix("user:")
    raw_map = cell.param("org.members") or {}
    matching = [
        uid
        for uid, entry in raw_map.items()
        if uid != owner_ref and isinstance(entry, Mapping) and entry.get("username") == target
    ]
    if not matching:
        return cell
    updated = cell
    for uid_ref in matching:
        updated = remove_owner_org_member_by_uid(app, org=org, space_id=space_id, uid_ref=uid_ref)
    return updated


def retire_owner_org_cell(app: Any, *, org: str, space_id: str) -> bool:
    """Retire this owner node's ``org`` cell when present."""

    runtime = _owner_cell_runtime(app)
    if runtime is None:
        return False
    cell_id = keyed_cell_id("org", runtime.identity.authority, space_id)
    cell = runtime.lookup(cell_id)
    if cell is None or cell.retired:
        return False
    runtime.retire(cell.cell_id, expect_revision=cell.revision)
    return True


def _local_legacy_binding(app: Any, authority: str | None) -> dict[str, str]:
    home = getattr(app, "mobe_home", None)
    issuer = getattr(app, "user_issuer", None)
    if authority is None or not home or not isinstance(issuer, str) or not issuer.strip():
        return {}
    try:
        binding = read_home_binding(Path(home))
    except (IdentityRecordError, OSError, ValueError):
        return {}
    if (
        binding is not None
        and binding.owner == _person_name_of(app)
        and canonical_user_uri(f"u.{binding.user_id}") == authority
        and binding.issuer == normalize_issuer(issuer)
    ):
        return {binding.owner: authority.removeprefix("user:")}
    return {}


def _roster_devices(
    app: Any, store: Any, org: str, tailnet_id: str | None, refs: Mapping[str, str],
) -> dict[str, dict[str, dict[str, Any]]]:
    supervisor = getattr(app, "_forwarding_supervisor", None)
    if store is None or supervisor is None or tailnet_id is None:
        return {}
    try:
        devices = store.list_devices(org)
        if not devices:
            return {}
        status = supervisor.membership_request(
            "membership-status", {"tailnetId": tailnet_id}, timeout=NETWORK_STATUS_PROBE_SECONDS,
        )
    except (OrgFsError, OSError, RuntimeError, ValueError):
        return {}
    tailnets = [row for row in status.get("tailnets", ()) if row.get("tailnetId") == tailnet_id]
    if len(tailnets) != 1 or tailnets[0].get("memberReady") is not True:
        return {}
    admitted = {
        (row["owner"].removeprefix("user:"), row["deviceId"], row["masterPublic"], row["serverPublic"])
        for row in tailnets[0].get("members", ())
        if row.get("state") == "active"
    }
    by_member: dict[str, dict[str, dict[str, Any]]] = {}
    for dev in devices:
        owner = dev.owner.removeprefix("user:")
        ref = refs.get(owner)
        uid = _device_segment(dev.device_uid or "")
        proof = (owner, dev.device_id, dev.client_public, dev.server_public)
        if ref is None or proof not in admitted or not is_device_id_segment(uid):
            continue
        by_member.setdefault(ref, {})[uid] = {
            "deviceUid": uid,
            "keyId": None,
            "publicKey": dev.server_public,
            "masterPublic": dev.client_public,
            "serverPublic": dev.server_public,
            "verifiedAtMs": None,
        }
    return by_member


def read_org_roster(
    app: Any,
    *,
    org: str,
    space_id: str | None,
    role: str | None,
    writable: bool,
    store: Any,
) -> OrgCellRoster:
    """Project directory membership with optional metadata from the owner Cell."""

    fs = _orgfs_facade(app)
    try:
        if space_id is None and org in _left_org_set(app):
            return OrgCellRoster(org, None, role, False, "empty", ())
        if fs is None:
            raise OrgFsError("unknown-space")
        name = org_space_name(org)
        named = [space for space in fs.spaces() if space.name == name]
        if space_id is None and (
            not named or (len(named) == 1 and _org_meta_deleted(fs, named[0].space_id))
        ):
            return OrgCellRoster(org, None, role, False, "empty", ())
        matches = [space for space in named if space.space_id == space_id]
        if len(matches) != 1:
            raise OrgFsError("ambiguous-space" if len(named) > 1 else "unknown-space")
        space = matches[0]
        roles = _directory_roles(fs, space.space_id, space.owner)
    except (OrgFsError, ValueError) as error:
        raise OrgNetworkError(
            "ORG_CELL_UNAVAILABLE",
            f"directory membership unavailable for {org!r}",
            {"org": org, "spaceId": space_id},
        ) from error

    space_id = space.space_id
    authority = _local_authority(app)
    bindings = _local_legacy_binding(app, authority)
    role = _local_role(authority, bindings, roles)
    runtime = getattr(app, "_cell_runtime", None)
    cell = None
    if role == "owner" and writable and authority is not None:
        runtime = _owner_cell_runtime(app)
        if runtime is not None:
            candidate = runtime.lookup(keyed_cell_id("org", authority, space_id))
            if (
                candidate is not None
                and not candidate.retired
                and candidate.param("org.directorySpace") == space_id
            ):
                cell = candidate

    refs = {principal: bindings.get(principal, principal) for principal in roles}
    principals: dict[str, str] = {}
    for principal, ref in refs.items():
        principals.setdefault(ref, principal)
    metadata = (cell.param("org.members") or {}) if cell is not None else {}
    cached_roles = {member.ref: member.role for member in cell.members} if cell is not None else {}
    try:
        parent_org, tailnet_id, parent_missing, out_of_parent = compute_sub_org_roster_status(
            app, runtime=runtime, org=org, space_id=space_id,
            member_refs=principals.keys(), bindings=bindings,
        )
    except (OrgFsError, ValueError) as error:
        raise OrgNetworkError(
            "ORG_CELL_UNAVAILABLE",
            f"parent directory membership unavailable for {org!r}",
            {"org": org, "spaceId": space_id},
        ) from error
    if cell is not None and tailnet_id is None:
        tailnet_id = str(cell.param("org.tailnet") or space_id)
    devices = _roster_devices(app, store, org, tailnet_id, refs) if len(named) == 1 else {}
    out_set = set(out_of_parent)
    members = []
    for ref, principal in sorted(principals.items()):
        uid_ref = ref if is_user_id_segment(ref) else None
        payload = metadata.get(uid_ref, {}) if uid_ref is not None else {}
        member_role = roles[principal]
        if member_role == "member" and cached_roles.get(ref) == "admin":
            member_role = "admin"
        members.append(OrgRosterMember(
            uid_ref=uid_ref,
            username=payload.get("username", principal),
            role=member_role,
            invited_by=payload.get("invitedBy"),
            joined_at_ms=payload.get("joinedAtMs"),
            devices=tuple(devices.get(ref, {}).values()),
            in_parent=ref not in out_set,
        ))
    return OrgCellRoster(
        org=org,
        space_id=space_id,
        role=role,
        writable=cell is not None,
        source="org-cell" if cell is not None else "orgfs-readonly",
        members=tuple(members),
        cell_id=cell.cell_id if cell is not None else None,
        parent_org=parent_org,
        tailnet_id=tailnet_id,
        out_of_parent_members=out_of_parent,
        parent_missing=parent_missing,
    )


__all__ = [
    "OrgCellRoster",
    "OrgMemberWrite",
    "OrgOwnership",
    "OrgRosterMember",
    "ensure_owner_org_cell",
    "list_live_org_names",
    "lookup_owner_org_cell",
    "org_ownership",
    "read_org_roster",
    "remove_owner_org_member_by_uid",
    "remove_owner_org_member_by_username",
    "retire_owner_org_cell",
    "upsert_owner_org_member",
]
