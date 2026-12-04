# Decision record (kernel/interface, W2B-1 2026-11-21):
# - Re-exports the narrow OS compatibility primitives added to manysys in W2B-1
#   (darwin_process_start_time, executable_filename, file_modes_are_significant,
#   host_machine_identifier, open_descriptor_count, posix_runtime_bus_dir,
#   probe_process_group_or_pid, process_cpu_sample, process_parent_pid,
#   scoped_process_birth_marker, terminate_fenced_process).
"""Explicit shared contracts and primitives for the five-domain architecture."""

from typing import TYPE_CHECKING

import mobe.kernel.impl.contracts.channels.worker_channel as _worker_channel
import mobe.kernel.impl.manysys.interface as manysys

from mobe.kernel.impl.configuration.home import (
    child_state_environment,
    configured_mobe_home,
    configured_harness_state_dir,
    default_mobe_home,
    MOBEHomeNotInitialized,
    initialize_mobe_home,
    require_initialized_mobe_home,
)
from mobe.kernel.impl.configuration.persistent_config import (
    atomic_json_write,
    ChannelConfiguration,
    ChannelRouteConfig,
    LarkGatewayConfig,
    PersistentConfigError,
    PersistentConfigStore,
    PersistentConfiguration,
)
from mobe.kernel.impl.contracts.channels.channel import (
    channel_generation,
    CHANNEL_HEARTBEAT_INTERVAL_SECONDS,
    CHANNEL_LIVENESS_TTL_SECONDS,
    CHANNEL_PROTOCOL_VERSION,
    safe_channel_build_version,
)
from mobe.kernel.impl.contracts.channels.forwarding import (
    DEFAULT_PEER_PORT,
    FORWARDING_COMMAND_ENV,
    FORWARDING_UP_ENV,
    MEMBERSHIP_BUDGETS,
    MEMBERSHIP_REPLY_MARGIN_SECONDS,
    SERVICE_CONTROL_TIMEOUT_SECONDS,
    SERVICE_RECONCILE_INTERVAL_SECONDS,
    SERVICE_REGISTRY_READ_TIMEOUT_SECONDS,
)
from mobe.kernel.impl.contracts.channels.teleport_budget import (
    TELEPORT_BUDGET,
    TeleportBudget,
)
from mobe.kernel.impl.contracts.channels.lark import (
    lark_recovery_coverage,
)
from mobe.kernel.impl.contracts.channels.worker_channel import (
    bound_request,
    GUEST_WORKER_STATE,
    MAX_FRAME_BYTES,
    WorkerBinding,
    WorkerChannelError,
)
from mobe.kernel.impl.contracts.daemon import (
    ipc_errors,
)
from mobe.kernel.impl.contracts.daemon.daemon_diagnostics import (
    DAEMON_STARTUP_PHASES,
    DaemonStartupPhase,
)
from mobe.kernel.impl.contracts.daemon.daemon_launch import (
    DAEMON_LAUNCH_ID_ENV,
    DaemonLaunchResult,
    SERVICE_MANAGED_ENV,
)
from mobe.kernel.impl.contracts.daemon.daemon_teardown import (
    DAEMON_CLOSE_BUDGET_SECONDS,
    DAEMON_CLOSE_STEP_BUDGETS,
    DAEMON_EXIT_BACKSTOP_SECONDS,
    TEARDOWN_BUDGETED_SECONDS,
    TURN_HOOK_CLOSE_TIMEOUT_SECONDS,
)
from mobe.kernel.impl.contracts.daemon.ipc_errors import (
    DaemonRequestError,
    ORGFS_CONTENT_PENDING,
)
from mobe.kernel.impl.contracts.daemon.legacy_error_codes import (
    LEGACY_KEBAB_CODES,
    is_declared_error_code,
)
from mobe.kernel.impl.contracts.daemon.http_params import project_http_params_schema
from mobe.kernel.impl.contracts.daemon.method_spec import (
    HttpBinding,
    HttpIdentityMode,
    IdentityBinding,
    IdempotencySpec,
    MethodError,
    MethodSpec,
    MethodSpecError,
    PhaseCallerSpec,
    PreviewSpec,
    StreamSpec,
    export_catalog,
    export_openapi,
    validate_method_spec,
    validate_method_specs,
)
from mobe.kernel.impl.contracts.daemon.examples import (
    ExampleKind,
    ExampleSpecError,
    MethodExample,
    MethodExampleError,
    MethodExampleSet,
    PARAM_ERROR_CODES,
    example_to_json,
    validate_method_example_set,
    validate_method_example_sets,
)
from mobe.kernel.impl.ipc import (
    RequestCancellation,
    current_request_cancellation,
    request_cancellation,
    daemon_request,
    daemon_request_once,
    daemon_socket_absent,
    daemon_socket_path,
)
from mobe.kernel.impl.contracts.daemon.lifecycle_budgets import (
    IDENTITY_BINDING_JWKS_TTL_SECONDS,
    USER_KEY_REVOCATION_MAX_AGE,
    LIFECYCLE_IPC_MARGIN_SECONDS,
    LIFECYCLE_OPERATION_DEADLINE_SECONDS,
    LIFECYCLE_WAIT_MARGIN_SECONDS,
    PAC_WORKTREE_GIT_TIMEOUT_SECONDS,
    PROCESS_CPU_PROBE_TIMEOUT_SECONDS,
)
from mobe.kernel.impl.contracts.daemon.readiness import (
    ReadinessReport,
)
from mobe.kernel.impl.contracts.envelope import (
    DISPATCH_MESSAGE_PREFIX,
    MessageClass,
)
from mobe.kernel.impl.contracts.execution.session import (
    is_session_fetch,
    reply_message_id,
    SESSION_CARRIER_SOURCES,
    session_fetch_params,
)
from mobe.kernel.impl.contracts.pac_gc import (
    PAC_GC_INTERVAL_SECONDS,
    PAC_GC_JITTER_RATIO,
    PAC_GC_MAX_REMOVALS_PER_PASS,
)
from mobe.kernel.impl.contracts.ports import (
    CommandSink,
    EventSink,
    PortAdmission,
    PortCommandRejected,
    RequestPortError,
)
from mobe.kernel.impl.contracts.reserved_actors import (
    DISPATCH_SERVICE_ACTOR_NAME,
    RESERVED_AGENT_ACTOR_NAMES,
    TURN_HOOKS_ACTOR_NAME,
)
from mobe.kernel.impl.facts.capabilities import (
    Capability,
    SupportLevel,
)
from mobe.kernel.impl.facts.cost_counters import (
    CallCostCounters,
    OTHER_KEY,
    RUNTIME_OVERFLOW_OWNER,
    RuntimeCpuCounters,
    runtime_cpu_counters,
)
from mobe.kernel.impl.facts.launch_spec import (
    classify_dangerous_launch_args,
    DECLARED_HARNESSES,
    DangerousArg,
    DesiredStateError,
    HarnessArgIssue,
    HarnessArgValidationError,
    HarnessLaunchSpec,
    managed_harness_args_supported,
    merge_harness_launch_args,
    normalize_harness_args,
    redact_harness_args,
    RedactedHarnessArgs,
    validate_harness_launch_args,
)
from mobe.kernel.impl.facts.member_launch import MemberLaunchKey
from mobe.kernel.impl.facts.lifecycle_vocab import (
    DomainEffectClaim,
    LifecycleMutationCompleted,
    LifecycleMutationRequest,
    MutationProvenance,
)
from mobe.kernel.impl.facts.pac_dispatch_vocab import (
    DEADLINE_NODE,
    operation_key,
    STATE_DONE,
    STATE_ESCALATED,
    WORK_NODE,
)
from mobe.kernel.impl.facts.tier_vocab import (
    _candidate,
    build_probe_command,
    Candidate,
    tier_for_model,
    TIERS,
)
from mobe.kernel.impl.facts.update_source import (
    DEFAULT_GIT_URL,
    FORGEJO_GIT_URL,
    OFFICIAL_GIT_URL,
)
from mobe.kernel.impl.log.paging import LogPager, LogCursorInvalid
from mobe.kernel.impl.log import (
    Logger,
    migrate_pre_trajectory_logs,
    PRE_TRAJECTORY_ARCHIVE,
    redact,
    route_path,
)
from mobe.kernel.impl.log.stamps import (
    LogStamp,
    stamp_std_streams,
)
from mobe.kernel.impl.manysys.interface import (
    FileLockBusy,
    LocalIpcListener,
    LocalIpcPeer,
    LocalIpcStream,
    ManagedHarnessProcess,
    cleanup_private_hc_runtime_dirs,
    OwnedProcessGroup,
    PROCESS_FORCE_KILL_SECONDS,
    PROCESS_FORCE_TERM_SECONDS,
    PrivateAccessUnsupported,
    ProcessFileLock,
    ProcessLiveness,
    ProcessLivenessProbeError,
    ProcessLivenessState,
    StdinStopWatcher,
    append_private_file,
    apply_private_umask,
    bind_current_process_to_parent,
    connect_local_ipc,
    create_relative_file_symlink,
    create_owned_process_group,
    current_uid,
    darwin_group_has_live_members,
    darwin_process_start_time,
    deliver_main_termination,
    executable_filename,
    file_modes_are_significant,
    user_service_manager,
    fsync_directory,
    harden_private_path,
    hidden_subprocess_kwargs,
    host_hc_release_target,
    host_machine_identifier,
    inspect_private_file,
    is_directory_link,
    is_windows_owned_process_group,
    isolated_launch_search_path,
    link_directory,
    linux_group_has_live_members,
    listen_local_ipc,
    local_ipc_path_limit,
    local_ipc_peer_pid,
    local_ipc_stream_server_base,
    lock_exclusive,
    loopback_inbound_supported,
    mark_executable,
    native_profile_environment,
    open_descriptor_count,
    open_private_file,
    parse_linux_process_stat,
    path_is_reparse,
    posix_metadata_enforced,
    posix_runtime_bus_dir,
    posix_runtime_dir_environment,
    private_access_supported,
    private_config_file_violation,
    private_metadata_violation,
    private_tree_violation,
    probe_process,
    probe_process_group_or_pid,
    process_birth_identity,
    process_cpu_sample,
    process_exited_unreaped,
    process_parent_pid,
    read_private_file,
    scoped_process_birth_marker,
    secure_private_directory,
    spawn_detached_daemon,
    spawn_kwargs,
    terminate_fenced_process,
    terminate_process_tree,
    unregister_macos_app_bundle,
    unlink_directory_link,
    unlock,
    windows_process_identity,
    write_private_file_atomic,
)
from mobe.kernel.impl.primitives import (
    uri,
)
from mobe.kernel.impl.primitives.backoff import (
    capped_exponential,
)
from mobe.kernel.impl.primitives.duration import (
    DurationParseError,
    parse_duration,
)
from mobe.kernel.impl.primitives.git_environment import (
    git_subprocess_environment,
)
from mobe.kernel.impl.primitives.managed_harness import (
    MANAGED_HARNESS_ACTIVATION_RECEIPT,
    MANAGED_HARNESS_INSTALL_RECEIPT,
    MANAGED_HARNESS_PACKAGE,
    MANAGED_HARNESS_VERSION,
    activated_managed_harness_command,
    find_managed_harness_binary,
    hc_bin_root,
    hc_core_root,
    hc_core_socket_path,
    hc_session_name,
    hc_state_root,
    hc_version_root,
    managed_harness_activation_path,
    managed_harness_binary,
    managed_harness_root,
    managed_harness_version_root,
)
from mobe.kernel.impl.primitives.node_identity import resolve_node_id
from mobe.kernel.impl.primitives.outbound import (
    user_agent,
    with_user_agent,
)
from mobe.kernel.impl.primitives.uri import (
    ADAPTER_URI_PREFIX,
    agent_uri_actor,
    AGENT_URI_PREFIX,
    canonical_agent_uri,
    member_actor_registry_key,
    member_actor_parts,
    member_actor_uri,
    canonical_orgfs_uri,
    canonical_user_uri,
    delivery_address_error,
    is_agent_id_segment,
    is_cell_id_segment,
    is_device_id_segment,
    is_group_id_segment,
    is_identity_id_segment,
    is_thread_id_segment,
    is_user_id_segment,
    ORGFS_URI_PREFIX,
    orgfs_web_url,
    OrgfsWebNetwork,
    parse_agent_uri,
    parse_adapter_short_uri,
    parse_adapter_uri,
    parse_orgfs_uri,
    parse_user_uri,
    is_own_user_uri,
    legacy_user_uri,
    keyed_cell_id,
    mint_cell_id,
    mint_group_id,
    mint_thread_id,
    subject_cell_id,
    short_actor_name,
    TARGET_KIND_AGENT,
    TARGET_KIND_HOST,
    TARGET_KIND_UNKNOWN,
    TARGET_KIND_USER,
    uri_scheme,
)


