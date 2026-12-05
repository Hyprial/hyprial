"""DesiredStateStore core: load/save, runtime schema gate and the harness lifecycle journal operations."""

from __future__ import annotations
from mobe.core.runtime.agent.desired_state.documents import (
    StoppedHarnessSuperseded,
    _apply_create_resource,
    _apply_delete_resource,
    _new_stored_receipt,
    _receipt_by_attempt,
    _reconcile_resource,
    _resource_map,
    _stored_receipt,
    _with_external_resource,
    check_harness_member_owner,
    harness_receipt_in_flight,
)

import sqlite3
import threading
import weakref
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from mobe.core.runtime.agent.desired_state.sqlite  import DesiredStateSqliteShadow
from mobe.core.app.state_db  import StateDatabase
from mobe.kernel  import (
    MutationProvenance,
    )
from mobe.core.app.lifecycle.lifecycle_receipts  import (
    StoredLifecycleReceipt,
)
from mobe.kernel import DomainEffectClaim
from mobe.kernel import LifecycleMutationRequest
from mobe.kernel import DesiredStateError, HarnessLaunchSpec  # canonical defs (MP-1)
from mobe.kernel import MemberLaunchKey

from .documents import (
    DesiredState,
    SUPPORTED_SCHEMA_VERSIONS,
)
from .sessions import _DesiredStateSessionsMixin
from .store_io import _DesiredStateStoreIoMixin
from .services import ServiceConnection, ServiceGrantOrigin, ServiceRegistry
from .settlements import _HarnessSettlementStoreMixin
from .bindings.store import ModelBindingStore
from .bindings.schema import migrate_launch_reference


_STORES_BY_DB_PATH: "weakref.WeakValueDictionary[Path, DesiredStateStore]" = (
    weakref.WeakValueDictionary()
)


_STORE_REGISTRY_LOCK = threading.Lock()

# A config-rebind fence is held only across one binding CAS and the read that
# proves it; waiting longer than this means another authority holder is stuck
# and the rebind must fail closed instead of pinning a daemon thread.
_CONFIG_REBIND_FENCE_TIMEOUT_S = 60.0


def _collect_retired_rows(
    db: sqlite3.Connection, *, margin: int, batch: int
) -> tuple[tuple[str, str], ...]:
    rows = db.execute(
        "SELECT r.domain,r.resource_key FROM lifecycle_resources r "
        "WHERE r.domain='harness' AND r.active=0 "
        "AND NOT EXISTS (SELECT 1 FROM lifecycle_receipts x "
        "WHERE x.domain=r.domain AND x.resource_key=r.resource_key) "
        "AND NOT EXISTS (SELECT 1 FROM harnesses h WHERE "
        "r.resource_key='harness:'||h.harness||':'||COALESCE(NULLIF(h.member,''),h.name)) "
        "ORDER BY r.rowid DESC LIMIT ? OFFSET ?",
        (batch, margin),
    ).fetchall()
    keys = tuple((str(row[0]), str(row[1])) for row in rows)
    db.executemany(
        "DELETE FROM lifecycle_resources WHERE domain=? AND resource_key=?", keys
    )
    return keys


def _register_store(store: "DesiredStateStore") -> None:
    key = store.state_db.path.resolve()
    with _STORE_REGISTRY_LOCK:
        existing = _STORES_BY_DB_PATH.get(key)
        if existing is not None and existing is not store and (
            existing.legacy_path != store.legacy_path
        ):
            raise DesiredStateError(
                "two desired-state stores with different documents share one "
                f"state directory ({existing.legacy_path} and {store.legacy_path}); "
                "the SQLite authority is one document per state dir -- give this "
                "store its own state directory"
            )
        _STORES_BY_DB_PATH[key] = store


