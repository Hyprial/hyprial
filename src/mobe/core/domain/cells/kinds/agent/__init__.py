"""The Agent entity: durable identity/configuration plus one liveness model.

Public seam for the delivery line (design §5.2) is exactly two names —
:func:`local_actors` and :func:`verify_fetch_claim`.  Nothing outside this
package composes an agent identity.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.domain.cells.kinds.agent.state.liveness import AGENT_HEARTBEAT_TTL_SECONDS as AGENT_HEARTBEAT_TTL_SECONDS
    from mobe.core.domain.cells.kinds.agent.state.liveness import RUNTIME_HEADLESS as RUNTIME_HEADLESS
    from mobe.core.domain.cells.kinds.agent.state.liveness import RUNTIME_INTERACTIVE as RUNTIME_INTERACTIVE
    from mobe.core.domain.cells.kinds.agent.state.liveness import AgentAlreadyRunning as AgentAlreadyRunning
    from mobe.core.domain.cells.kinds.agent.state.liveness import AgentBinding as AgentBinding
    from mobe.core.domain.cells.kinds.agent.state.liveness import AgentLiveness as AgentLiveness
    from mobe.core.domain.cells.kinds.agent.actor._core import AgentActor as AgentActor
    from mobe.core.domain.cells.kinds.agent.actor._core import AgentRegistryActor as AgentRegistryActor
    from mobe.core.domain.cells.kinds.agent.actor._base import SenderIdentityError as SenderIdentityError
    from mobe.core.runtime.agent.home.config import NATIVE_CONFIG_MAPPING_VERSION as NATIVE_CONFIG_MAPPING_VERSION
    from mobe.core.runtime.agent.home.config import AgentConfig as AgentConfig
    from mobe.core.runtime.agent.home.config import AgentConfigError as AgentConfigError
    from mobe.core.runtime.agent.home.config import ConfigManifest as ConfigManifest
    from mobe.core.runtime.agent.home.config import ConfigManifestItem as ConfigManifestItem
    from mobe.core.runtime.agent.home.config import ConfigProjectionReceipt as ConfigProjectionReceipt
    from mobe.core.runtime.agent.home.config import NativeConfigProjection as NativeConfigProjection
    from mobe.core.runtime.agent.home.config import NativeProjectionItem as NativeProjectionItem
    from mobe.core.runtime.agent.home.config import build_native_projection as build_native_projection
    from mobe.core.runtime.agent.home.config import materialize_native_projection as materialize_native_projection
    from mobe.core.runtime.agent.home.config import normalize_agent_config as normalize_agent_config
    from mobe.core.runtime.agent.home.config import require_agent_config as require_agent_config
    from mobe.core.runtime.agent.home.config import validate_agent_config_location as validate_agent_config_location
    from mobe.core.runtime.agent.home.config import verify_native_projection as verify_native_projection
    from mobe.core.runtime.agent.home.environment import BASE_CHILD_ENVIRONMENT_NAMES as BASE_CHILD_ENVIRONMENT_NAMES
    from mobe.core.runtime.agent.home.environment import GENERATED_CHILD_ENVIRONMENT_NAMES as GENERATED_CHILD_ENVIRONMENT_NAMES
    from mobe.core.runtime.agent.home.environment import P2_CONTROLLED_ENVIRONMENT_NAMES as P2_CONTROLLED_ENVIRONMENT_NAMES
    from mobe.core.runtime.agent.home.environment import CompleteChildEnvironment as CompleteChildEnvironment
    from mobe.core.runtime.agent.home.environment import apply_runtime_environment_profile as apply_runtime_environment_profile
    from mobe.core.runtime.agent.home.environment import build_complete_child_environment as build_complete_child_environment
    from mobe.core.runtime.agent.home.environment import resolve_agent_secrets as resolve_agent_secrets
    from mobe.core.domain.cells.kinds.agent.runtime.context import AgentRuntimeContext as AgentRuntimeContext
    from mobe.core.domain.cells.kinds.agent.runtime.context import AgentRuntimeError as AgentRuntimeError
    from mobe.core.domain.cells.kinds.agent.runtime.context import AgentRuntimeNotice as AgentRuntimeNotice
    from mobe.core.domain.cells.kinds.agent.runtime.context import AgentRuntimeRoots as AgentRuntimeRoots
    from mobe.core.domain.cells.kinds.agent.runtime.context import AgentToolProfile as AgentToolProfile
    from mobe.core.domain.cells.kinds.agent.runtime.context import SshToolAuthorization as SshToolAuthorization
    from mobe.core.domain.cells.kinds.agent.runtime.context import resolve_agent_runtime_context as resolve_agent_runtime_context
    from mobe.core.domain.cells.kinds.agent.runtime.tool_profile import GitAuthorUnresolvedError as GitAuthorUnresolvedError
    from mobe.core.domain.cells.kinds.agent.runtime.tool_profile import resolve_agent_tool_profile as resolve_agent_tool_profile
    from mobe.core.runtime.agent.home.provisioner import AgentHomeError as AgentHomeError
    from mobe.core.runtime.agent.home.provisioner import AgentHomeProvisioner as AgentHomeProvisioner
    from mobe.core.runtime.agent.home.provisioner import HomeReceipt as HomeReceipt
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import ResolvedSecret as ResolvedSecret
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretCatalogEntry as SecretCatalogEntry
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretCustody as SecretCustody
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretGrant as SecretGrant
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretResolver as SecretResolver
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretResolutionError as SecretResolutionError
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import SecretSource as SecretSource
    from mobe.core.domain.cells.kinds.agent.runtime.secrets import secret_environment_name_is_allowed as secret_environment_name_is_allowed
    from mobe.core.domain.cells.kinds.agent.secret_store import AgentSecretStore as AgentSecretStore
    from mobe.core.domain.cells.kinds.agent.secret_store import FingerprintUnavailable as FingerprintUnavailable
    from mobe.core.domain.cells.kinds.agent.secret_store import SecretEvent as SecretEvent
    from mobe.core.domain.cells.kinds.agent.secret_store import StoredSecret as StoredSecret
    from mobe.core.domain.cells.kinds.agent.secret_store import agent_secret_store_exists as agent_secret_store_exists
    from mobe.core.domain.cells.kinds.agent.secret_store import secret_fingerprint as secret_fingerprint
    from mobe.core.domain.cells.kinds.agent.registry._base import ACTOR_NAME_PATTERN as ACTOR_NAME_PATTERN
    from mobe.core.domain.cells.kinds.agent.registry._base import Agent as Agent
    from mobe.core.domain.cells.kinds.agent.registry._base import AgentBlock as AgentBlock
    from mobe.core.domain.cells.kinds.agent.registry._base import AgentError as AgentError
    from mobe.core.domain.cells.kinds.agent.registry._base import AgentExistsError as AgentExistsError
    from mobe.core.domain.cells.kinds.agent.registry._base import AgentNotFoundError as AgentNotFoundError
    from mobe.core.domain.cells.kinds.agent.registry._base import HandoverNotice as HandoverNotice
    from mobe.core.domain.cells.kinds.agent.registry._base import InvalidAgentNameError as InvalidAgentNameError
    from mobe.core.domain.cells.kinds.agent.registry._base import RestoreDisposition as RestoreDisposition
    from mobe.core.domain.cells.kinds.agent.registry._base import normalize_capabilities as normalize_capabilities
    from mobe.core.domain.cells.kinds.agent.registry._base import normalize_harness_args as normalize_harness_args
    from mobe.core.domain.cells.kinds.agent.registry._core import AgentRegistry as AgentRegistry
    from mobe.core.domain.cells.kinds.agent.registry._core import default_registry as default_registry
    from mobe.core.domain.cells.kinds.agent.registry._core import local_actors as local_actors
    from mobe.core.domain.cells.kinds.agent.registry._core import set_default_registry as set_default_registry
    from mobe.core.domain.cells.kinds.agent.registry._core import verify_fetch_claim as verify_fetch_claim
    from mobe.core.domain.cells.kinds.agent.migration._base import AgentHomeMigrationError as AgentHomeMigrationError
    from mobe.core.domain.cells.kinds.agent.migration._base import AgentMigrationAuthorization as AgentMigrationAuthorization
    from mobe.core.domain.cells.kinds.agent.migration._base import AgentMigrationPlan as AgentMigrationPlan
    from mobe.core.domain.cells.kinds.agent.migration._base import MigrationEntry as MigrationEntry
    from mobe.core.domain.cells.kinds.agent.migration._base import MigrationPhase as MigrationPhase
    from mobe.core.domain.cells.kinds.agent.migration._base import MigrationRecord as MigrationRecord
    from mobe.core.domain.cells.kinds.agent.migration._base import SupportKey as SupportKey
    from mobe.core.domain.cells.kinds.agent.migration._base import SupportMatrix as SupportMatrix
    from mobe.core.domain.cells.kinds.agent.migration._base import SupportRow as SupportRow
    from mobe.core.domain.cells.kinds.agent.migration._base import SupportStatus as SupportStatus
    from mobe.core.domain.cells.kinds.agent.migration._bindings import AgentMigrationBindings as AgentMigrationBindings
    from mobe.core.domain.cells.kinds.agent.migration._bindings import AgentMigrationLivenessProbe as AgentMigrationLivenessProbe
    from mobe.core.domain.cells.kinds.agent.migration._bindings import AgentRuntimeMigrationBindings as AgentRuntimeMigrationBindings
    from mobe.core.domain.cells.kinds.agent.migration.coordinator import AgentMigrationCoordinator as AgentMigrationCoordinator

_EXPORTS = {
    'AGENT_HEARTBEAT_TTL_SECONDS': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'AGENT_HEARTBEAT_TTL_SECONDS'),
    'RUNTIME_HEADLESS': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'RUNTIME_HEADLESS'),
    'RUNTIME_INTERACTIVE': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'RUNTIME_INTERACTIVE'),
    'AgentAlreadyRunning': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'AgentAlreadyRunning'),
    'AgentBinding': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'AgentBinding'),
    'AgentLiveness': ('mobe.core.domain.cells.kinds.agent.state.liveness', 'AgentLiveness'),
    'AgentActor': ('mobe.core.domain.cells.kinds.agent.actor._core', 'AgentActor'),
    'AgentRegistryActor': ('mobe.core.domain.cells.kinds.agent.actor._core', 'AgentRegistryActor'),
    'SenderIdentityError': ('mobe.core.domain.cells.kinds.agent.actor._base', 'SenderIdentityError'),
    'NATIVE_CONFIG_MAPPING_VERSION': ('mobe.core.runtime.agent.home.config', 'NATIVE_CONFIG_MAPPING_VERSION'),
    'AgentConfig': ('mobe.core.runtime.agent.home.config', 'AgentConfig'),
    'AgentConfigError': ('mobe.core.runtime.agent.home.config', 'AgentConfigError'),
    'ConfigManifest': ('mobe.core.runtime.agent.home.config', 'ConfigManifest'),
    'ConfigManifestItem': ('mobe.core.runtime.agent.home.config', 'ConfigManifestItem'),
    'ConfigProjectionReceipt': ('mobe.core.runtime.agent.home.config', 'ConfigProjectionReceipt'),
    'NativeConfigProjection': ('mobe.core.runtime.agent.home.config', 'NativeConfigProjection'),
    'NativeProjectionItem': ('mobe.core.runtime.agent.home.config', 'NativeProjectionItem'),
    'build_native_projection': ('mobe.core.runtime.agent.home.config', 'build_native_projection'),
    'materialize_native_projection': ('mobe.core.runtime.agent.home.config', 'materialize_native_projection'),
    'normalize_agent_config': ('mobe.core.runtime.agent.home.config', 'normalize_agent_config'),
    'require_agent_config': ('mobe.core.runtime.agent.home.config', 'require_agent_config'),
    'validate_agent_config_location': ('mobe.core.runtime.agent.home.config', 'validate_agent_config_location'),
    'verify_native_projection': ('mobe.core.runtime.agent.home.config', 'verify_native_projection'),
    'BASE_CHILD_ENVIRONMENT_NAMES': ('mobe.core.runtime.agent.home.environment', 'BASE_CHILD_ENVIRONMENT_NAMES'),
    'GENERATED_CHILD_ENVIRONMENT_NAMES': ('mobe.core.runtime.agent.home.environment', 'GENERATED_CHILD_ENVIRONMENT_NAMES'),
    'P2_CONTROLLED_ENVIRONMENT_NAMES': ('mobe.core.runtime.agent.home.environment', 'P2_CONTROLLED_ENVIRONMENT_NAMES'),
    'CompleteChildEnvironment': ('mobe.core.runtime.agent.home.environment', 'CompleteChildEnvironment'),
    'apply_runtime_environment_profile': ('mobe.core.runtime.agent.home.environment', 'apply_runtime_environment_profile'),
    'build_complete_child_environment': ('mobe.core.runtime.agent.home.environment', 'build_complete_child_environment'),
    'resolve_agent_secrets': ('mobe.core.runtime.agent.home.environment', 'resolve_agent_secrets'),
    'AgentRuntimeContext': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'AgentRuntimeContext'),
    'AgentRuntimeError': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'AgentRuntimeError'),
    'AgentRuntimeNotice': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'AgentRuntimeNotice'),
    'AgentRuntimeRoots': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'AgentRuntimeRoots'),
    'AgentToolProfile': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'AgentToolProfile'),
    'SshToolAuthorization': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'SshToolAuthorization'),
    'resolve_agent_runtime_context': ('mobe.core.domain.cells.kinds.agent.runtime.context', 'resolve_agent_runtime_context'),
    'GitAuthorUnresolvedError': ('mobe.core.domain.cells.kinds.agent.runtime.tool_profile', 'GitAuthorUnresolvedError'),
    'resolve_agent_tool_profile': ('mobe.core.domain.cells.kinds.agent.runtime.tool_profile', 'resolve_agent_tool_profile'),
    'AgentHomeError': ('mobe.core.runtime.agent.home.provisioner', 'AgentHomeError'),
    'AgentHomeProvisioner': ('mobe.core.runtime.agent.home.provisioner', 'AgentHomeProvisioner'),
    'HomeReceipt': ('mobe.core.runtime.agent.home.provisioner', 'HomeReceipt'),
    'ResolvedSecret': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'ResolvedSecret'),
    'SecretCatalogEntry': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretCatalogEntry'),
    'SecretCustody': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretCustody'),
    'SecretGrant': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretGrant'),
    'SecretResolver': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretResolver'),
    'SecretResolutionError': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretResolutionError'),
    'SecretSource': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'SecretSource'),
    'secret_environment_name_is_allowed': ('mobe.core.domain.cells.kinds.agent.runtime.secrets', 'secret_environment_name_is_allowed'),
    'AgentSecretStore': ('mobe.core.domain.cells.kinds.agent.secret_store', 'AgentSecretStore'),
    'FingerprintUnavailable': ('mobe.core.domain.cells.kinds.agent.secret_store', 'FingerprintUnavailable'),
    'SecretEvent': ('mobe.core.domain.cells.kinds.agent.secret_store', 'SecretEvent'),
    'StoredSecret': ('mobe.core.domain.cells.kinds.agent.secret_store', 'StoredSecret'),
    'agent_secret_store_exists': ('mobe.core.domain.cells.kinds.agent.secret_store', 'agent_secret_store_exists'),
    'secret_fingerprint': ('mobe.core.domain.cells.kinds.agent.secret_store', 'secret_fingerprint'),
    'ACTOR_NAME_PATTERN': ('mobe.core.domain.cells.kinds.agent.registry._base', 'ACTOR_NAME_PATTERN'),
    'Agent': ('mobe.core.domain.cells.kinds.agent.registry._base', 'Agent'),
    'AgentBlock': ('mobe.core.domain.cells.kinds.agent.registry._base', 'AgentBlock'),
    'AgentError': ('mobe.core.domain.cells.kinds.agent.registry._base', 'AgentError'),
    'AgentExistsError': ('mobe.core.domain.cells.kinds.agent.registry._base', 'AgentExistsError'),
    'AgentNotFoundError': ('mobe.core.domain.cells.kinds.agent.registry._base', 'AgentNotFoundError'),
    'HandoverNotice': ('mobe.core.domain.cells.kinds.agent.registry._base', 'HandoverNotice'),
    'InvalidAgentNameError': ('mobe.core.domain.cells.kinds.agent.registry._base', 'InvalidAgentNameError'),
    'RestoreDisposition': ('mobe.core.domain.cells.kinds.agent.registry._base', 'RestoreDisposition'),
    'normalize_capabilities': ('mobe.core.domain.cells.kinds.agent.registry._base', 'normalize_capabilities'),
    'normalize_harness_args': ('mobe.core.domain.cells.kinds.agent.registry._base', 'normalize_harness_args'),
    'AgentRegistry': ('mobe.core.domain.cells.kinds.agent.registry._core', 'AgentRegistry'),
    'default_registry': ('mobe.core.domain.cells.kinds.agent.registry._core', 'default_registry'),
    'local_actors': ('mobe.core.domain.cells.kinds.agent.registry._core', 'local_actors'),
    'set_default_registry': ('mobe.core.domain.cells.kinds.agent.registry._core', 'set_default_registry'),
    'verify_fetch_claim': ('mobe.core.domain.cells.kinds.agent.registry._core', 'verify_fetch_claim'),
    'AgentHomeMigrationError': ('mobe.core.domain.cells.kinds.agent.migration._base', 'AgentHomeMigrationError'),
    'AgentMigrationAuthorization': ('mobe.core.domain.cells.kinds.agent.migration._base', 'AgentMigrationAuthorization'),
    'AgentMigrationPlan': ('mobe.core.domain.cells.kinds.agent.migration._base', 'AgentMigrationPlan'),
    'MigrationEntry': ('mobe.core.domain.cells.kinds.agent.migration._base', 'MigrationEntry'),
    'MigrationPhase': ('mobe.core.domain.cells.kinds.agent.migration._base', 'MigrationPhase'),
    'MigrationRecord': ('mobe.core.domain.cells.kinds.agent.migration._base', 'MigrationRecord'),
    'SupportKey': ('mobe.core.domain.cells.kinds.agent.migration._base', 'SupportKey'),
    'SupportMatrix': ('mobe.core.domain.cells.kinds.agent.migration._base', 'SupportMatrix'),
    'SupportRow': ('mobe.core.domain.cells.kinds.agent.migration._base', 'SupportRow'),
    'SupportStatus': ('mobe.core.domain.cells.kinds.agent.migration._base', 'SupportStatus'),
    'AgentMigrationBindings': ('mobe.core.domain.cells.kinds.agent.migration._bindings', 'AgentMigrationBindings'),
    'AgentMigrationLivenessProbe': ('mobe.core.domain.cells.kinds.agent.migration._bindings', 'AgentMigrationLivenessProbe'),
    'AgentRuntimeMigrationBindings': ('mobe.core.domain.cells.kinds.agent.migration._bindings', 'AgentRuntimeMigrationBindings'),
    'AgentMigrationCoordinator': ('mobe.core.domain.cells.kinds.agent.migration.coordinator', 'AgentMigrationCoordinator'),
}

__all__ = [
    "ACTOR_NAME_PATTERN",
    "AGENT_HEARTBEAT_TTL_SECONDS",
    "RUNTIME_HEADLESS",
    "RUNTIME_INTERACTIVE",
    "Agent",
    "AgentBlock",
    "AgentActor",
    "AgentAlreadyRunning",
    "AgentBinding",
    "AgentConfig",
    "AgentConfigError",
    "AgentError",
    "AgentExistsError",
    "AgentHomeError",
    "AgentHomeMigrationError",
    "AgentHomeProvisioner",
    "AgentLiveness",
    "AgentNotFoundError",
    "AgentMigrationAuthorization",
    "AgentMigrationBindings",
    "AgentMigrationCoordinator",
    "AgentMigrationLivenessProbe",
    "AgentMigrationPlan",
    "AgentRuntimeMigrationBindings",
    "AgentRegistry",
    "AgentRegistryActor",
    "AgentRuntimeContext",
    "AgentRuntimeError",
    "AgentRuntimeNotice",
    "AgentRuntimeRoots",
    "AgentSecretStore",
    "AgentToolProfile",
    "FingerprintUnavailable",
    "BASE_CHILD_ENVIRONMENT_NAMES",
    "CompleteChildEnvironment",
    "ConfigManifest",
    "ConfigManifestItem",
    "ConfigProjectionReceipt",
    "GENERATED_CHILD_ENVIRONMENT_NAMES",
    "P2_CONTROLLED_ENVIRONMENT_NAMES",
    "HandoverNotice",
    "HomeReceipt",
    "InvalidAgentNameError",
    "NATIVE_CONFIG_MAPPING_VERSION",
    "NativeConfigProjection",
    "NativeProjectionItem",
    "MigrationEntry",
    "MigrationPhase",
    "MigrationRecord",
    "RestoreDisposition",
    "GitAuthorUnresolvedError",
    "ResolvedSecret",
    "RestoreDisposition",
    "SecretCatalogEntry",
    "SecretCustody",
    "SecretEvent",
    "SecretGrant",
    "SecretResolutionError",
    "SecretResolver",
    "SecretSource",
    "StoredSecret",
    "agent_secret_store_exists",
    "secret_environment_name_is_allowed",
    "secret_fingerprint",
    "SshToolAuthorization",
    "SenderIdentityError",
    "apply_runtime_environment_profile",
    "SupportKey",
    "SupportMatrix",
    "SupportRow",
    "SupportStatus",
    "build_complete_child_environment",
    "resolve_agent_secrets",
    "build_native_projection",
    "default_registry",
    "local_actors",
    "materialize_native_projection",
    "normalize_agent_config",
    "require_agent_config",
    "normalize_capabilities",
    "normalize_harness_args",
    "resolve_agent_runtime_context",
    "resolve_agent_tool_profile",
    "set_default_registry",
    "validate_agent_config_location",
    "verify_fetch_claim",
    "verify_native_projection",
]


def __getattr__(name: str):
    try:
        module, symbol = _EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module

    value = getattr(import_module(module), symbol)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
