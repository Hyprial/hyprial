# Decision notes (S3a, 2026-11-24): receivers.json is no longer a protected
# path (protected_section_for_path and the id producers never name it), but
# replicas written by older builds hold documents and tree rows under the
# legacy receivers protected ids.  The id decoders keep accepting exactly that
# legacy shape so those stores still open; nothing reads its content.  OrgFS
# admission refuses this node's own writes to the legacy document and tree
# row in every space and a peer's in org-directory spaces; peer history in
# leftover non-org spaces still replicates (the journal store's admission
# module, deleted since).
# Package S (2026-11-25): that journal admission is deleted; a journal space is
# refused as a whole (ORGFS_LAYOUT_UNSUPPORTED).
# Package F5 (2026-11-25, S report §5): ``legacy_receivers_node_id`` had no
# caller left and is deleted.  The parse functions still accept the legacy
# receivers node leaf and doc section: the state runtime's protected-path
# policy, tree, projection and sync frames decode every protected id through
# them; a decoded receivers doc section is refused for every author by
# ``protected_directory_author_allowed``.  Dropping that acceptance changes
# how those callers answer such ids, a behaviour change left to its own
# decision (F5 report).
"""Organization directory semantics: devices, org names, space naming.

Pure model plus naming rules — no storage, no daemon imports.  The storage
port lives in ``ports.py``; the daemon's OrgFS-backed implementation is
injected at the composition root (tailnet cutover §1: identity defines the
directory model, daemon provides the storage).

Service grant device encryption key (2026-11-26): a device row may carry the device's X25519
public key as the paired optional keys ``encryptionKeyId`` and
``encryptionPublicKey``.  The pair is either both present or both absent and
the key set stays closed.  The public key is the encoding the local encryption
key store already uses: the 32 raw key bytes as standard base64; the id is the
store's ``x25519:`` + first 32 hex digits of the SHA-256 of those bytes, and a
row whose id is not that digest is refused because every sealer names the
recipient by id.  ``__post_init__`` is the one enforcement point, so a row
built directly is checked exactly like one read back.

A low-order point is refused: every shared secret derived from one is
public.  X25519 drops bit 255 of the 32 bytes and reduces the rest modulo
``p`` = 2**255 - 19, so one point has several spellings and a comparison of
raw bytes refuses only one of them.  ``_encryption_public_key`` therefore
compares the reduced value with ``_LOW_ORDER_U``.

Where the five come from, and what is not claimed.  The X25519 library in
use was the oracle, not a derivation of our own: its verdict and this rule
agreed on every value tried, among them every spelling of the five, the
integers below 30,000, the neighbourhoods of ``p``, ``2**255`` and ``2**256``,
and 22,000 random values.  The count of five is the published order of the
curve's group of small points (eight, so at most five distinct
u-coordinates); that count was taken from the curve's definition and was not
re-derived here.  ``p + 2`` reduces to ``2``, an ordinary point, and is
accepted; an earlier list of raw bytes refused it.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from mobe.kernel import (
    canonical_user_uri,
    is_agent_id_segment,
    parse_user_uri,
)
from mobe.core.domain.cells.kinds.user.device.models import _device_uid as _checked_device_uid
from mobe.core.app.identity.impl.identity_slug import identity_slug

__all__ = [
    "DIRECTORY_DIR",
    "INVITES_DIR",
    "LEAVES_DIR",
    "PEOPLE_DIR",
    "ORG_META_DOC",
    "ORG_SPACE_PREFIX",
    "DirectoryDevice",
    "directory_device_path",
    "directory_owner_principal",
    "is_org_acl_space",
    "is_org_directory_space",
    "org_from_space_name",
    "org_space_name",
    "MAX_PROTECTED_DOC_ID_LENGTH",
    "ProtectedDocIdTooLongError",
    "parse_protected_directory_node_id",
    "parse_protected_directory_doc_id",
    "protected_directory_node_id",
    "protected_section_for_path",
    "protected_directory_doc_id",
    "protected_directory_author_allowed",
]

#: An org name and its directory-space id share the ``group-`` prefix.
ORG_SPACE_PREFIX = "group-"
#: Reserved suffix for the daemon-owned policy space beside each directory.
_ORG_ACL_SUFFIX = "-acl"
#: One document per device owner and opaque device id:
#: ``directory/devices/<owner>/<deviceId>.json``.
DIRECTORY_DIR = "directory/devices"
PEOPLE_DIR = "directory/people"
#: Pending invites: ``directory/invites/<token_id>.json``.
INVITES_DIR = "directory/invites"
#: Leave requests: ``directory/leaves/<user>.json`` (processed by owner/admin).
LEAVES_DIR = "directory/leaves"
#: The org lifecycle marker: ``directory/org.json`` holds ``{"state": …}``.
ORG_META_DOC = "directory/org.json"

#: Org names become space names and directory path segments, so they stay
#: lowercase alphanumeric with inner hyphens, 1–63 chars, alphanumeric head
#: (the same fence rule the rest of the home applies to path segments).
_ORG_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_PROTECTED_DOC_ID_FAMILY = "doc-orgdir-"
_PROTECTED_DOC_ID_PREFIX = "doc-orgdir-v3-"
_PROTECTED_NODE_ID_FAMILY = "node-orgdir-"
_PROTECTED_NODE_ID_PREFIX = "node-orgdir-v1-"
#: A protocol sanity bound, not a storage one: the local store and replica
#: name each document by a fixed-length hash of its id, so the id is never a
#: path component.  The id grows with the org name, owner and member names
#: and the device id; 1024 leaves room for long real names (253 characters
#: for an invite in ``group-internal`` already passed the old 240 file-name
#: bound) while still refusing an unbounded id on the wire.
MAX_PROTECTED_DOC_ID_LENGTH = 1024
_LEGACY_RECEIVERS_SECTION = "receivers"
_LEGACY_RECEIVERS_LEAF = "receivers.json"
_PROTECTED_DOC_SECTIONS = frozenset(
    {
        "devices",
        "people",
        "leaves",
        "invites",
        "org",
        "agents",
        "receivers",
        "user-keys",
        "service-grants",
    }
)

#: The exact camelCase keys of the frozen wire shape (§4.1).
_RECORD_KEYS = frozenset(
    {
        "deviceId",
        "owner",
        "serverPublic",
        "clientPublic",
        "clientPublicByServer",
        "address",
        "keyGeneration",
        "updatedAt",
    }
)
_OPTIONAL_RECORD_KEYS = frozenset({"machineFingerprint", "firstPublishedAt", "deviceUid"})
_ENCRYPTION_RECORD_KEYS = ("encryptionKeyId", "encryptionPublicKey")
_MACHINE_FINGERPRINT = re.compile(r"[0-9a-f]{64}\Z")
_ENCRYPTION_KEY_ID_PREFIX = "x25519:"
_ENCRYPTION_KEY_ID_HEX_DIGITS = 32
_LOWER_HEX = "0123456789abcdef"
_ENCRYPTION_PUBLIC_BYTES = 32
_X25519_P = 2**255 - 19
_X25519_KEEP = (1 << 255) - 1
_LOW_ORDER_U = frozenset(
    (
        0,
        1,
        _X25519_P - 1,
        39382357235489614581723060781553021112529911719440698176882885853963445705823,
        325606250916557431795983626356110631294008115727848805560023387167927233504,
    )
)


@dataclass(frozen=True, slots=True)
class DirectoryDevice:
    """One device's row in an organization's directory (an OrgFS document).

    Mirrors :class:`mobe.core.domain.cells.kinds.user.device.models.DeviceRecord` plus
    the network half: ``address`` is the Tailcat address the owner's
    sidecar wrote, and ``updated_at`` is when the owning device last
    published this row (ISO8601 UTC).
    """

    device_id: str
    owner: str
    server_public: str
    client_public: str
    # LAX(tailnet-cutover): the address embeds the PSK and sits in
    # plaintext in the org's OrgFS space, readable by members only; the
    # proper shape is a sealed per-member envelope (M0 §4.1 ③).
    address: str
    key_generation: int
    updated_at: str
    client_public_by_server: Mapping[str, str] = field(default_factory=dict)
    machine_fingerprint: str | None = None
    first_published_at: str | None = None
    device_uid: str | None = None
    encryption_key_id: str | None = None
    encryption_public_key: str | None = None

    def __post_init__(self) -> None:
        """One enforcement point for the encryption pair, whichever way a row is built.

        ``from_record`` is strict, but a row built directly must not be able
        to carry a bad pair out through ``as_record`` either.
        """
        if (self.encryption_key_id is None) != (self.encryption_public_key is None):
            raise ValueError(
                "directory device record: encryptionKeyId and encryptionPublicKey "
                "must either both be present or both be absent"
            )
        if self.encryption_key_id is None or self.encryption_public_key is None:
            return
        _encryption_key_id(self.encryption_key_id)
        public_key = _encryption_public_key(self.encryption_public_key)
        if self.encryption_key_id != encryption_key_digest(public_key):
            raise ValueError(
                "directory device record: encryptionKeyId does not match encryptionPublicKey"
            )

    def as_record(self) -> dict[str, object]:
        """The camelCase JSON projection, including optional binding metadata.

        ``deviceUid`` (UUID addressing) is written only when the row carries
        one, so a row without it keeps the exact pre-UUID shape.  The
        encryption key pair is written only when the device holds a key.
        """
        record: dict[str, object] = {
            "deviceId": self.device_id,
            "owner": self.owner,
            "serverPublic": self.server_public,
            "clientPublic": self.client_public,
            "clientPublicByServer": dict(self.client_public_by_server or {}),
            "address": self.address,
            "keyGeneration": self.key_generation,
            "updatedAt": self.updated_at,
        }
        if self.machine_fingerprint is not None:
            record["machineFingerprint"] = self.machine_fingerprint
        if self.first_published_at is not None:
            record["firstPublishedAt"] = self.first_published_at
        if self.device_uid is not None:
            record["deviceUid"] = self.device_uid
        if self.encryption_key_id is not None:
            record["encryptionKeyId"] = self.encryption_key_id
            record["encryptionPublicKey"] = self.encryption_public_key
        return record

    @classmethod
    def from_record(cls, value: Mapping[str, object]) -> "DirectoryDevice":
        """Strict inverse of :meth:`as_record`; bad data raises ``ValueError``.

        Unknown keys are rejected for the same reason ``DeviceRecord``
        rejects them: the schema is frozen by the cutover contract, and
        documents cross machines via OrgFS sync.  ``deviceUid`` is either
        absent or a UUID4 hex string; an explicit null is rejected, since
        :meth:`as_record` never writes one.  The encryption key pair is
        likewise absent or both present, never null; its shape and the
        agreement between id and public key are checked in
        ``__post_init__``, the one enforcement point for a row built either way.
        """
        if not isinstance(value, Mapping):
            raise ValueError(
                f"directory device record must be a JSON object, got {type(value).__name__}"
            )
        unknown = sorted(set(value) - _RECORD_KEYS - _OPTIONAL_RECORD_KEYS - set(_ENCRYPTION_RECORD_KEYS))
        if unknown:
            raise ValueError(f"directory device record has unknown keys: {unknown}")
        missing = sorted(_RECORD_KEYS - set(value))
        if missing:
            raise ValueError(f"directory device record is missing keys: {missing}")
        client_public = _nodekey(value["clientPublic"], "clientPublic")
        client_public_by_server = _client_public_by_server(
            value["clientPublicByServer"]
        )
        if client_public in client_public_by_server.values():
            raise ValueError(
                "clientPublicByServer clients must not equal master clientPublic"
            )
        return cls(
            device_id=_non_empty_string(value["deviceId"], "deviceId"),
            owner=_non_empty_string(value["owner"], "owner"),
            server_public=_nodekey(value["serverPublic"], "serverPublic"),
            client_public=client_public,
            client_public_by_server=client_public_by_server,
            address=_non_empty_string(value["address"], "address"),
            key_generation=_generation(value["keyGeneration"]),
            updated_at=_utc_timestamp(value["updatedAt"], "updatedAt"),
            machine_fingerprint=_optional_fingerprint(
                value.get("machineFingerprint"), "machineFingerprint"
            ),
            first_published_at=_optional_timestamp(
                value.get("firstPublishedAt"), "firstPublishedAt"
            ),
            device_uid=(
                None
                if "deviceUid" not in value
                else _checked_device_uid(value["deviceUid"])
            ),
            encryption_key_id=(
                None
                if "encryptionKeyId" not in value
                else _encryption_key_id(value["encryptionKeyId"])
            ),
            encryption_public_key=(
                None
                if "encryptionPublicKey" not in value
                else _encryption_public_key(value["encryptionPublicKey"])
            ),
        )


def directory_owner_principal(owner: str) -> str:
    """Return the canonical ``user:`` principal for a device-path owner.

    Directory records use the historical bare owner value while OrgFS
    update origins use ``user:<owner>``.  The on-disk path deliberately uses
    the bare value (a colon is reserved in canonical OrgFS references); this
    is the one normalization point used by readers and writers.
    """

    bare = parse_user_uri(owner)
    if bare is None:
        bare = owner
    return canonical_user_uri(bare)


def directory_device_path(owner: str, device_id: str) -> str:
    """Build the owner-scoped path for one opaque, safe device id."""

    principal = directory_owner_principal(owner)
    bare_owner = parse_user_uri(principal)
    assert bare_owner is not None
    _safe_path_component(bare_owner, "device owner")
    _safe_path_component(device_id, "deviceId")
    return f"{DIRECTORY_DIR}/{bare_owner}/{device_id}.json"


def protected_directory_author_allowed(
    *,
    section: str,
    path_principal: str,
    author: str,
    space_owner: str | None = None,
    space_name: str | None = None,
) -> bool:
    """Authorize a protected row without trusting its content.

    Device paths retain the exact historical owner spelling.  People paths
    use the same stable path key as ``UserStore`` and therefore compare that
    key with the authenticated author's slug.

    The org-membership sections carry their own rule (design §8.1 R2):

    * ``agents`` in a personal org belongs to the owner's own agents, so the
      owner writes it; the row's path principal *is* that owner, which is why
      the plain path rule already says the right thing there.
    * ``agents`` in a work org is an *approval*: only the org owner may write
      it, even when the author owns the agent (no self-approval).
    """

    if section in {"user-keys", _LEGACY_RECEIVERS_SECTION}:
        return False
    author_principal = directory_owner_principal(author)
    if section == "agents":
        owner_principal = (
            directory_owner_principal(space_owner)
            if space_owner is not None
            else None
        )
        if owner_principal is None:
            return False
        return author_principal == owner_principal
    if section != "people" or author_principal == path_principal:
        return author_principal == path_principal
    path_user = parse_user_uri(path_principal)
    author_user = parse_user_uri(author_principal)
    assert path_user is not None and author_user is not None
    return identity_slug(author_user) == path_user


def _protected_tree_principal(path: str, space_owner: str | None) -> str | None:
    parts = path.split("/")
    if not parts or not parts[0]:
        return None
    if parts[0] == "agents":
        if len(parts) >= 2 and parts[1]:
            return directory_owner_principal(parts[1])
        return None if space_owner is None else directory_owner_principal(space_owner)
    if parts[0] != "directory" or space_owner is None:
        return None
    if len(parts) >= 3 and parts[1] in {"devices", "people", "user-keys", "service-grants"}:
        return directory_owner_principal(parts[2])
    if len(parts) >= 3 and parts[1] == "leaves":
        return directory_owner_principal(parts[2].removesuffix(".json"))
    return directory_owner_principal(space_owner)


def protected_section_for_path(path: str, *, space_owner: str | None = None) -> str | None:
    """The protected section a path belongs to, or ``None`` when unprotected.

    One function names the section for the document id, the tree row and the
    admission check; a second private copy is how the three drift apart.
    """

    parts = path.split("/")
    # ``>= 3`` on purpose: a tree row names the owner-scoped directory
    # (``directory/people/<user>``), a document row names the file under it,
    # and both must resolve to the same section rule.
    if len(parts) >= 3 and parts[:2] == ["directory", "devices"]:
        return "devices"
    if len(parts) >= 3 and parts[:2] == ["directory", "people"]:
        return "people"
    if len(parts) >= 3 and parts[:2] == ["directory", "user-keys"]:
        return "user-keys"
    if len(parts) >= 3 and parts[:2] == ["directory", "service-grants"]:
        return "service-grants"
    if len(parts) == 3 and parts[:2] == ["directory", "leaves"] and parts[2].endswith(".json"):
        return "leaves"
    if len(parts) == 3 and parts[:2] == ["directory", "invites"] and parts[2].endswith(".json"):
        return "invites"
    if path == ORG_META_DOC:
        return "org"
    if parts[0] == "agents":
        return "agents"
    return None


def protected_directory_node_id(
    space_id: str, path: str, *, space_owner: str | None
) -> str | None:
    """Return the deterministic identity for a protected directory tree node."""

    principal = _protected_tree_principal(path, space_owner)
    if principal is None:
        return None
    if not space_id or not path:
        raise ValueError("protected directory node identity is incomplete")
    values = (space_id, principal, path)
    payload = "".join(f"{len(value)}:{value}" for value in values).encode("utf-8")
    return _PROTECTED_NODE_ID_PREFIX + _encode_base32(payload)


def parse_protected_directory_node_id(
    node_id: str,
) -> tuple[str, str, str] | None:
    """Decode a canonical protected tree-node identity."""

    if not node_id.startswith(_PROTECTED_NODE_ID_FAMILY):
        return None
    if not node_id.startswith(_PROTECTED_NODE_ID_PREFIX):
        raise ValueError("protected node id uses an unsupported version")
    values = _decode_base32_segments(
        node_id.removeprefix(_PROTECTED_NODE_ID_PREFIX), count=3, kind="node"
    )
    space_id, principal, path = values
    if (
        not space_id
        or directory_owner_principal(principal) != principal
        or not path
        or (
            _protected_tree_principal(path, principal) is None
            and path != _LEGACY_RECEIVERS_LEAF
        )
    ):
        raise ValueError("protected node id fields are invalid")
    return space_id, principal, path


def protected_directory_doc_id(
    space_id: str, path: str, *, space_owner: str | None = None
) -> str | None:
    """Return the arrival-order-independent id for a protected directory doc.

    Four length-prefixed segments encode ``spaceId``, the protected section,
    the canonical path user, and the remaining path.  Unpadded lowercase
    base32 keeps the id within the transport and replica key alphabet and
    single-case.  An id longer than MAX_PROTECTED_DOC_ID_LENGTH is refused
    with ProtectedDocIdTooLongError, never truncated or hashed: every reader
    decodes the principal and path from the id itself.
    Length prefixes make the encoding injective even when a value contains
    the field separator.
    """

    parts = path.split("/")
    section: str
    principal: str
    leaf: str
    if len(parts) >= 4 and parts[:2] == ["directory", "devices"]:
        section = "devices"
        principal = directory_owner_principal(parts[2])
        leaf = "/".join(parts[3:])
    elif (
        len(parts) >= 4
        and parts[0] == "directory"
        and parts[1] in {"people", "user-keys", "service-grants"}
    ):
        section = parts[1]
        principal = directory_owner_principal(parts[2])
        leaf = "/".join(parts[3:])
    elif (
        len(parts) == 3
        and parts[0] == "agents"
        and parts[2].endswith(".json")
    ):
        section = "agents"
        principal = directory_owner_principal(parts[1])
        leaf = parts[2]
    elif (
        len(parts) == 3
        and parts[:2] == ["directory", "leaves"]
        and parts[2].endswith(".json")
    ):
        section = "leaves"
        principal = directory_owner_principal(parts[2].removesuffix(".json"))
        leaf = parts[2]
    elif path == ORG_META_DOC and space_owner is not None:
        section = "org"
        principal = directory_owner_principal(space_owner)
        leaf = "org.json"
    elif (
        len(parts) == 3
        and parts[:2] == ["directory", "invites"]
        and parts[2].endswith(".json")
        and space_owner is not None
    ):
        section = "invites"
        principal = directory_owner_principal(space_owner)
        leaf = parts[2]
    else:
        return None
    if not space_id or not leaf:
        raise ValueError("protected directory document identity is incomplete")
    values = (space_id, section, principal, leaf)
    payload = "".join(f"{len(value)}:{value}" for value in values).encode("utf-8")
    doc_id = _PROTECTED_DOC_ID_PREFIX + _encode_base32(payload)
    if len(doc_id) > MAX_PROTECTED_DOC_ID_LENGTH:
        raise ProtectedDocIdTooLongError(
            f"protected document id would be {len(doc_id)} characters; "
            f"the limit is {MAX_PROTECTED_DOC_ID_LENGTH}"
        )
    return doc_id


class ProtectedDocIdTooLongError(ValueError):
    """A protected path whose deterministic id exceeds the storage limit."""


def _encode_base32(payload: bytes) -> str:
    return base64.b32encode(payload).decode("ascii").rstrip("=").lower()


def _decode_base32_segments(token: str, *, count: int, kind: str) -> list[str]:
    if not token or re.fullmatch(r"[a-z2-7]+", token) is None:
        raise ValueError(f"protected {kind} id has invalid base32")
    try:
        padded = token.upper() + "=" * (-len(token) % 8)
        payload = base64.b32decode(padded).decode("utf-8")
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"protected {kind} id has invalid base32") from exc
    if _encode_base32(payload.encode("utf-8")) != token:
        raise ValueError(f"protected {kind} id base32 is not canonical")
    cursor = 0
    values: list[str] = []
    for _index in range(count):
        separator = payload.find(":", cursor)
        if separator == -1:
            raise ValueError(f"protected {kind} id has no segment length")
        length_text = payload[cursor:separator]
        if (
            not length_text.isascii()
            or not length_text.isdigit()
            or (length_text.startswith("0") and length_text != "0")
        ):
            raise ValueError(f"protected {kind} id has a non-canonical segment length")
        length = int(length_text)
        start = separator + 1
        end = start + length
        if end > len(payload):
            raise ValueError(f"protected {kind} id segment is truncated")
        values.append(payload[start:end])
        cursor = end
    if cursor != len(payload):
        raise ValueError(f"protected {kind} id has trailing data")
    return values


def parse_protected_directory_doc_id(
    doc_id: str,
) -> tuple[str, str, str, str] | None:
    """Decode a canonical protected id, or return ``None`` for ordinary ids."""

    if not doc_id.startswith(_PROTECTED_DOC_ID_FAMILY):
        return None
    if not doc_id.startswith(_PROTECTED_DOC_ID_PREFIX):
        raise ValueError("protected document id uses an unsupported version")
    token = doc_id.removeprefix(_PROTECTED_DOC_ID_PREFIX)
    if len(doc_id) > MAX_PROTECTED_DOC_ID_LENGTH:
        raise ValueError("protected document id is too long")
    values = _decode_base32_segments(token, count=4, kind="document")
    space_id, section, principal, leaf = values
    if (
        not space_id
        or section not in _PROTECTED_DOC_SECTIONS
        or directory_owner_principal(principal) != principal
        or not leaf
        or not _protected_section_fields_valid(section, leaf)
    ):
        raise ValueError("protected document id fields are invalid")
    return space_id, section, principal, leaf


def _protected_section_fields_valid(section: str, leaf: str) -> bool:
    """The section-specific shape of a decoded protected leaf."""

    if section == "agents":
        return leaf.endswith(".json") and is_agent_id_segment(leaf.removesuffix(".json"))
    if section == _LEGACY_RECEIVERS_SECTION:
        return leaf == _LEGACY_RECEIVERS_LEAF
    return True


def org_space_name(org: str) -> str:
    """Return the org's directory-space id, matching its ``group-<name>`` name."""

    if not isinstance(org, str):
        raise ValueError(
            "org name must start with 'group-': "
            + repr(type(org).__name__)
        )
    if (
        _ORG_NAME.fullmatch(org) is not None
        and org.startswith(ORG_SPACE_PREFIX)
        and len(org) > len(ORG_SPACE_PREFIX)
        and not org.endswith(_ORG_ACL_SUFFIX)
    ):
        return org
    raise ValueError(
        "org name must start with 'group-', match "
        "[a-z0-9][a-z0-9-]{0,62}, "
        "and not end with reserved '-acl': "
        + repr(org)
    )


