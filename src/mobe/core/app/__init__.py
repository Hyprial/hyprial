"""Daemon lifecycle, desired state, supervision, diagnostics and services."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.app.application import DaemonApplication as DaemonApplication
    from mobe.core.app.runtime import DaemonRecoverySummary as DaemonRecoverySummary
    from mobe.core.app.runtime import DaemonEventBridge as DaemonEventBridge
    from mobe.core.app.runtime import ReconcileSummary as ReconcileSummary
    from mobe.core.app.processes.supervisor import HarnessRestoreSummary as HarnessRestoreSummary
    from mobe.core.app.processes.supervisor import ManagedHarnessRuntime as ManagedHarnessRuntime
    from mobe.kernel import ManagedHarnessProcess as ManagedHarnessProcess
    from mobe.core.app.api import HarnessDelivery as HarnessDelivery
    from mobe.core.app.api import HarnessLauncher as HarnessLauncher
    from mobe.core.app.api import HarnessResult as HarnessResult
    from mobe.core.app.api import HarnessResultStatus as HarnessResultStatus
    from mobe.core.app.api import StreamingHarnessProcess as StreamingHarnessProcess
    from mobe.core.runtime.agent.desired_state import DesiredState as DesiredState
    from mobe.core.runtime.agent.desired_state import DesiredStateStore as DesiredStateStore
    from mobe.core.runtime.agent.desired_state import InteractiveSession as InteractiveSession
    from mobe.core.runtime.agent.desired_state import ZenohEndpoints as ZenohEndpoints
    from mobe.kernel import DesiredStateError as DesiredStateError
    from mobe.kernel import HarnessLaunchSpec as HarnessLaunchSpec
    from mobe.core.app.operations.service import LAUNCHD_LABEL as LAUNCHD_LABEL
    from mobe.core.app.operations.service import ServiceConfig as ServiceConfig
    from mobe.core.app.operations.service import ServiceManager as ServiceManager
    from mobe.core.app.operations.service import ServiceOwnershipError as ServiceOwnershipError
    from mobe.core.app.operations.service import ServiceStatus as ServiceStatus
    from mobe.core.app.operations.service import ServiceTemplates as ServiceTemplates

_EXPORTS = {
    'DaemonApplication': ('mobe.core.app.application', 'DaemonApplication'),
    'DaemonRecoverySummary': ('mobe.core.app.runtime', 'DaemonRecoverySummary'),
    'DaemonEventBridge': ('mobe.core.app.runtime', 'DaemonEventBridge'),
    'ReconcileSummary': ('mobe.core.app.runtime', 'ReconcileSummary'),
    'HarnessRestoreSummary': ('mobe.core.app.processes.supervisor', 'HarnessRestoreSummary'),
    'ManagedHarnessRuntime': ('mobe.core.app.processes.supervisor', 'ManagedHarnessRuntime'),
    'ManagedHarnessProcess': ('mobe.kernel', 'ManagedHarnessProcess'),
    'HarnessDelivery': ('mobe.core.app.api', 'HarnessDelivery'),
    'HarnessLauncher': ('mobe.core.app.api', 'HarnessLauncher'),
    'HarnessResult': ('mobe.core.app.api', 'HarnessResult'),
    'HarnessResultStatus': ('mobe.core.app.api', 'HarnessResultStatus'),
    'StreamingHarnessProcess': ('mobe.core.app.api', 'StreamingHarnessProcess'),
    'DesiredState': ('mobe.core.runtime.agent.desired_state', 'DesiredState'),
    'DesiredStateStore': ('mobe.core.runtime.agent.desired_state', 'DesiredStateStore'),
    'InteractiveSession': ('mobe.core.runtime.agent.desired_state', 'InteractiveSession'),
    'ZenohEndpoints': ('mobe.core.runtime.agent.desired_state', 'ZenohEndpoints'),
    'DesiredStateError': ('mobe.kernel', 'DesiredStateError'),
    'HarnessLaunchSpec': ('mobe.kernel', 'HarnessLaunchSpec'),
    'LAUNCHD_LABEL': ('mobe.core.app.operations.service', 'LAUNCHD_LABEL'),
    'ServiceConfig': ('mobe.core.app.operations.service', 'ServiceConfig'),
    'ServiceManager': ('mobe.core.app.operations.service', 'ServiceManager'),
    'ServiceOwnershipError': ('mobe.core.app.operations.service', 'ServiceOwnershipError'),
    'ServiceStatus': ('mobe.core.app.operations.service', 'ServiceStatus'),
    'ServiceTemplates': ('mobe.core.app.operations.service', 'ServiceTemplates'),
}

__all__ = [
    "LAUNCHD_LABEL",
    "DaemonApplication",
    "DaemonRecoverySummary",
    "DaemonEventBridge",
    "DesiredState",
    "DesiredStateError",
    "DesiredStateStore",
    "InteractiveSession",
    "ManagedHarnessProcess",
    "HarnessDelivery",
    "HarnessLaunchSpec",
    "HarnessLauncher",
    "HarnessRestoreSummary",
    "HarnessResult",
    "HarnessResultStatus",
    "ManagedHarnessRuntime",
    "ReconcileSummary",
    "ServiceConfig",
    "ServiceManager",
    "ServiceOwnershipError",
    "ServiceStatus",
    "ServiceTemplates",
    "StreamingHarnessProcess",
    "ZenohEndpoints",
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
