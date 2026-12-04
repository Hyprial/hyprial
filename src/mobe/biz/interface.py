"""Explicit public bindings for the biz domain."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.biz.impl.routine.execution.coordinator.generation import AgentCreationCompensation as AgentCreationCompensation
    from mobe.biz.impl.routine.templates import BUILTIN_TEMPLATES as BUILTIN_TEMPLATES
    from mobe.biz.impl.routine.execution.pac_dispatch import PacRoutineDispatch as PacRoutineDispatch
    from mobe.biz.impl.hooks.quota.consumer import QuotaHookConsumer as QuotaHookConsumer
    from mobe.biz.impl.hooks.quota.consumer import QuotaWatchdogAuthority as QuotaWatchdogAuthority
    from mobe.biz.impl.hooks.quota.policy import QuotaWatchdog as QuotaWatchdog
    from mobe.biz.impl.hooks.recap import RecapHookConsumer as RecapHookConsumer
    from mobe.biz.impl.hooks.recap import RecapWriter as RecapWriter
    from mobe.biz.impl.hooks.reminder import REPLY_REMINDER_EVENTS as REPLY_REMINDER_EVENTS
    from mobe.biz.impl.hooks.reminder import ReplyReminderConsumer as ReplyReminderConsumer
    from mobe.biz.impl.routine.execution.coordinator import RoutineCoordinator as RoutineCoordinator
    from mobe.biz.impl.routine.execution.coordinator.generation import RoutineCoordinatorError as RoutineCoordinatorError
    from mobe.biz.impl.routine.execution.coordinator.generation import RoutineCoordinatorTimeout as RoutineCoordinatorTimeout
    from mobe.biz.impl.routine.contracts.schema import RoutineSchemaError as RoutineSchemaError
    from mobe.biz.impl.routine.execution.service import RoutineService as RoutineService
    from mobe.biz.impl.routine.execution.service import RoutineServiceError as RoutineServiceError
    from mobe.biz.impl.routine.contracts.schema import RoutineSpec as RoutineSpec
    from mobe.biz.impl.routine.storage.store import RoutineStore as RoutineStore
    from mobe.biz.impl.service.discovery import discover_installed_services as discover_installed_services
    from mobe.biz.impl.service.discovery import ServiceDiscoveryError as ServiceDiscoveryError
    from mobe.biz.impl.usage_actor import UsageAuthority as UsageAuthority
    from mobe.biz.impl.workflow.identity import actor_owner as actor_owner
    from mobe.biz.impl.routine.execution.coordinator import add_command as add_command
    from mobe.biz.impl.workflow.identity import check_actor_claim as check_actor_claim
    from mobe.biz.impl.routine.contracts.schema import load_routine as load_routine
    from mobe.biz.impl.routine.contracts.schema import load_routine_text as load_routine_text
    from mobe.biz.impl.routine.storage.agent_uris import migrate_routine_agent_uris as migrate_routine_agent_uris
    from mobe.biz.impl.routine.execution.coordinator import remove_command as remove_command
    from mobe.biz.impl.routine.templates import render_template as render_template
    from mobe.biz.impl.turn_pulse import signal_turn_ended as signal_turn_ended
    from mobe.biz.impl.workflow.identity import state_dir as state_dir
    from mobe.biz.impl.routine.templates import template_text as template_text
    from mobe.biz.impl.usage import usage_collection_disabled as usage_collection_disabled

_FACADE_EXPORTS = {
    'AgentCreationCompensation': ('mobe.biz.impl.routine.execution.coordinator.generation', 'AgentCreationCompensation'),
    'BUILTIN_TEMPLATES': ('mobe.biz.impl.routine.templates', 'BUILTIN_TEMPLATES'),
    'PacRoutineDispatch': ('mobe.biz.impl.routine.execution.pac_dispatch', 'PacRoutineDispatch'),
    'REPLY_REMINDER_EVENTS': ('mobe.biz.impl.hooks.reminder', 'REPLY_REMINDER_EVENTS'),
    'QuotaHookConsumer': ('mobe.biz.impl.hooks.quota.consumer', 'QuotaHookConsumer'),
    'QuotaWatchdog': ('mobe.biz.impl.hooks.quota.policy', 'QuotaWatchdog'),
    'QuotaWatchdogAuthority': ('mobe.biz.impl.hooks.quota.consumer', 'QuotaWatchdogAuthority'),
    'RecapHookConsumer': ('mobe.biz.impl.hooks.recap', 'RecapHookConsumer'),
    'RecapWriter': ('mobe.biz.impl.hooks.recap', 'RecapWriter'),
    'ReplyReminderConsumer': ('mobe.biz.impl.hooks.reminder', 'ReplyReminderConsumer'),
    'RoutineCoordinator': ('mobe.biz.impl.routine.execution.coordinator', 'RoutineCoordinator'),
    'RoutineCoordinatorError': ('mobe.biz.impl.routine.execution.coordinator.generation', 'RoutineCoordinatorError'),
    'RoutineCoordinatorTimeout': ('mobe.biz.impl.routine.execution.coordinator.generation', 'RoutineCoordinatorTimeout'),
    'RoutineSchemaError': ('mobe.biz.impl.routine.contracts.schema', 'RoutineSchemaError'),
    'RoutineService': ('mobe.biz.impl.routine.execution.service', 'RoutineService'),
    'RoutineServiceError': ('mobe.biz.impl.routine.execution.service', 'RoutineServiceError'),
    'RoutineSpec': ('mobe.biz.impl.routine.contracts.schema', 'RoutineSpec'),
    'RoutineStore': ('mobe.biz.impl.routine.storage.store', 'RoutineStore'),
    'discover_installed_services': ('mobe.biz.impl.service.discovery', 'discover_installed_services'),
    'ServiceDiscoveryError': ('mobe.biz.impl.service.discovery', 'ServiceDiscoveryError'),
    'UsageAuthority': ('mobe.biz.impl.usage_actor', 'UsageAuthority'),
    'actor_owner': ('mobe.biz.impl.workflow.identity', 'actor_owner'),
    'add_command': ('mobe.biz.impl.routine.execution.coordinator', 'add_command'),
    'check_actor_claim': ('mobe.biz.impl.workflow.identity', 'check_actor_claim'),
    'load_routine': ('mobe.biz.impl.routine.contracts.schema', 'load_routine'),
    'load_routine_text': ('mobe.biz.impl.routine.contracts.schema', 'load_routine_text'),
    'migrate_routine_agent_uris': ('mobe.biz.impl.routine.storage.agent_uris', 'migrate_routine_agent_uris'),
    'remove_command': ('mobe.biz.impl.routine.execution.coordinator', 'remove_command'),
    'render_template': ('mobe.biz.impl.routine.templates', 'render_template'),
    'signal_turn_ended': ('mobe.biz.impl.turn_pulse', 'signal_turn_ended'),
    'state_dir': ('mobe.biz.impl.workflow.identity', 'state_dir'),
    'template_text': ('mobe.biz.impl.routine.templates', 'template_text'),
    'usage_collection_disabled': ('mobe.biz.impl.usage', 'usage_collection_disabled'),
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