__all__ = [
    "StdinStopWatcher",
    "apply_private_umask",
    "bind_current_process_to_parent",
    "cleanup_private_hc_runtime_dirs",
    "darwin_process_start_time",
    "deliver_main_termination",
    "executable_filename",
    "file_modes_are_significant",
    "host_hc_release_target",
    "user_service_manager",
    "host_machine_identifier",
    "is_directory_link",
    "link_directory",
    "manysys",
    "mark_executable",
    "open_descriptor_count",
    "posix_runtime_bus_dir",
    "posix_runtime_dir_environment",
    "probe_process_group_or_pid",
    "process_cpu_sample",
    "process_parent_pid",
    "scoped_process_birth_marker",
    "spawn_detached_daemon",
    "terminate_fenced_process",
    "unregister_macos_app_bundle",
    "unlink_directory_link",
    "_candidate",
    "ActorCell",
    "ActorEngine",
    "ActorEngineConfig",
    "ActorEvent",
    "ActorEventKind",
    "ActorHandle",
    "ActorHost",
    "ActorPoolSpec",
    "ActorSpawnRefused",
    "ActorSpawner",
    "ActorSpec",
    "ActorState",
    "ADAPTER_URI_PREFIX",
    "AdmissionResult",
    "agent_uri_actor",
    "AGENT_URI_PREFIX",
    "atomic_json_write",
    "bound_request",
    "build_probe_command",
    "CallCostCounters",
    "Candidate",
    "canonical_agent_uri",
    "member_actor_registry_key",
    "member_actor_parts",
    "member_actor_uri",
    "canonical_orgfs_uri",
    "canonical_user_uri",
    "Capability",
    "capped_exponential",
    "channel_generation",
    "CHANNEL_HEARTBEAT_INTERVAL_SECONDS",
    "CHANNEL_LIVENESS_TTL_SECONDS",
    "CHANNEL_PROTOCOL_VERSION",
    "ChannelConfiguration",
    "ChannelRouteConfig",
    "child_state_environment",
    "CommandSink",
    "configured_mobe_home",
    "configured_harness_state_dir",
    "connect_local_ipc",
    "create_relative_file_symlink",
    "LocalIpcListener",
    "LocalIpcPeer",
    "LocalIpcStream",
    "create_actor_host",
    "create_engine",
    "load_native",
    "create_owned_process_group",
    "current_uid",
    "DAEMON_CLOSE_BUDGET_SECONDS",
    "DAEMON_CLOSE_STEP_BUDGETS",
    "DAEMON_EXIT_BACKSTOP_SECONDS",
    "DAEMON_STARTUP_PHASES",
    "DaemonLaunchResult",
    "SERVICE_MANAGED_ENV",
    "DAEMON_LAUNCH_ID_ENV",
    "DaemonRequestError",
    "DaemonStartupPhase",
    "daemon_request",
    "daemon_request_once",
    "RequestCancellation",
    "current_request_cancellation",
    "request_cancellation",
    "daemon_socket_absent",
    "daemon_socket_path",
    "DangerousArg",
    "DEADLINE_NODE",
    "DEFAULT_GIT_URL",
    "default_mobe_home",
    "darwin_group_has_live_members",
    "DEFAULT_PEER_PORT",
    "DEFAULT_POLICIES",
    "delivery_address_error",
    "DISPATCH_MESSAGE_PREFIX",
    "DISPATCH_SERVICE_ACTOR_NAME",
    "export_catalog",
    "export_openapi",
    "example_to_json",
    "ExampleKind",
    "ExampleSpecError",
    "HttpBinding",
    "project_http_params_schema",
    "HttpIdentityMode",
    "IdentityBinding",
    "IdempotencySpec",
    "is_agent_id_segment",
    "is_cell_id_segment",
    "is_device_id_segment",
    "is_group_id_segment",
    "is_identity_id_segment",
    "is_thread_id_segment",
    "is_user_id_segment",
    "MethodError",
    "MethodExample",
    "MethodExampleError",
    "MethodExampleSet",
    "MethodSpec",
    "MethodSpecError",
    "PhaseCallerSpec",
    "PARAM_ERROR_CODES",
    "DesiredStateError",
    "DomainEffectClaim",
    "DrainReport",
    "DurationParseError",
    "EffectCompleted",
    "EffectLane",
    "EffectRequest",
    "DEFAULT_LANE_QUEUE",
    "EVENT_NAMES",
    "EventSink",
    "ExpectedActorError",
    "EXTERNAL_IO",
    "FORGEJO_GIT_URL",
    "FORWARDING_COMMAND_ENV",
    "FORWARDING_UP_ENV",
    "MEMBERSHIP_BUDGETS",
    "TELEPORT_BUDGET",
    "TeleportBudget",
    "MEMBERSHIP_REPLY_MARGIN_SECONDS",
    "GRAPH_END_STATES",
    "GenerationScheduler",
    "git_subprocess_environment",
    "GraphEndState",
    "graph_closed_event_payload",
    "HOOK_EVENT_SCHEMA_VERSION",
    "HOOKS_CONFIG_NAME",
    "HookBus",
    "HookEvent",
    "HookInterceptPort",
    "HookEventPublisher",

    "HookRegistration",
    "HooksConfig",
    "InterceptDecision",
    "InterceptRequest",
    "GUEST_WORKER_STATE",
    "IPC_MESSAGE_READ_BODY",
    "IPC_MESSAGE_SETTLE_HINT",
    "DECLARED_HARNESSES",
    "classify_dangerous_launch_args",
    "HarnessArgIssue",
    "HarnessArgValidationError",
    "HarnessLaunchSpec",
    "MemberLaunchKey",
    "MANAGED_HARNESS_ACTIVATION_RECEIPT",
    "MANAGED_HARNESS_INSTALL_RECEIPT",
    "MANAGED_HARNESS_PACKAGE",
    "MANAGED_HARNESS_VERSION",
    "activated_managed_harness_command",
    "find_managed_harness_binary",
    "hc_bin_root",
    "hc_core_root",
    "hc_core_socket_path",
    "hc_session_name",
    "hc_state_root",
    "hc_version_root",
    "managed_harness_activation_path",
    "managed_harness_binary",
    "managed_harness_root",
    "managed_harness_version_root",
    "harden_private_path",
    "managed_harness_args_supported",
    "merge_harness_launch_args",
    "normalize_harness_args",
    "redact_harness_args",
    "RedactedHarnessArgs",
    "validate_harness_launch_args",
    "IDENTITY_BINDING_JWKS_TTL_SECONDS",
    "USER_KEY_REVOCATION_MAX_AGE",
    "MOBEHomeNotInitialized",
    "initialize_mobe_home",
    "INTERCEPT_EVENT_NAMES",
    "ipc_errors",
    "is_session_fetch",
    "is_windows_owned_process_group",
    "isolated_launch_search_path",
    "lark_recovery_coverage",
    "LarkGatewayConfig",
    "LaneProjection",
    "LEGACY_KEBAB_CODES",
    "is_declared_error_code",
    "legacy_user_uri",
    "keyed_cell_id",
    "mint_cell_id",
    "mint_group_id",
    "mint_thread_id",
    "native_profile_environment",
    "subject_cell_id",
    "LIFECYCLE_IPC_MARGIN_SECONDS",
    "LIFECYCLE_OPERATION_DEADLINE_SECONDS",
    "LIFECYCLE_WAIT_MARGIN_SECONDS",
    "LifecycleMutationCompleted",
    "LifecycleMutationRequest",
    "listen_local_ipc",
    "local_ipc_path_limit",
    "local_ipc_peer_pid",
    "local_ipc_stream_server_base",
    "loopback_inbound_supported",
    "linux_group_has_live_members",
    "lock_exclusive",
    "fsync_directory",
    "FileLockBusy",
    "ProcessFileLock",
    "Logger",
    "LogPager",
    "LogCursorInvalid",
    "LogStamp",
    "ManagedHarnessProcess",
    "MAX_FRAME_BYTES",
    "SUMMARY_MAX_BYTES",
    "SUMMARY_REQUIRED_DATA_KEYS",
    "SettleHint",
    "MessageClass",
    "migrate_pre_trajectory_logs",
    "MutationProvenance",
    "OFFICIAL_GIT_URL",
    "ObserverHook",
    "operation_key",
    "ORGFS_CONTENT_PENDING",
    "ORGFS_URI_PREFIX",
    "orgfs_web_url",
    "OrgfsWebNetwork",
    "OTHER_KEY",
    "OwnedProcessGroup",
    "PAC_GC_INTERVAL_SECONDS",
    "PAC_GC_JITTER_RATIO",
    "PAC_GC_MAX_REMOVALS_PER_PASS",
    "PAC_WORKTREE_GIT_TIMEOUT_SECONDS",
    "parse_agent_uri",
    "parse_adapter_short_uri",
    "parse_adapter_uri",
    "parse_duration",
    "parse_orgfs_uri",
    "parse_user_uri",
    "is_own_user_uri",
    "resolve_node_id",
    "PersistentConfigError",
    "PersistentConfigStore",
    "parse_linux_process_stat",
    "PersistentConfiguration",
    "PortAdmission",
    "PortCommandRejected",
    "PreviewSpec",
    "RequestPortError",
    "RUNTIME_OVERFLOW_OWNER",
    "RuntimeCpuCounters",
    "runtime_cpu_counters",
    "PRE_TRAJECTORY_ARCHIVE",
    "append_private_file",
    "inspect_private_file",
    "open_private_file",
    "path_is_reparse",
    "private_access_supported",
    "private_config_file_violation",
    "posix_metadata_enforced",
    "PrivateAccessUnsupported",
    "private_metadata_violation",
    "private_tree_violation",
    "read_private_file",
    "secure_private_directory",
    "write_private_file_atomic",
    "hidden_subprocess_kwargs",
    "probe_process",
    "spawn_kwargs",
    "terminate_process_tree",
    "process_birth_identity",
    "process_exited_unreaped",
    "PROCESS_CPU_PROBE_TIMEOUT_SECONDS",
    "PROCESS_FORCE_KILL_SECONDS",
    "PROCESS_FORCE_TERM_SECONDS",
    "PROCESS_LIFECYCLE",
    "ProcessLiveness",
    "ProcessLivenessProbeError",
    "ProcessLivenessState",
    "ReadinessReport",
    "delivery_event_payload",
    "redact_turn_excerpt",
    "redact",
    "reply_message_id",
    "require_initialized_mobe_home",
    "RESERVED_AGENT_ACTOR_NAMES",
    "route_path",
    "safe_channel_build_version",
    "safe_turn_identifier",
    "safe_turn_tool_names",
    "SESSION_CARRIER_SOURCES",
    "StreamSpec",
    "SERVICE_CONTROL_TIMEOUT_SECONDS",
    "SERVICE_RECONCILE_INTERVAL_SECONDS",
    "SERVICE_REGISTRY_READ_TIMEOUT_SECONDS",
    "session_fetch_params",
    "short_actor_name",
    "stamp_std_streams",
    "STATE_AUTHORITY",
    "STATE_DONE",
    "STATE_ESCALATED",
    "SupervisionPolicy",
    "SupportLevel",
    "TARGET_KIND_AGENT",
    "TARGET_KIND_HOST",
    "TARGET_KIND_UNKNOWN",
    "TARGET_KIND_USER",
    "TEARDOWN_BUDGETED_SECONDS",
    "tier_for_model",
    "TIERS",
    "TURN_HOOK_CLOSE_TIMEOUT_SECONDS",
    "TURN_HOOKS_ACTOR_NAME",
    "turn_event_payload",
    "usage_refreshed_payload",
    "unlock",
    "uri",
    "user_agent",
    "with_user_agent",
    "uri_scheme",
    "validate_method_spec",
    "validate_method_specs",
    "validate_method_example_set",
    "validate_method_example_sets",
    "windows_process_identity",
    "WORK_NODE",
    "WorkerBinding",
    "WorkerChannelError",
    "worker_cleanup_complete_event_payload",
    # Read-only lifecycle observation.
    "LifecycleCursor", "LifecycleEvent", "LifecycleObservationPort",
    "LifecycleObservationState", "LifecycleSnapshot", "LifecycleTarget",
    "ObservationBatch", "ObservationSubscription",
]

