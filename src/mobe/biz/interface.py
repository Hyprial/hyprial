"""Explicit public bindings for the biz domain."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.domain.pac.routine.execution.coordinator.generation import AgentCreationCompensation as AgentCreationCompensation
    from mobe.core.domain.pac.routine.templates import BUILTIN_TEMPLATES as BUILTIN_TEMPLATES
    from mobe.core.domain.pac.routine.execution.pac_dispatch import PacRoutineDispatch as PacRoutineDispatch
    from mobe.core.app.biz_hooks.quota.consumer import QuotaHookConsumer as QuotaHookConsumer
    from mobe.core.app.biz_hooks.quota.consumer import QuotaWatchdogAuthority as QuotaWatchdogAuthority
    from mobe.core.app.biz_hooks.quota.policy import QuotaWatchdog as QuotaWatchdog
    from mobe.core.app.biz_hooks.recap import RecapHookConsumer as RecapHookConsumer
    from mobe.core.app.biz_hooks.recap import RecapWriter as RecapWriter
    from mobe.core.app.biz_hooks.reminder import REPLY_REMINDER_EVENTS as REPLY_REMINDER_EVENTS
    from mobe.core.app.biz_hooks.reminder import ReplyReminderConsumer as ReplyReminderConsumer
    from mobe.core.domain.pac.routine.execution.coordinator import RoutineCoordinator as RoutineCoordinator
    from mobe.core.domain.pac.routine.execution.coordinator.generation import RoutineCoordinatorError as RoutineCoordinatorError
    from mobe.core.domain.pac.routine.execution.coordinator.generation import RoutineCoordinatorTimeout as RoutineCoordinatorTimeout
    from mobe.core.domain.pac.routine.contracts.schema import RoutineSchemaError as RoutineSchemaError
    from mobe.core.domain.pac.routine.execution.service import RoutineService as RoutineService
    from mobe.core.domain.pac.routine.execution.service import RoutineServiceError as RoutineServiceError
    from mobe.core.domain.pac.routine.contracts.schema import RoutineSpec as RoutineSpec
    from mobe.core.domain.pac.routine.storage.store import RoutineStore as RoutineStore
    from mobe.core.app.service.discovery import discover_installed_services as discover_installed_services
    from mobe.core.app.service.discovery import ServiceDiscoveryError as ServiceDiscoveryError
    from mobe.core.app.usage.actor import UsageAuthority as UsageAuthority
    from mobe.core.domain.pac.workflow.identity import actor_owner as actor_owner
    from mobe.core.domain.pac.routine.execution.coordinator import add_command as add_command
    from mobe.core.domain.pac.workflow.identity import check_actor_claim as check_actor_claim
    from mobe.core.domain.pac.routine.contracts.schema import load_routine as load_routine
    from mobe.core.domain.pac.routine.contracts.schema import load_routine_text as load_routine_text
    from mobe.core.domain.pac.routine.storage.agent_uris import migrate_routine_agent_uris as migrate_routine_agent_uris
    from mobe.core.domain.pac.routine.execution.coordinator import remove_command as remove_command
    from mobe.core.domain.pac.routine.templates import render_template as render_template
    from mobe.core.app.turn_pulse import signal_turn_ended as signal_turn_ended
    from mobe.core.domain.pac.workflow.identity import state_dir as state_dir
    from mobe.core.domain.pac.routine.templates import template_text as template_text
    from mobe.core.app.usage.collection import usage_collection_disabled as usage_collection_disabled

_FACADE_EXPORTS = {
    'AgentCreationCompensation': ('mobe.core.domain.pac.routine.execution.coordinator.generation', 'AgentCreationCompensation'),
    'BUILTIN_TEMPLATES': ('mobe.core.domain.pac.routine.templates', 'BUILTIN_TEMPLATES'),
    'PacRoutineDispatch': ('mobe.core.domain.pac.routine.execution.pac_dispatch', 'PacRoutineDispatch'),
    'REPLY_REMINDER_EVENTS': ('mobe.core.app.biz_hooks.reminder', 'REPLY_REMINDER_EVENTS'),
    'QuotaHookConsumer': ('mobe.core.app.biz_hooks.quota.consumer', 'QuotaHookConsumer'),
    'QuotaWatchdog': ('mobe.core.app.biz_hooks.quota.policy', 'QuotaWatchdog'),
    'QuotaWatchdogAuthority': ('mobe.core.app.biz_hooks.quota.consumer', 'QuotaWatchdogAuthority'),
    'RecapHookConsumer': ('mobe.core.app.biz_hooks.recap', 'RecapHookConsumer'),
    'RecapWriter': ('mobe.core.app.biz_hooks.recap', 'RecapWriter'),
    'ReplyReminderConsumer': ('mobe.core.app.biz_hooks.reminder', 'ReplyReminderConsumer'),
    'RoutineCoordinator': ('mobe.core.domain.pac.routine.execution.coordinator', 'RoutineCoordinator'),
    'RoutineCoordinatorError': ('mobe.core.domain.pac.routine.execution.coordinator.generation', 'RoutineCoordinatorError'),
    'RoutineCoordinatorTimeout': ('mobe.core.domain.pac.routine.execution.coordinator.generation', 'RoutineCoordinatorTimeout'),
    'RoutineSchemaError': ('mobe.core.domain.pac.routine.contracts.schema', 'RoutineSchemaError'),
    'RoutineService': ('mobe.core.domain.pac.routine.execution.service', 'RoutineService'),
    'RoutineServiceError': ('mobe.core.domain.pac.routine.execution.service', 'RoutineServiceError'),
    'RoutineSpec': ('mobe.core.domain.pac.routine.contracts.schema', 'RoutineSpec'),
    'RoutineStore': ('mobe.core.domain.pac.routine.storage.store', 'RoutineStore'),
    'discover_installed_services': ('mobe.core.app.service.discovery', 'discover_installed_services'),
    'ServiceDiscoveryError': ('mobe.core.app.service.discovery', 'ServiceDiscoveryError'),
    'UsageAuthority': ('mobe.core.app.usage.actor', 'UsageAuthority'),
    'actor_owner': ('mobe.core.domain.pac.workflow.identity', 'actor_owner'),
    'add_command': ('mobe.core.domain.pac.routine.execution.coordinator', 'add_command'),
    'check_actor_claim': ('mobe.core.domain.pac.workflow.identity', 'check_actor_claim'),
    'load_routine': ('mobe.core.domain.pac.routine.contracts.schema', 'load_routine'),
    'load_routine_text': ('mobe.core.domain.pac.routine.contracts.schema', 'load_routine_text'),
    'migrate_routine_agent_uris': ('mobe.core.domain.pac.routine.storage.agent_uris', 'migrate_routine_agent_uris'),
    'remove_command': ('mobe.core.domain.pac.routine.execution.coordinator', 'remove_command'),
    'render_template': ('mobe.core.domain.pac.routine.templates', 'render_template'),
    'signal_turn_ended': ('mobe.core.app.turn_pulse', 'signal_turn_ended'),
    'state_dir': ('mobe.core.domain.pac.workflow.identity', 'state_dir'),
    'template_text': ('mobe.core.domain.pac.routine.templates', 'template_text'),
    'usage_collection_disabled': ('mobe.core.app.usage.collection', 'usage_collection_disabled'),
}


def __getattr__(name: str):
    try:
        module_path, symbol_name = _FACADE_EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module

    resolved_module = import_module(module_path)
    export = resolved_module if symbol_name is None else getattr(resolved_module, symbol_name)
    globals()[name] = export
    return export


def __dir__() -> list[str]:
    return sorted(__all__)


__all__ = [
    'AgentCreationCompensation',
    'BUILTIN_TEMPLATES',
    'PacRoutineDispatch',
    'REPLY_REMINDER_EVENTS',
    'QuotaHookConsumer',
    'QuotaWatchdog',
    'QuotaWatchdogAuthority',
    'RecapHookConsumer',
    'RecapWriter',
    'ReplyReminderConsumer',
    'RoutineCoordinator',
    'RoutineCoordinatorError',
    'RoutineCoordinatorTimeout',
    'RoutineSchemaError',
    'RoutineService',
    'RoutineServiceError',
    'RoutineSpec',
    'RoutineStore',
    'UsageAuthority',
    'actor_owner',
    'add_command',
    'check_actor_claim',
    'discover_installed_services',
    'ServiceDiscoveryError',
    'load_routine',
    'load_routine_text',
    'migrate_routine_agent_uris',
    'remove_command',
    'render_template',
    'signal_turn_ended',
    'state_dir',
    'template_text',
    'usage_collection_disabled',
]
