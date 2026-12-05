# Local model binding storage, runtime admission and configuration

The authority is the existing desired-state SQLite database. Stage 4a composes
persisted Pi connection bindings into the common managed launch path. Stage 4b
adds three MethodSpecs projected through the existing IPC/HTTP transport and CLI;
it adds no separate transport or storage authority. GUI integration is later.

`DesiredStateStore.model_binding_store` provides prepare/finalize/cancel, status,
agent cleanup marking/takeover/rollback and destroyed-agent purge. The caller must
derive `agent_id` from `Agent.agent_id` (immutable incarnation), resolve the stable
Cell member ID, authorize the operation, and confirm external Cell/identity effects.
The storage API never resolves display names, reads a Key or grants permissions.

## Records and versions

First prepare or cleanup marking atomically promotes the root to schema 4 with the
new row. Legacy stores remain schema 3. Schema 4 survives cancellation and empty
purge; unknown versions and unknown binding fields are rejected. JSON projection
requires three arrays: `modelBindings`, `modelBindingOperations`,
`modelAgentLifecycle`. Existing fields retain their meanings. New configuration
fields are references plus exact model/Harness/mode/member-intent digest; no secrets.

Bindings have `(agentId, memberId)`, a stable `bindingRef`, `bindingRevision`,
`configuration`, `operationId` and `phase=active`. Configuration contains authKind
`connection` with connectionRef/configRevision, or `native` with nativeAuthRef;
both contain model, harness, mode and intentDigest. Model IDs are not normalized.

Operations retain `(agentId, memberId, operationId)`, requestDigest, expectedRevision,
bindingRef, candidate, phase and resultRevision. The digest is SHA-256 of UTF-8
canonical JSON (sorted keys, compact separators, Unicode preserved) containing
version=1, agentId, memberId, expectedRevision and configuration. Terminal receipts
are immutable; resultRevision describes that operation, not the current binding.
Cleanup records are keyed by agentId, with cleanupPending.entityToken/destroyAttempt.

Successful launch rows may carry `modelBinding={bindingRef,bindingRevision}`. This
is a snapshot reference, not current configuration. It requires root schema 4.
Old schema-3 binaries refuse the whole schema-4 store; enabling it is not a
reversible downgrade. A residual legacy JSON import cannot overwrite schema 4.
Adding the nullable launch column alone leaves a legacy root at schema 3; old
readers ignore that column. It does not repeat historical ghost-row migration.

## Logical binding format for S1

S1 adds a closed configuration record to the same SQLite tables and operation log. The desired-state envelope stays at version 4. The new configuration record has integer `schemaVersion=2`, `model`, `harness`, `mode`, and `intentDigest`. An earlier reader rejects this shape. The runtime derives the digest from the stable member ID, harness and exact logical model. The durable request digest also covers mode, expected revision and the Cell coordination plan. Gateway endpoints live only in the in-process execution result. A home with retained operations of another configuration format rejects new writes across all agents and members.

S2 can resolve an owned agent and member with `gateway_binding(app, params, supports=...)`. The daemon supplies the harness/mode capability predicate. Pass the closed selection to the returned coordinator's `configure_selection` method. Use `status` or `cancel` for the same member. New operations and prepared retries check the live directory. A terminal replay reads the original receipt while the gateway is offline. Before launch, `GatewayModels.prepare_launch` checks the pinned binding, pending and cleanup markers, and Cell intent on both sides of provider I/O. For session recovery, pass the session's saved logical model ID. A change to the resolved group member preserves that ID. A renamed or missing ID requires explicit reconfiguration.

### Operator cutover

At the S2 public cutover, create a new private home using `mobe init`, log in to that home, configure the provider in Magpie and explicitly select the harness, mode and current logical model. Keep the previous home intact. S1 exposes the new format internally for isolated fresh homes. The existing public configure and launch methods continue to use stage 4b until their coordinated switch. No automatic recovery step converts old connection or native references into a gateway selection.