# Read-only lifecycle observation, independent of the execution runtime API.
from .impl.observation.contracts import (
    LifecycleCursor as LifecycleCursor,
    LifecycleEvent as LifecycleEvent,
    LifecycleObservationPort as LifecycleObservationPort,
    LifecycleObservationState as LifecycleObservationState,
    LifecycleSnapshot as LifecycleSnapshot,
    LifecycleTarget as LifecycleTarget,
    ObservationBatch as ObservationBatch,
    ObservationSubscription as ObservationSubscription,
)

IPC_MESSAGE_READ_BODY = _worker_channel.IPC_MESSAGE_READ_BODY
IPC_MESSAGE_SETTLE_HINT = _worker_channel.IPC_MESSAGE_SETTLE_HINT
SUMMARY_MAX_BYTES = _worker_channel.SUMMARY_MAX_BYTES
SUMMARY_REQUIRED_DATA_KEYS = _worker_channel.SUMMARY_REQUIRED_DATA_KEYS
SettleHint = _worker_channel.SettleHint


def load_native() -> object:
    """Load the staged native engine; the backend module stays unimported until asked."""

    from mobe.core.engine.backends.native import load_native as _load

    return _load()


if TYPE_CHECKING:
    from mobe.core.engine import ActorEvent as ActorEvent
    from mobe.core.engine import ActorEventKind as ActorEventKind
    from mobe.core.engine import ActorHandle as ActorHandle
    from mobe.core.engine import ActorState as ActorState
    from mobe.core.engine import DrainReport as DrainReport
    from mobe.core.engine import ExpectedActorError as ExpectedActorError
    from mobe.core.engine import STATE_AUTHORITY as STATE_AUTHORITY
    from mobe.core.engine.contracts import ActorSpec as ActorSpec
    from mobe.core.engine.contracts import AdmissionResult as AdmissionResult
    from mobe.core.engine.effects import EffectCompleted as EffectCompleted
    from mobe.core.engine.effects import EffectLane as EffectLane
    from mobe.core.engine.effects import EffectRequest as EffectRequest
    from mobe.core.engine.policies import DEFAULT_POLICIES as DEFAULT_POLICIES
    from mobe.core.engine.policies import EXTERNAL_IO as EXTERNAL_IO
    from mobe.core.engine.policies import PROCESS_LIFECYCLE as PROCESS_LIFECYCLE
    from mobe.core.engine.policies import SupervisionPolicy as SupervisionPolicy
    from mobe.core.engine.port import ActorCell as ActorCell
    from mobe.core.engine.port import ActorEngine as ActorEngine
    from mobe.core.engine.port import ActorEngineConfig as ActorEngineConfig
    from mobe.core.engine.port import ActorHost as ActorHost
    from mobe.core.engine.port import ActorPoolSpec as ActorPoolSpec
    from mobe.core.engine.port import ActorSpawnRefused as ActorSpawnRefused
    from mobe.core.engine.port import ActorSpawner as ActorSpawner
    from mobe.core.engine.port import create_actor_host as create_actor_host
    from mobe.core.engine.port import create_engine as create_engine
    from mobe.core.engine.scheduler import GenerationScheduler as GenerationScheduler
    from mobe.kernel.impl.hooks import DEFAULT_LANE_QUEUE as DEFAULT_LANE_QUEUE
    from mobe.kernel.impl.hooks import EVENT_NAMES as EVENT_NAMES
    from mobe.kernel.impl.hooks import GRAPH_END_STATES as GRAPH_END_STATES
    from mobe.kernel.impl.hooks import HOOK_EVENT_SCHEMA_VERSION as HOOK_EVENT_SCHEMA_VERSION
    from mobe.kernel.impl.hooks import HOOKS_CONFIG_NAME as HOOKS_CONFIG_NAME
    from mobe.kernel.impl.hooks import INTERCEPT_EVENT_NAMES as INTERCEPT_EVENT_NAMES
    from mobe.kernel.impl.hooks import GraphEndState as GraphEndState
    from mobe.kernel.impl.hooks import HookBus as HookBus
    from mobe.kernel.impl.hooks import HookEvent as HookEvent
    from mobe.kernel.impl.hooks import HookInterceptPort as HookInterceptPort
    from mobe.kernel.impl.hooks import HookEventPublisher as HookEventPublisher
    from mobe.kernel.impl.hooks import HookRegistration as HookRegistration
    from mobe.kernel.impl.hooks import HooksConfig as HooksConfig
    from mobe.kernel.impl.hooks import InterceptDecision as InterceptDecision
    from mobe.kernel.impl.hooks import InterceptRequest as InterceptRequest
    from mobe.kernel.impl.hooks import LaneProjection as LaneProjection
    from mobe.kernel.impl.hooks import ObserverHook as ObserverHook
    from mobe.kernel.impl.hooks import delivery_event_payload as delivery_event_payload
    from mobe.kernel.impl.hooks import graph_closed_event_payload as graph_closed_event_payload
    from mobe.kernel.impl.hooks import redact_turn_excerpt as redact_turn_excerpt
    from mobe.kernel.impl.hooks import safe_turn_identifier as safe_turn_identifier
    from mobe.kernel.impl.hooks import safe_turn_tool_names as safe_turn_tool_names
    from mobe.kernel.impl.hooks import turn_event_payload as turn_event_payload
    from mobe.kernel.impl.hooks import usage_refreshed_payload as usage_refreshed_payload
    from mobe.kernel.impl.hooks import worker_cleanup_complete_event_payload as worker_cleanup_complete_event_payload