def is_org_acl_space(name: object) -> bool:
    """Whether ``name`` is exactly the reserved ACL space for a valid org."""

    if not isinstance(name, str) or not name.endswith(_ORG_ACL_SUFFIX):
        return False
    try:
        org_space_name(name[: -len(_ORG_ACL_SUFFIX)])
    except ValueError:
        return False
    return True


def is_org_directory_space(name: object) -> bool:
    """Whether ``name`` is a valid org directory space, excluding ACL spaces."""

    if not isinstance(name, str):
        return False
    try:
        return org_space_name(name) == name
    except ValueError:
        return False


def org_from_space_name(name: str) -> str | None:
    """Inverse of :func:`org_space_name`; ``None`` when not an org space.

    Personal and future non-org spaces must be ignorable, not fatal, so a
    non-org name is a ``None`` answer rather than an error.
    """
    return name if is_org_directory_space(name) else None


def _non_empty_string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _safe_path_component(value: object, label: str) -> str:
    text = _non_empty_string(value, label)
    if text in {".", ".."} or "/" in text or "\\" in text:
        raise ValueError(f"{label} must be one safe path component")
    return text


def _nodekey(value: object, label: str) -> str:
    # Same shape check the local record applies; directory rows come from
    # other machines' records, so it is re-checked here, not trusted.
    text = _non_empty_string(value, label)
    if not text.startswith("nodekey:") or len(text) <= len("nodekey:"):
        raise ValueError(f"{label} must look like 'nodekey:…'")
    return text