class DesiredStateStore(
    _HarnessSettlementStoreMixin,
    _DesiredStateSessionsMixin,
    _DesiredStateStoreIoMixin,
):

    @property
    def model_binding_store(self) -> ModelBindingStore:
        return ModelBindingStore(self)

    def __init__(self, legacy_path: Path, state_db: StateDatabase | None = None) -> None:
        self.legacy_path = Path(legacy_path)
        self.versioned_path = Path(f"{legacy_path}.v1")
        self._lock = threading.RLock()
        # U0a-2: the shared state database.  Same file the lifecycle journal
        # uses; when the caller (DaemonApplication) passes one instance, the
        # desired-state store and the journal write through the SAME
        # serialized connection owner, so in-process write contention
        # disappears by construction.  ``None`` (every standalone
        # construction, all tests) means: own the derived path.
        # File creation stays lazy: read-only stores leave no new files.
        self.state_db = (
            state_db
            if state_db is not None
            else StateDatabase(self.legacy_path.parent / "lifecycle-operations.sqlite3")
        )
        self._sqlite_shadow = DesiredStateSqliteShadow(self.state_db)
        # The SQLite authority is ONE document per state dir.  Two stores
        # pointing at different documents in the same directory would
        # silently clobber each other's committed state -- refuse loudly.
        _register_store(self)
        # Absorb homes from earlier builds (or finish an interrupted
        # migration) before the first read.
        self._published_state: DesiredState | None = None
        with self._lock:
            self._migrate_into_sqlite()
            # U0b: add the harnesses.status column (and resolve rows whose
            # last lifecycle attempt never settled) on pre-U0b databases.
            # Guarded by file existence so read-only stores still leave no
            # new files behind.
            if self.state_db.exists():
                self._sqlite_shadow.migrate_harness_status()
                self._sqlite_shadow.migrate_interactive_process_identity()
                self._sqlite_shadow.migrate_adapters()
                migrate_launch_reference(self.state_db)

    def harness_spec(
        self, name: str, *, excluding: str | None = None
    ) -> HarnessLaunchSpec | None:
        """One unambiguous worker row by name; adapters never match.

        The file store has no published projection to read from, so this
        reads the document once; the daemon's port serves it from memory.
        """

        from mobe.core.runtime.harness.capabilities import worker_spec

        return worker_spec(self.load().harnesses, name, excluding=excluding)

    def load(self) -> DesiredState:
        """Read the desired state from SQLite (the only storage).

        The document written by the last committed transaction is the
        authority.  ``None`` here means a genuinely fresh home: the
        migration ran at construction and found nothing to import.
        """

        with self._lock:
            document = self._sqlite_shadow.read_document()
            state = (
                DesiredState()
                if document is None
                else DesiredState.from_json(document)
            )
            self._published_state = state
            return state

    def published_state(self) -> DesiredState:
        """Return the state already read or committed by this store owner."""

        with self._lock:
            return self.load() if self._published_state is None else self._published_state

    def _publish_incremental(self, state: DesiredState) -> None:
        with self.state_db.read() as db:
            version = db.execute("SELECT schema_version FROM root_state WHERE id=1").fetchone()
        if version and version[0] >= 4:
            self.load()
            return
        self._published_state = state

    def save(self, state: DesiredState) -> None:
        if type(state.schema_version) is not int or state.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise DesiredStateError(
                f"unsupported desired-state schema version {state.schema_version!r}"
            )
        with self._lock:
            payload = state.to_json()
            validated = DesiredState.from_json(payload)
            document = validated.to_json()
            # The SQLite transaction is the only write and the only commit
            # point (U0a-2): a failure here lands nothing; a success is
            # immediately the authority.  No projection, no fallback, no
            # compensation -- one storage, no cross-storage window.
            self._sqlite_shadow.write_document(document)
            self._published_state = validated

    @contextmanager
    def config_rebind_fence(self) -> Iterator["DesiredStateStore"]:
        """Reserve the desired-state authority across one binding mutation.

        A config rebind proves quiescence and then mutates durable identity
        config. Holding this fence across both turns two separate facts into
        one: every desired-state writer commits either before the proof (and
        the proof is false) or after the mutation (and the proof stays true).
        Reentrant, so the fenced owner may still read or stage state itself.
        The yielded view reads the durable document, not a projection a
        blocked writer may not have published yet.
        """

        if not self._lock.acquire(timeout=_CONFIG_REBIND_FENCE_TIMEOUT_S):
            raise DesiredStateError(
                "desired-state authority stayed reserved; the configuration "
                "rebind quiescence proof cannot be extended"
            )
        try:
            yield self
        finally:
            self._lock.release()

    def set_service_connection(
        self, name: str, local_port: int, grant_origin: ServiceGrantOrigin | None = None,
    ) -> DesiredState:
        connection = ServiceConnection(name, local_port, grant_origin, origin_known=True)
        with self._lock:
            state = self.load()
            connections = {item.name: item for item in state.service_connections}
            connections[connection.name] = connection
            updated = replace(
                state,
                service_connections=tuple(connections[key] for key in sorted(connections)),
            )
            self.save(updated)
            return self.load()

    def remove_service_connection(self, name: str) -> DesiredState:
        if not isinstance(name, str) or not name:
            raise TypeError("service connection name must be a non-empty string")
        with self._lock:
            state = self.load()
            updated = replace(
                state,
                service_connections=tuple(
                    item for item in state.service_connections if item.name != name
                ),
            )
            self.save(updated)
            return self.load()

    def set_service_registry(
        self, cache: Mapping[str, object] | ServiceRegistry | None
    ) -> DesiredState:
        if cache is None:
            registry = None
        elif isinstance(cache, ServiceRegistry):
            registry = cache
        elif isinstance(cache, Mapping):
            registry = ServiceRegistry.from_json(cache)
        else:
            raise TypeError("service registry must be a mapping, ServiceRegistry, or None")
        with self._lock:
            updated = replace(self.load(), service_registry=registry)
            self.save(updated)
            return self.load()

    def require_runtime_schema(self) -> None:
        with self._lock:
            self.save(self.load())

    def apply_harness_lifecycle(
        self,
        request: LifecycleMutationRequest,
        *,
        generation: int | None = None,
        version: int | None = None,
    ) -> tuple[MutationProvenance, bool]:
        """Commit the lifecycle fence and receipt; ensure rows wait for U0b.

        Allen 2026-09-03: ``mobe agent start`` must leave desired-state trace only
        AFTER the process is actually up, so an EnsureHarnessCommand here
        writes the resource fence and the (incomplete) receipt -- the
        idempotency and rollback machinery -- but NOT the harnesses row.
        The row lands in the same save as the receipt completion via
        :meth:`confirm_harness_lifecycle`, called from the start-success
        event.  RemoveHarnessCommand still deletes the row here (a removal
        whose process effect is in flight owns "gone" immediately, exactly
        as before).
        """

        from mobe.core.runtime.harness.runtime.ports  import EnsureHarnessCommand, RemoveHarnessCommand

        payload = request.payload
        if not isinstance(payload, (EnsureHarnessCommand, RemoveHarnessCommand)):
            raise TypeError(f"unsupported Harness lifecycle payload: {type(payload).__name__}")
        harness = payload.spec.harness if isinstance(payload, EnsureHarnessCommand) else payload.harness
        name = payload.spec.name if isinstance(payload, EnsureHarnessCommand) else payload.name
        member = (payload.spec.member or payload.spec.name) if isinstance(payload, EnsureHarnessCommand) else (payload.member or payload.name)
        key = f"harness:{harness}:{member}"
        launch_key = MemberLaunchKey(member, harness)
        with self._lock:
            state = self.published_state()
            check_harness_member_owner(state, launch_key, name)
            replay = _stored_receipt(state, "harness", request, key)
            if replay is not None:
                return replay.provenance, True
            harnesses = {
                MemberLaunchKey(item.member or item.name, item.harness): item
                for item in state.harnesses
            }
            current = harnesses.get(MemberLaunchKey(member, harness))
            resources = _resource_map(state)
            resource = resources.get(("harness", key))
            row_active = current is not None
            if resource is None or (
                resource.active != row_active and not harness_receipt_in_flight(state, resource)
            ):
                resource = _reconcile_resource(
                    resource, "harness", key, row_active,
                    {} if current is None else current.to_json(),
                )
            restored_stopped = False
            if isinstance(payload, EnsureHarnessCommand):
                desired = HarnessLaunchSpec.from_json(
                    payload.spec.to_payload(), "lifecycle.harness"
                )
                if payload.retained_stopped is not None:
                    if current != payload.retained_stopped or current.status != "stopped":
                        raise StoppedHarnessSuperseded("The stopped member changed before resume.")
                    resource = replace(resource, active=False)
                changed, created, resource = _apply_create_resource(
                    resource,
                    request.expected_resource_token,
                    desired.to_json(),
                )
                # U0b: no harnesses row here.  The row (and its
                # status="running") is written by confirm_harness_lifecycle
                # when the start actually succeeds; a start that never
                # succeeds leaves no trace, by design.
            else:
                changed, created, resource = _apply_delete_resource(
                    resource,
                    request.expected_resource_token,
                    {} if current is None else current.to_json(),
                )
                if payload.restore_stopped is not None:
                    snapshot = payload.restore_stopped
                    if (snapshot.name != name or (snapshot.member or snapshot.name) != member
                            or snapshot.harness != harness or snapshot.status != "stopped"):
                        raise ValueError("stopped snapshot does not identify the removed member")
                    if changed:
                        harnesses[launch_key] = snapshot
                        resource = replace(resource, payload=snapshot.to_json())
                        restored_stopped = True
                    elif not payload.stop_owned_runtime:
                        raise StoppedHarnessSuperseded("The resumed member is no longer owned by this attempt.")
                    changed, created = True, False
                elif changed and not payload.keep_intent:
                    harnesses.pop(launch_key, None)
            resources[("harness", key)] = resource
            provenance = MutationProvenance(created, changed, resource.resource_token)
            receipt = _new_stored_receipt(
                "harness",
                request,
                key,
                provenance,
                completed=False,
                generation=generation,
                version=version,
            )
            updated = replace(
                state,
                harnesses=tuple(harnesses[item] for item in sorted(harnesses)),
                lifecycle_resources=tuple(resources[item] for item in sorted(resources)),
                lifecycle_receipts=(*state.lifecycle_receipts, receipt),
            )
            removed_harness = (
                (harness, name, member)
                if isinstance(payload, RemoveHarnessCommand)
                and changed
                and not payload.keep_intent
                and payload.restore_stopped is None
                else None
            )
            if not restored_stopped and self._sqlite_shadow.upsert_lifecycle_rows(
                resource.to_json(), receipt.to_json(), removed_harness
            ):
                self._publish_incremental(updated)
            else:
                self.save(updated)
            return provenance, False

    def confirm_harness_lifecycle(
        self,
        attempt_token: str,
        resource_token: str,
        spec: HarnessLaunchSpec,
        *,
        generation: int | None = None,
        version: int | None = None,
    ) -> bool:
        """Complete an Ensure receipt AND write its desired-state row.

        This is the U0b commit point: called only from the start-success
        event, it lands the harnesses row (status "running" -- the process
        is up) and the completed receipt in ONE save.  If a row already
        exists (re-ensure of a running or previously failed harness) it is
        rewritten from ``spec`` with status "running": the spec that just
        started IS the user's latest intent, and an explicit start is the
        documented way out of ``failed``.
        """

        with self._lock:
            state = self.load()
            found = _receipt_by_attempt(state, "harness", attempt_token)
            if found is None or found.provenance.resource_token != resource_token:
                return False
            harnesses = {
                MemberLaunchKey(item.member or item.name, item.harness): item
                for item in state.harnesses
            }
            if found.completed:
                return True
            key = MemberLaunchKey(spec.member or spec.name, spec.harness)
            resource_key = ("harness", f"harness:{key.harness}:{key.member}")
            resources = _resource_map(state)
            resource = resources.get(resource_key)
            current = harnesses.get(key)
            if (found.resource_key != resource_key[1] or resource is None or not resource.active
                    or resource.resource_token != resource_token
                    or resource.payload.get("name") != spec.name
                    or (current is not None and current.name != spec.name)):
                return False
            harnesses[key] = running = replace(spec, status="running")
            resources[resource_key] = replace(resource, payload=running.to_json())
            updated_receipt = replace(
                found,
                completed=True,
                generation=found.generation if generation is None else generation,
                version=found.version if version is None else version,
            )
            self.save(
                replace(
                    state,
                    harnesses=tuple(harnesses[item] for item in sorted(harnesses)),
                    lifecycle_resources=tuple(resources[item] for item in sorted(resources)),
                    lifecycle_receipts=tuple(
                        updated_receipt if item is found else item
                        for item in state.lifecycle_receipts
                    ),
                )
            )
            return True

    def mark_harness_failed(self, harness: str, name: str, member: str | None = None) -> bool:
        """Persist "ran before, did not come back" for an existing row.

        U0b/Allen 2026-09-03: a harness whose last known result was running
        and whose (re)start did not come up is recorded as ``failed`` --
        displayed, never auto-retried.  No-op (False) when no row exists: a
        start that never succeeded leaves no trace, so there is nothing to
        mark.
        """

        return self._mark_harness_status(harness, name, member, "failed")

    def mark_harness_stopped(self, harness: str, name: str, member: str | None = None) -> bool:
        """Shelve an existing launch row without losing its session reference."""

        return self._mark_harness_status(harness, name, member, "stopped")

    def shelve_terminal_launch(self, spec: HarnessLaunchSpec, resource_token: str) -> bool:
        """Stop only the interactive launch observed before reading its terminal."""
        if spec.headless or spec.status != "running" or not resource_token:
            return False
        return self._mark_harness_status(
            spec.harness, spec.name, spec.member, "stopped", expected=(spec, resource_token)
        )

    def _mark_harness_status(
        self, harness: str, name: str, member: str | None, status: str,
        *, expected: tuple[HarnessLaunchSpec, str] | None = None,
    ) -> bool:
        with self._lock:
            state = self.load()
            harnesses = {
                MemberLaunchKey(item.member or item.name, item.harness): item
                for item in state.harnesses
            }
            key = MemberLaunchKey(member or name, harness)
            current = harnesses.get(key)
            if current is None or current.name != name:
                return False
            if expected is not None:
                observed, token = expected
                resource = _resource_map(state).get(("harness", f"harness:{harness}:{key.member}"))
                if (current != observed or resource is None or not resource.active
                        or resource.resource_token != token or harness_receipt_in_flight(state, resource)):
                    return False
            if current.status == status:
                return True
            harnesses[key] = updated_spec = replace(current, status=status)
            updated = replace(state, harnesses=tuple(harnesses[item] for item in sorted(harnesses)))
            if status == "stopped":
                updated = _with_external_resource(
                    updated, "harness", f"harness:{harness}:{key.member}", True, updated_spec.to_json(),
                )
            self.save(updated)
            return True

    def record_harness_lifecycle_failure(
        self, attempt_token: str, resource_token: str
    ) -> int:
        """Persist one failed internal process effect and return its count."""

        with self._lock:
            state = self.load()
            found = _receipt_by_attempt(state, "harness", attempt_token)
            if (
                found is None
                or found.provenance.resource_token != resource_token
                or found.completed
            ):
                raise ValueError("Harness lifecycle failure receipt mismatch")
            updated_receipt = replace(found, attempts=found.attempts + 1)
            self.save(
                replace(
                    state,
                    lifecycle_receipts=tuple(
                        updated_receipt if item is found else item
                        for item in state.lifecycle_receipts
                    ),
                )
            )
            return updated_receipt.attempts

    def complete_harness_lifecycle(
        self,
        attempt_token: str,
        resource_token: str,
        *,
        generation: int | None = None,
        version: int | None = None,
    ) -> bool:
        with self._lock:
            state = self.load()
            found = _receipt_by_attempt(state, "harness", attempt_token)
            if found is None or found.provenance.resource_token != resource_token:
                return False
            if found.completed:
                return True
            self.save(
                replace(
                    state,
                    lifecycle_receipts=tuple(
                        replace(
                            item,
                            completed=True,
                            generation=(
                                item.generation if generation is None else generation
                            ),
                            version=item.version if version is None else version,
                        )
                        if item is found
                        else item
                        for item in state.lifecycle_receipts
                    ),
                )
            )
            return True

    def incomplete_harness_lifecycle_resources(self) -> tuple[str, ...]:
        """Resource keys whose process effect still owns retry custody."""

        state = self.load()
        return tuple(
            sorted(
                receipt.resource_key.removeprefix("harness:")
                for receipt in state.lifecycle_receipts
                if receipt.domain == "harness" and not receipt.completed
            )
        )

    def incomplete_harness_lifecycle_receipts(
        self,
    ) -> tuple[StoredLifecycleReceipt, ...]:
        state = self.load()
        return tuple(
            receipt
            for receipt in state.lifecycle_receipts
            if receipt.domain == "harness" and not receipt.completed
        )

    def harness_lifecycle_receipt(
        self, attempt_token: str
    ) -> StoredLifecycleReceipt | None:
        return _receipt_by_attempt(self.load(), "harness", attempt_token)

    def rollback_harness_lifecycle(
        self, attempt_token: str, resource_token: str
    ) -> bool:
        """Rollback only while the committed resource still owns its token."""

        with self._lock:
            state = self.load()
            receipt = _receipt_by_attempt(state, "harness", attempt_token)
            if receipt is None or receipt.provenance.resource_token != resource_token:
                return False
            resources = _resource_map(state)
            resource = resources.get(("harness", receipt.resource_key))
            if resource is None or resource.resource_token != resource_token:
                self.save(
                    replace(
                        state,
                        lifecycle_receipts=tuple(
                            item
                            for item in state.lifecycle_receipts
                            if item is not receipt
                        ),
                    )
                )
                return False
            harnesses = {
                MemberLaunchKey(item.member or item.name, item.harness): item
                for item in state.harnesses
            }
            key = receipt.resource_key.removeprefix("harness:")
            harness, member = key.split(":", 1)
            launch_key = MemberLaunchKey(member, harness)
            if receipt.provenance.changed:
                if resource.active:
                    current = harnesses.get(launch_key)
                    if current is not None and current.status == "stopped":
                        resource = replace(resource, active=False, payload=current.to_json())
                    else:
                        harnesses.pop(launch_key, None)
                        resource = replace(resource, active=False)
                else:
                    restored = HarnessLaunchSpec.from_json(
                        resource.payload, "lifecycle.rollback.harness"
                    )
                    harnesses[launch_key] = restored
                    resource = replace(resource, active=True)
            resources[("harness", receipt.resource_key)] = resource
            self.save(
                replace(
                    state,
                    harnesses=tuple(harnesses[item] for item in sorted(harnesses)),
                    lifecycle_resources=tuple(
                        resources[item] for item in sorted(resources)
                    ),
                    lifecycle_receipts=tuple(
                        item for item in state.lifecycle_receipts if item is not receipt
                    ),
                )
            )
            return True

    def fail_harness_removal(self, attempt_token: str, resource_token: str) -> bool:
        """Settle a failed stop without undoing the admitted removal intent.

        The receipt AND current resource token authorize this transaction. A
        stale failure may retire its own receipt, never a replacement's row.
        Explicitly delete the row here too: admission's earlier delete is not
        evidence that the row is still absent at terminal settlement.
        """
        with self._lock:
            state = self.load()
            receipt = _receipt_by_attempt(state, "harness", attempt_token)
            if (receipt is None or receipt.completed
                    or receipt.provenance.resource_token != resource_token):
                return False
            resources = _resource_map(state)
            resource = resources.get(("harness", receipt.resource_key))
            owns_resource = (
                receipt.provenance.created_by_operation
                and resource is not None
                and resource.resource_token == resource_token
            )
            harnesses = state.harnesses
            if owns_resource:
                harness, member = receipt.resource_key.removeprefix("harness:").split(":", 1)
                harnesses = tuple(item for item in harnesses
                                 if MemberLaunchKey(item.member or item.name, item.harness)
                                 != MemberLaunchKey(member, harness))
                resources[("harness", receipt.resource_key)] = replace(resource, active=False)
            self.save(replace(
                state,
                harnesses=harnesses,
                lifecycle_resources=tuple(resources[key] for key in sorted(resources)),
                lifecycle_receipts=tuple(item for item in state.lifecycle_receipts
                                         if item is not receipt),
            ))
            return owns_resource

    def lifecycle_effect_claims(self) -> tuple[DomainEffectClaim, ...]:
        """Every durable receipt as a backfill claim (U0c startup input)."""

        return tuple(
            DomainEffectClaim(
                receipt.operation_id,
                receipt.attempt_token,
                receipt.provenance.changed,
                receipt.provenance.created_by_operation,
                receipt.provenance.resource_token,
            )
            for receipt in self.load().lifecycle_receipts
        )

    def _journal_effect_completed(
        self, operation_id: str, attempt_token: str
    ) -> bool:
        """Whether the shared-db journal already settled this attempt.

        The desired-state tables and the lifecycle journal live in one
        SQLite file (U0a-2), so the receipt expiry can ask the journal
        directly which admissions the backfill left unsettled.
        """

        if not self.state_db.exists():
            return False
        try:
            with self.state_db.read() as db:
                row = db.execute(
                    "SELECT status FROM lifecycle_effects "
                    "WHERE operation_id = ? AND attempt_token = ?",
                    (operation_id, attempt_token),
                ).fetchone()
        except sqlite3.OperationalError:
            # A database that predates the journal (or a read-only home)
            # cannot account for any attempt -- treat as unsettled.
            return False
        return row is not None and str(row[0]) == "completed"

    def expire_interrupted_lifecycle_receipts(self) -> tuple[int, int]:
        """U0c: no lifecycle receipt crosses a daemon generation.

        Allen 2026-09-03: which step of a saga is done only matters in
        memory within one generation, so at startup every durable receipt
        belongs to a dead generation.  The restart compensates from the
        journal -- ``backfill_domain_attested_effects`` has already journaled
        what these receipts attest -- and re-runs from desired-state; it
        never replays an old attempt token.

        Receipts whose journal effect is STILL unsettled after the backfill
        are orphans of a saga the journal no longer knows (lost/legacy
        databases, receipts written outside a saga): the harness domain's
        own rollback undoes those admissions (fence flip + row restore --
        this is also what collects the U0b "ghost receipts" on homes whose
        journal predates them); every other receipt is deleted outright
        (retirement crash windows -- completed-unretired and
        retired-unconfirmed -- and session-domain orphans, whose undo
        without a plan would be guesswork).  Resource fences are otherwise
        NOT touched: they carry the tokens the journal's completed effects
        reference, which is exactly the compensation input the restart is
        about to use.  Returns ``(rolled_back, deleted)``.
        """

        rolled_back = 0
        with self._lock:
            for receipt in self.load().lifecycle_receipts:
                if receipt.completed:
                    # A completed effect's undo is compensation's job; a
                    # journal-unaccounted completed receipt is dead weight
                    # (orphan of a lost journal), deleted below.
                    continue
                if self._journal_effect_completed(
                    receipt.operation_id, receipt.attempt_token
                ):
                    continue
                if receipt.domain == "harness" and self.rollback_harness_lifecycle(
                    receipt.attempt_token, receipt.provenance.resource_token
                ):
                    rolled_back += 1
            state = self.load()
            deleted = len(state.lifecycle_receipts)
            if deleted:
                self.save(replace(state, lifecycle_receipts=()))
        return rolled_back, deleted

    def retire_lifecycle_receipt(
        self, domain: str, attempt_token: str, resource_token: str
    ) -> bool:
        with self._lock:
            state = self.published_state()
            found = next(
                (
                    item
                    for item in state.lifecycle_receipts
                    if item.domain == domain and item.attempt_token == attempt_token
                ),
                None,
            )
            if (
                found is None
                or found.provenance.resource_token != resource_token
                or not found.completed
            ):
                return False
            if found.retired:
                return True
            receipts = tuple(
                replace(item, retired=True) if item is found else item
                for item in state.lifecycle_receipts
            )
            updated = replace(state, lifecycle_receipts=receipts)
            if self._sqlite_shadow.retire_lifecycle_receipt(
                domain, attempt_token, resource_token
            ):
                self._publish_incremental(updated)
            else:
                self.save(updated)
            return True

    def confirm_lifecycle_receipt_retired(
        self, domain: str, attempt_token: str, resource_token: str
    ) -> bool:
        with self._lock:
            state = self.published_state()
            found = next(
                (
                    item
                    for item in state.lifecycle_receipts
                    if item.domain == domain and item.attempt_token == attempt_token
                ),
                None,
            )
            if found is None:
                return False
            if not found.retired or found.provenance.resource_token != resource_token:
                raise ValueError("lifecycle receipt retirement mismatch")
            updated = replace(
                state,
                lifecycle_receipts=tuple(
                    item for item in state.lifecycle_receipts if item is not found
                ),
            )
            keys: tuple[tuple[str, str], ...] = ()
            if self._sqlite_shadow.has_document():
                with self.state_db.transaction() as db:
                    root = db.execute(
                        "SELECT 1 FROM root_state WHERE id=1"
                    ).fetchone()
                    deleted = (
                        db.execute(
                            "DELETE FROM lifecycle_receipts WHERE domain=? "
                            "AND attempt_token=? AND resource_token=? AND retired=1",
                            (domain, attempt_token, resource_token),
                        )
                        if root is not None
                        else None
                    )
                    keys = (
                        _collect_retired_rows(db, margin=128, batch=4)
                        if deleted is not None and deleted.rowcount == 1
                        else ()
                    )
                persisted = deleted is not None and deleted.rowcount == 1
            else:
                persisted = False
            if persisted:
                removed = set(keys)
                self._publish_incremental(replace(
                    updated,
                    lifecycle_resources=tuple(
                        item for item in updated.lifecycle_resources
                        if (item.domain, item.resource_key) not in removed
                    ),
                ))
            else:
                self.save(updated)
            return True

    def publish_shared_receipt_retirement(
        self, domain: str, attempt_token: str, resource_token: str
    ) -> DesiredState:
        """Publish a receipt deletion committed by the shared journal transaction."""

        with self._lock:
            state = self.published_state()
            receipts = tuple(
                item
                for item in state.lifecycle_receipts
                if not (
                    item.domain == domain
                    and item.attempt_token == attempt_token
                    and item.provenance.resource_token == resource_token
                )
            )
            self._publish_incremental(replace(state, lifecycle_receipts=receipts))
            self.collect_retired_lifecycle_resources()
            return self.published_state()

    def collect_retired_lifecycle_resources(
        self, *, margin: int = 128, batch: int = 4
    ) -> int:
        """Boundedly collect old inactive harness fences with no live owner."""

        if margin < 0 or batch < 1:
            raise ValueError("lifecycle resource cleanup bounds are invalid")
        with self._lock:
            state = self.published_state()
            if not self._sqlite_shadow.has_document():
                return 0
            with self.state_db.transaction() as db:
                keys = _collect_retired_rows(db, margin=margin, batch=batch)
            if keys:
                removed = set(keys)
                self._publish_incremental(replace(
                    state,
                    lifecycle_resources=tuple(
                        item for item in state.lifecycle_resources
                        if (item.domain, item.resource_key) not in removed
                    ),
                ))
            return len(keys)

    def upsert_harness(self, spec: HarnessLaunchSpec) -> DesiredState:
        with self._lock:
            state = self.load()
            harnesses = {
                MemberLaunchKey(item.member or item.name, item.harness): item
                for item in state.harnesses
            }
            # U0b: staging is an intent change, not a result change -- an
            # existing row keeps its last-known-result status (a failed
            # harness stays failed until an explicit start confirms it up);
            # a brand-new row starts at "running" so declared-then-restored
            # staging keeps its pre-U0b behavior.
            key = MemberLaunchKey(spec.member or spec.name, spec.harness)
            check_harness_member_owner(state, key, spec.name)
            previous = harnesses.get(key)
            harnesses[key] = (
                spec if previous is None else replace(spec, status=previous.status)
            )
            updated = replace(
                state,
                harnesses=tuple(
                    sorted(
                        harnesses.values(),
                        key=lambda item: (item.harness, item.name, item.member or item.name),
                    )
                ),
            )
            updated = _with_external_resource(
                updated,
                "harness",
                f"harness:{spec.harness}:{spec.member or spec.name}",
                True,
                harnesses[key].to_json(),
            )
            self.save(updated)
            return updated

    def remove_harness(self, harness: str, name: str, member: str | None = None) -> DesiredState:
        with self._lock:
            state = self.load()
            updated = replace(
                state,
                harnesses=tuple(
                    item
                    for item in state.harnesses
                    if not (
                        item.harness == harness
                        and item.name == name
                        and (member is None or (item.member or item.name) == member)
                    )
                ),
            )
            for previous in state.harnesses:
                previous_member = previous.member or previous.name
                if previous.harness == harness and previous.name == name and member in (None, previous_member):
                    updated = _with_external_resource(
                        updated, "harness", f"harness:{harness}:{previous_member}",
                        False, previous.to_json(),
                    )
            self.save(updated)
            return updated