_ENGINE_AND_HOOK_EXPORTS = {
    'ActorEvent': ('mobe.core.engine', 'ActorEvent'),
    'ActorEventKind': ('mobe.core.engine', 'ActorEventKind'),
    'ActorHandle': ('mobe.core.engine', 'ActorHandle'),
    'ActorState': ('mobe.core.engine', 'ActorState'),
    'DrainReport': ('mobe.core.engine', 'DrainReport'),
    'ExpectedActorError': ('mobe.core.engine', 'ExpectedActorError'),
    'STATE_AUTHORITY': ('mobe.core.engine', 'STATE_AUTHORITY'),
    'ActorSpec': ('mobe.core.engine.contracts', 'ActorSpec'),
    'AdmissionResult': ('mobe.core.engine.contracts', 'AdmissionResult'),
    'EffectCompleted': ('mobe.core.engine.effects', 'EffectCompleted'),
    'EffectLane': ('mobe.core.engine.effects', 'EffectLane'),
    'EffectRequest': ('mobe.core.engine.effects', 'EffectRequest'),
    'DEFAULT_POLICIES': ('mobe.core.engine.policies', 'DEFAULT_POLICIES'),
    'EXTERNAL_IO': ('mobe.core.engine.policies', 'EXTERNAL_IO'),
    'PROCESS_LIFECYCLE': ('mobe.core.engine.policies', 'PROCESS_LIFECYCLE'),
    'SupervisionPolicy': ('mobe.core.engine.policies', 'SupervisionPolicy'),
    'ActorCell': ('mobe.core.engine.port', 'ActorCell'),
    'ActorEngine': ('mobe.core.engine.port', 'ActorEngine'),
    'ActorEngineConfig': ('mobe.core.engine.port', 'ActorEngineConfig'),
    'ActorHost': ('mobe.core.engine.port', 'ActorHost'),
    'ActorPoolSpec': ('mobe.core.engine.port', 'ActorPoolSpec'),
    'ActorSpawnRefused': ('mobe.core.engine.port', 'ActorSpawnRefused'),
    'ActorSpawner': ('mobe.core.engine.port', 'ActorSpawner'),
    'create_actor_host': ('mobe.core.engine.port', 'create_actor_host'),
    'create_engine': ('mobe.core.engine.port', 'create_engine'),
    'GenerationScheduler': ('mobe.core.engine.scheduler', 'GenerationScheduler'),
    'DEFAULT_LANE_QUEUE': ('mobe.kernel.impl.hooks', 'DEFAULT_LANE_QUEUE'),
    'EVENT_NAMES': ('mobe.kernel.impl.hooks', 'EVENT_NAMES'),
    'GRAPH_END_STATES': ('mobe.kernel.impl.hooks', 'GRAPH_END_STATES'),
    'HOOK_EVENT_SCHEMA_VERSION': ('mobe.kernel.impl.hooks', 'HOOK_EVENT_SCHEMA_VERSION'),
    'HOOKS_CONFIG_NAME': ('mobe.kernel.impl.hooks', 'HOOKS_CONFIG_NAME'),
    'INTERCEPT_EVENT_NAMES': ('mobe.kernel.impl.hooks', 'INTERCEPT_EVENT_NAMES'),
    'GraphEndState': ('mobe.kernel.impl.hooks', 'GraphEndState'),
    'HookBus': ('mobe.kernel.impl.hooks', 'HookBus'),
    'HookEvent': ('mobe.kernel.impl.hooks', 'HookEvent'),
    'HookInterceptPort': ('mobe.kernel.impl.hooks', 'HookInterceptPort'),
    'HookEventPublisher': ('mobe.kernel.impl.hooks', 'HookEventPublisher'),
    'HookRegistration': ('mobe.kernel.impl.hooks', 'HookRegistration'),
    'HooksConfig': ('mobe.kernel.impl.hooks', 'HooksConfig'),
    'InterceptDecision': ('mobe.kernel.impl.hooks', 'InterceptDecision'),
    'InterceptRequest': ('mobe.kernel.impl.hooks', 'InterceptRequest'),
    'LaneProjection': ('mobe.kernel.impl.hooks', 'LaneProjection'),
    'ObserverHook': ('mobe.kernel.impl.hooks', 'ObserverHook'),
    'delivery_event_payload': ('mobe.kernel.impl.hooks', 'delivery_event_payload'),
    'graph_closed_event_payload': ('mobe.kernel.impl.hooks', 'graph_closed_event_payload'),
    'redact_turn_excerpt': ('mobe.kernel.impl.hooks', 'redact_turn_excerpt'),
    'safe_turn_identifier': ('mobe.kernel.impl.hooks', 'safe_turn_identifier'),
    'safe_turn_tool_names': ('mobe.kernel.impl.hooks', 'safe_turn_tool_names'),
    'turn_event_payload': ('mobe.kernel.impl.hooks', 'turn_event_payload'),
    'usage_refreshed_payload': ('mobe.kernel.impl.hooks', 'usage_refreshed_payload'),
    'worker_cleanup_complete_event_payload': ('mobe.kernel.impl.hooks', 'worker_cleanup_complete_event_payload'),
}


def __getattr__(name: str):
    try:
        module, symbol = _ENGINE_AND_HOOK_EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module

    value = getattr(import_module(module), symbol)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