## Transaction boundaries

All conditions and mutations use one existing StateDatabase transaction. Prepare
checks cleanup → same operation digest/receipt → other prepared → expected revision
→ new-ID capacity. A partial unique index enforces one prepared per binding.
Finalize/cancel commit binding and terminal receipt together. An agent cleanup
marker blocks every member's prepare/finalize/cancel. Marker takeover, rollback and purge
compare the exact incarnation and attempt; purge deletes the three tables' entries
for that agent in one transaction. A different incarnation is untouched.
Every write validates the resulting projection before commit; invalid output rolls
back. Prepared references match an existing binding. Finalized receipts share its
reference and cannot claim a later revision. A cancelled initial attempt at revision
zero may retain a different reference from the binding created by a later attempt.

The default capacity is 10,000 retained operations per binding. A supplied limit
must be an integer from 10,000 to 2,147,483,647; it is trusted local settings input,
not a configure payload field. Invalid capacity blocks only a new ID after earlier
checks. Full capacity does not block existing-ID replay, cancel, finalize or reads.
Receipts have no expiry/eviction. Ordinary whole-document writers must carry exactly
the committed model projection, or fail; they cannot erase or revive operations.

Errors consume existing `mobe.error.codes`: configuration-invalid (validate /
invalid-connection or operation-limit-setting), conflict (bind / revision-mismatch,
operation-digest-mismatch, operation-already-completed), incomplete (bind /
operation-in-progress, destroy-cleanup-pending), capacity-exceeded (bind /
operation-capacity). Data is a closed classification, never exception/upstream text.
Stage 4a maps incomplete configuration to HTTP 409. The existing `agent.start`
MethodSpec declares its closed phase/reason diagnostics; no new transport is added.

## Runtime admission and destruction (stage 4a)

Application writes use typed commands through the existing StatePersistenceAuthority.
An accepted cleanup write joins its original settlement before releasing the destroy
reservation. The caller cannot time out and leave an unobserved late marker.

Agent start resolves the saved binding. Lifecycle projections, desired-state launch
rows and Cell config digests retain bindingRef/bindingRevision. Restore refuses an
absent/stale snapshot. Cell facts also read the binding before the first successful
launch; the selected member's harness/model must match its recorded intent digest.
The digest includes binding revision, never grant state or Key bytes. Key rotation
and revocation do not become configuration drift or trigger a reconcile restart.
The runtime resolves the existing Secret/grant exactly once per launch, requiring
one matching authorized connection and configRevision, then rechecks binding admission.
No legacy model default or ambient credential fallback is allowed for bound launches.

This increment accepts only Pi/headless connection bindings. New native-auth bindings,
custom TUI and unsupported combinations refuse MODEL_COMBINATION_UNSUPPORTED;
existing unbound native Auth behavior is unchanged. Native-auth selection belongs
to stage 4c. Public configure/status/cancel
coordination for Pi connections is described below.

Destroy marks cleanupPending by immutable Agent.agent_id before destructive effects,
even with zero bindings; every member's new configure/start is blocked. Failure before
entity deletion can roll back only the same live incarnation and destroy attempt.
After authoritative deletion, purge removes bindings, operation receipts and marker
in one transaction. Recovery retains markers when the registry is unreadable and
purges only proven absent incarnations; a same-name replacement is untouched.
Ordinary stop leaves bindings and receipts intact. Cleanup marking promotes schema 4
even for a legacy agent without bindings, with the downgrade refusal described above.

`agent.destroy.preview` adds modelBindingCleanup counts. The field is optional in
the wire schema for compatibility with older results; this server always emits it.
Confirmation hashes
include non-secret binding/operation state, so intervening configuration invalidates
the preview. Failed destroy and idempotent replay preserve
MODEL_CONFIGURATION_INCOMPLETE / bind / destroy-cleanup-pending and entityDeleted
(true, false, or null when registry outcome is unknown). No Key enters that result.