def _client_public_by_server(value: object) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("clientPublicByServer must be a JSON object")
    if len(value) > 1024:
        raise ValueError("clientPublicByServer has more than 1024 entries")
    result: dict[str, str] = {}
    for server, client in value.items():
        parsed_server = _nodekey(server, "clientPublicByServer server")
        parsed_client = _nodekey(client, "clientPublicByServer client")
        result[parsed_server] = parsed_client
    if len(set(result.values())) != len(result):
        raise ValueError("clientPublicByServer clients must be unique")
    return result


def _generation(value: object) -> int:
    # ``bool`` is an ``int`` subclass; a JSON ``true`` must not pass as 1.
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("keyGeneration must be an integer >= 1")
    return value


def _optional_fingerprint(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or _MACHINE_FINGERPRINT.fullmatch(value) is None:
        raise ValueError(f"{label} must be 64 lowercase hex digits")
    return value


def _optional_timestamp(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _utc_timestamp(value, label)


def encryption_key_digest(public_key: str) -> str:
    """The key id the local encryption key store derives from a public key."""

    digest = hashlib.sha256(base64.b64decode(public_key, validate=True)).hexdigest()
    return _ENCRYPTION_KEY_ID_PREFIX + digest[:_ENCRYPTION_KEY_ID_HEX_DIGITS]


def _encryption_key_id(value: object) -> str:
    text = _non_empty_string(value, "encryptionKeyId")
    digest = text.removeprefix(_ENCRYPTION_KEY_ID_PREFIX)
    if digest == text or len(digest) != _ENCRYPTION_KEY_ID_HEX_DIGITS or digest.strip(_LOWER_HEX):
        raise ValueError("encryptionKeyId must be 'x25519:' followed by 32 lowercase hex digits")
    return text


def _encryption_public_key(value: object) -> str:
    """The store's public-key text: standard base64 of the 32 raw X25519 bytes."""

    text = _non_empty_string(value, "encryptionPublicKey")
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("encryptionPublicKey must be base64") from error
    if len(raw) != _ENCRYPTION_PUBLIC_BYTES or base64.b64encode(raw).decode("ascii") != text:
        raise ValueError(
            "encryptionPublicKey must be the canonical base64 of 32 bytes"
        )
    u = (int.from_bytes(raw, "little") & _X25519_KEEP) % _X25519_P
    if u in _LOW_ORDER_U:
        raise ValueError("encryptionPublicKey is a low-order point")
    return text


def _utc_timestamp(value: object, label: str) -> str:
    """Require an ISO8601 string whose offset is exactly UTC."""
    text = _non_empty_string(value, label)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"{label} must be an ISO8601 timestamp: {error}") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError(f"{label} must carry a UTC (zero) offset")
    return text
