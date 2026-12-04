# Decisions:
# - 2026-11-25 (orgfs-minimal design section 5, package O): a node-form
#   ``org.fetch`` source maps to its user through the device records of the
#   org directory spaces held here (the source the OrgFS node gate indexes),
#   not through who wrote in the context space; the state runtime keeps no
#   writer table.  Only validated live rows count (OrgFsDirectoryStore), so a
#   removed device stops naming a source.  Two directories naming different
#   owners for one node leave it unresolved, as the node gate does.
# - To keep the reply unchanged, a node is a source only while its owner has
#   a candidate in the space ("never published" stays ORG_SOURCE_UNREACHABLE),
#   and ``availableSources`` lists exactly those nodes.  The directories are
#   read only for a node-form source: default and ``user:`` fetches never
#   touch them.
# - The bridge passes one invalid-device quarantine to every directory store it
#   builds (the daemon-lifetime rule of the directory module): a caller may
#   inject the application's quarantine, otherwise the bridge keeps its own for
#   its lifetime, so a bad row is logged once per quiet window, not per fetch.
"""M0/M1 org-context candidate distribution through orgfs.

The accepted slot remains :file:`$MOBE_HOME/org-context.md`.  This module
only mirrors those accepted bytes into the ``context`` space
(:data:`ORG_CONTEXT_SPACE_NAME`) and stages
candidate files back through :class:`OrgContextStore`.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
from typing import Literal

from mobe.identity import directory_owner_principal, org_from_space_name
from mobe.kernel import canonical_user_uri, ipc_errors
from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError, SpaceInfo
from mobe.core.edge.adapters.storage.replicated_spaces.runtime import OrgFsRuntime

from mobe.core.domain.cells.kinds.org.document  import OrgDocumentError, parse_document, validate_document
from mobe.core.domain.cells.kinds.org.network.directory import InvalidDeviceDiagnostics, OrgFsDirectoryStore
from mobe.core.domain.cells.kinds.org.store  import OrgContextStore, OrgStoreError, OrgVersionError, PendingRecord


#: Allen 2026-09-29: the orgfs space holding org context is named ``context``.
ORG_CONTEXT_SPACE_NAME = "context"
ORG_FETCH_SOURCE_SETTINGS_KEY = "org"
ORG_FETCH_SOURCE_FIELD = "fetchSource"
OrgFetchSource = Literal["mesh", "orgfs"]


class OrgMigrationError(RuntimeError):
    """A stable org migration refusal with optional daemon response data."""

    def __init__(
        self, code: str, message: str, data: dict[str, object] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data = dict(data or {})


def read_org_fetch_source(mobe_home: Path) -> OrgFetchSource:
    """Read ``org.fetchSource``; M0 is the absence/default state."""

    path = Path(mobe_home) / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "mesh"
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot parse {path}: {error}") from error
    if not isinstance(raw, dict):
        raise ValueError(f"cannot parse {path}: top level is not an object")
    section = raw.get(ORG_FETCH_SOURCE_SETTINGS_KEY)
    if section is None:
        return "mesh"
    value = section.get(ORG_FETCH_SOURCE_FIELD) if isinstance(section, dict) else None
    if value not in {"mesh", "orgfs"}:
        raise ValueError(f"{path}: org.fetchSource must be mesh or orgfs")
    return value


def write_org_fetch_source(source: str, mobe_home: Path) -> Path:
    """Atomically set ``org.fetchSource`` while preserving unrelated settings."""

    normalized = source.strip().lower()
    if normalized not in {"mesh", "orgfs"}:
        raise ValueError("org.fetchSource must be mesh or orgfs")
    path = Path(mobe_home) / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot parse {path}: {error}") from error
    if not isinstance(raw, dict):
        raise ValueError(f"cannot parse {path}: top level is not an object")
    section = raw.get(ORG_FETCH_SOURCE_SETTINGS_KEY)
    section = dict(section) if isinstance(section, dict) else {}
    section[ORG_FETCH_SOURCE_FIELD] = normalized
    raw[ORG_FETCH_SOURCE_SETTINGS_KEY] = section
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    staging.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    os.replace(staging, path)
    return path


class OrgContextOrgFsBridge:
    """Publish accepted bytes and stage orgfs candidate documents."""

    def __init__(
        self,
        mobe_home: Path,
        runtime: OrgFsRuntime,
        *,
        logger: Callable[..., None] | None = None,
        invalid_devices: InvalidDeviceDiagnostics | None = None,
    ) -> None:
        self.home = Path(mobe_home)
        self.runtime = runtime
        self.store = OrgContextStore(self.home)
        self.logger = logger
        self.invalid_devices = invalid_devices or InvalidDeviceDiagnostics()

    def _log(self, level: str, event: str, **fields: object) -> None:
        if self.logger is not None:
            self.logger(level, event, **fields)

    def _space(self, *, required: bool) -> SpaceInfo | None:
        matches = tuple(
            info
            for info in self.runtime.facade.spaces()
            if info.name == ORG_CONTEXT_SPACE_NAME
        )
        if len(matches) == 1:
            return matches[0]
        if not required:
            return None
        detail = (
            "this node has not joined the org-context space"
            if not matches
            else "this node has multiple joined spaces named org-context"
        )
        raise OrgMigrationError(
            ipc_errors.ORG_SPACE_NOT_JOINED,
            detail,
            {"hint": "mobe org fs space join <spaceId>"},
        )

    def _username(self) -> str:
        author = self.runtime.author
        username = author.removeprefix("user:")
        if (
            not author.startswith("user:")
            or not username
            or username in {".", ".."}
            or any(character in username for character in "/\r\n")
        ):
            raise OrgMigrationError(
                ipc_errors.INVALID_ARGUMENT,
                "orgfs candidate author is not a safe user URI",
            )
        return username

    @staticmethod
    def _candidate_path(username: str) -> str:
        if (
            not username
            or username in {".", ".."}
            or any(character in username for character in "/\r\n")
        ):
            raise OrgMigrationError(
                ipc_errors.INVALID_ARGUMENT,
                "candidate user must be a single path segment",
            )
        return f"candidates/{username}.md"

    def _ensure_candidates_dir(self, space_id: str) -> None:
        try:
            info = self.runtime.facade.stat(space_id, "candidates")
        except OrgFsError as error:
            if error.code != "unknown-doc":
                raise
            self.runtime.facade.mkdir(space_id, "candidates")
            return
        if info.kind != "dir":
            raise OrgFsError(
                "invalid-argument", {"message": "candidates is not a directory"}
            )

    def publish_accepted(self) -> bool:
        """M0/M1 dual-publish; failure leaves adoption and pending intact."""

        try:
            accepted = self.store.accepted_path.read_bytes()
        except FileNotFoundError:
            return False
        except OSError as error:
            self._log(
                "warn",
                "org.context.orgfs_publish_failed",
                detail=str(error),
            )
            return False
        try:
            content = accepted.decode("utf-8")
        except UnicodeError as error:
            self._log(
                "warn",
                "org.context.orgfs_publish_failed",
                detail=f"accepted org-context is not valid UTF-8: {error}",
            )
            return False
        # This method is a writer of context/candidates/<user>.md.  Validate
        # the exact bytes about to be published through the one entry point
        # before the publish marker exists, so a corrupt accepted slot is
        # refused and never leaves a publish-pending behind.
        validation = validate_document(content)
        if not validation.ok:
            issue = validation.issue
            location = (
                "unknown location"
                if issue is None
                else f"line {issue.line}, column {issue.column}"
            )
            reason = "org-context is invalid" if issue is None else issue.reason
            self._log(
                "warn",
                "org.context.orgfs_publish_failed",
                detail=(
                    f"refusing to publish invalid org-context: {location}: {reason}"
                ),
            )
            return False
        digest = hashlib.sha256(accepted).hexdigest()
        try:
            self.store.queue_orgfs_publish(digest)
            space = self._space(required=False)
            if space is None:
                return False
            self._ensure_candidates_dir(space.space_id)
            path = self._candidate_path(self._username())
            try:
                current, version = self.runtime.facade.read_text(space.space_id, path)
            except OrgFsError as error:
                if error.code != "unknown-doc":
                    raise
                self.runtime.facade.write_text(space.space_id, path, content)
            else:
                if current.encode("utf-8") != accepted:
                    self.runtime.facade.write_text(
                        space.space_id,
                        path,
                        content,
                        base_version=version,
                    )
            self.store.clear_orgfs_publish_pending(digest)
            return True
        except (
            OrgFsError,
            OrgStoreError,
            OrgMigrationError,
            OSError,
            UnicodeError,
        ) as error:
            self._log(
                "warn",
                "org.context.orgfs_publish_failed",
                detail=str(error),
                documentSha256=digest,
            )
            return False

    def _candidate_users(self, space_id: str) -> tuple[str, ...]:
        try:
            nodes = self.runtime.facade.listdir(space_id, "candidates")
        except OrgFsError as error:
            if error.code == "unknown-doc":
                return ()
            raise
        users: list[str] = []
        for node in nodes:
            if node.kind != "doc" or not node.name.endswith(".md") or not node.name[:-3]:
                continue
            try:
                users.append(canonical_user_uri(node.name[:-3]))
            except ValueError as error:
                self._log(
                    "warn",
                    "org.context.candidate_name_invalid",
                    candidate=node.name,
                    detail=str(error),
                )
        return tuple(sorted(users))

    def _node_sources(self, space_id: str) -> dict[str, str]:
        """``node -> user`` for each registered device whose owner published here."""

        facade = self.runtime.facade
        store = OrgFsDirectoryStore(
            facade,
            invalid_devices=self.invalid_devices,
            logger=lambda level, _domain, event, **fields: self._log(
                level, event, **fields
            ),
        )
        owners: dict[str, set[str]] = {}
        for info in facade.spaces():
            org = org_from_space_name(info.name)
            if org is None:
                continue
            try:
                devices = store.list_devices(org)
            except (OrgFsError, ValueError) as error:
                self._log(
                    "warn",
                    "org.context.source_directory_unreadable",
                    org=org,
                    detail=str(error),
                )
                continue
            for device in devices:
                owners.setdefault(device.device_id, set()).add(
                    directory_owner_principal(device.owner)
                )
        published = set(self._candidate_users(space_id))
        sources: dict[str, str] = {}
        for node, principals in sorted(owners.items()):
            if len(principals) > 1:
                self._log(
                    "warn",
                    "org.context.source_owner_conflict",
                    node=node,
                    principals=sorted(principals),
                )
                continue
            (principal,) = principals
            if principal in published:
                sources[node] = principal
        return sources

    def _stage_candidate(self, space_id: str, source: str) -> PendingRecord | None:
        username = source.removeprefix("user:")
        path = self._candidate_path(username)
        try:
            snapshot = self.runtime.facade.read_text_snapshot(space_id, path)
        except OrgFsError as error:
            if error.code == "unknown-doc":
                return None
            raise
        document = parse_document(snapshot.content)
        accepted = self.store.load_accepted()
        if accepted is not None and document.meta.version <= accepted.meta.version:
            raise OrgVersionError(
                f"incoming version {document.meta.version} must be newer than "
                f"accepted version {accepted.meta.version}"
            )
        # The owner snapshot binds accepted bytes, version, and canonical URI;
        # a concurrent move/recreate cannot splice a replacement identity into
        # provenance after the content read.
        return self.store.stage(
            document,
            source=f"{snapshot.node.uri}@{snapshot.version}",
        )

    def fetch(self, *, source: str | None, timeout: float) -> dict[str, object]:
        """M1 refresh within the bound, then stage only local replica files."""

        space = self._space(required=True)
        assert space is not None
        refreshed = self.runtime.refresh_space(space.space_id, timeout=timeout)
        deprecated = False
        if source is None:
            requested = self._candidate_users(space.space_id)
        elif source.startswith("user:"):
            self._candidate_path(source.removeprefix("user:"))
            requested = (source,)
        else:
            node_sources = self._node_sources(space.space_id)
            deprecated = True
            if source not in node_sources:
                raise OrgMigrationError(
                    ipc_errors.ORG_SOURCE_UNREACHABLE,
                    f"org-context source {source!r} has never published to this space",
                    {"availableSources": sorted(node_sources)},
                )
            requested = (node_sources[source],)
        staged: list[PendingRecord] = []
        response_count = 0
        for candidate_source in requested:
            try:
                record = self._stage_candidate(space.space_id, candidate_source)
            except (
                OrgDocumentError,
                OrgStoreError,
                OrgVersionError,
                TypeError,
            ) as error:
                response_count += 1
                self._log(
                    "warn",
                    "org.context.rejected",
                    reason="orgfs-candidate-invalid",
                    source=candidate_source,
                    detail=str(error),
                )
                continue
            if record is None:
                continue
            response_count += 1
            staged.append(record)
        result: dict[str, object] = {
            "requestedSources": list(requested),
            "responseCount": response_count,
            "receivedCount": len(staged),
            "rejectedCount": response_count - len(staged),
            "candidates": [item.to_json() for item in staged],
            "source": "orgfs",
            "refreshed": refreshed,
            "spaceId": space.space_id,
        }
        if deprecated:
            result["deprecatedSourceTarget"] = True
            result["sourceTargetHint"] = "use --from user:<name>"
        return result


__all__ = [
    "ORG_CONTEXT_SPACE_NAME",
    "ORG_FETCH_SOURCE_FIELD",
    "ORG_FETCH_SOURCE_SETTINGS_KEY",
    "OrgContextOrgFsBridge",
    "OrgMigrationError",
    "read_org_fetch_source",
    "write_org_fetch_source",
]