## Public configuration (stage 4b)

`agent.model.configure`, `agent.model.status` and `agent.model.cancel` require the
trusted local operator and an owned local agent. `name` resolves to its immutable
incarnation. Optional `member` defaults to the agent URI; the actor-name alias is
normalized to that URI. A supplied member must be a harness member in that Cell.
All three have module-level MethodSpecs, closed params/results/errors and HTTP POST
projections. There is no worker permission or caller-provided trusted identity.

Configure requires `operationId`, `expectedBindingRevision` (zero for an initial
binding), `expectedCellRevision` and `configuration`: `authKind=connection`,
`harness=pi`, `mode=headless`, exact manually supplied `model`, `connectionRef`
and `configRevision`. The server derives intentDigest. Other declared harness/mode
combinations refuse `MODEL_COMBINATION_UNSUPPORTED`; no defaults or alternate Key
are substituted. Secret/grant authorization precedes preparation and is repeated
when a pending operation resumes. Saving does not start a process or call a model.

Preparation atomically stores the candidate and the original Cell member's kind/model
(including absent keys). Its immutable coordination plan contains schemaVersion=1,
cellId, expectedRevision and previousIntent. Digest version=2 includes that plan.
Existing uncoordinated operations keep digest version=1 and remain readable; public
cancel refuses them with `coordination-unavailable` because compensation is unproven.
SQLite candidate_json uses a `mobe-model-operation/v2` envelope containing
configuration and coordination. JSON operations include the closed coordination
object. Readers from stage 4a reject these new operation shapes instead of ignoring
the recovery data; no automatic downgrade is available after the first such write.

Configure performs prepare → Cell CAS → proof read → applied checkpoint → finalize.
Cell writes use the existing Cell editing service with the original incarnation ID.
The global persistence fence never spans Cell I/O. Per-Cell coordination serializes
this daemon's configure/cancel requests; external writers are checked by Cell CAS.
A failed/unknown Cell effect leaves prepared durable and launch blocked. A retry
with the same ID, digest and expected revisions resumes; a different digest conflicts.
The operation's terminal receipt is immutable even after a later configuration.

Cancel requires operationId and expectedBindingRevision. It first persists the
cancelling choice, then restores only kind/model while retaining other Cell changes.
Unknown results or conflicting member intent keep the blocker. A proof read permits
the compensated checkpoint and atomic cancelled receipt. A crash between compensation
and its checkpoint can be retried without another Cell write. Configure cannot finalize
an operation already cancelling; a finalized operation cannot be cancelled.

Status is read-only: current binding and the requested/pending operation receipt are
distinct. Cell revision and intentMatches are null when observation is unavailable.
`runtime=not-verified` never claims a running process. cleanupPending is observable;
it refuses new configure/cancel and start across every member of that incarnation.
No operation response contains Key bytes. Transport deadlines do not cancel durable
configuration writes; after a lost response, inspect status or explicitly retry the
same operation ID and payload, never a newly generated ID.

`mobe config set modelBinding.operationLimit 20000` writes the existing private
settings.json atomically and offline, preserving other settings. Default=10000;
valid range=10000..2147483647. It affects the next new operation. Invalid/unreadable
settings refuse new IDs; replay/cancel/finalize of existing operations remain usable.
The offline writer has a single exact import exception in both CLI architecture
gates; the shrink-only baselines are unchanged. Its count, path and public symbol
are pinned, and extra imports remain violations. No configure/status/cancel business
operation is exempted from daemon requests.
Capacity refusal maps to HTTP 409 with bind/operation-capacity. Additional closed
diagnostics include bind/cell-revision-mismatch, cell-intent-mismatch,
agent-incarnation-changed, state-unreadable and cell-outcome-unknown; see MethodSpec
for the authoritative per-code reason lists.
