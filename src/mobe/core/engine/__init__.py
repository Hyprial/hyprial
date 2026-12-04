"""Actor engine public exports."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.engine.contracts import ActorAdmissionError as ActorAdmissionError
    from mobe.core.engine.contracts import ActorEvent as ActorEvent
    from mobe.core.engine.contracts import ActorEventKind as ActorEventKind
    from mobe.core.engine.contracts import ActorFailedError as ActorFailedError
    from mobe.core.engine.contracts import ActorHandle as ActorHandle
    from mobe.core.engine.contracts import ActorSnapshot as ActorSnapshot
    from mobe.core.engine.contracts import ActorSpec as ActorSpec
    from mobe.core.engine.contracts import ActorState as ActorState
    from mobe.core.engine.contracts import AdmissionResult as AdmissionResult
    from mobe.core.engine.contracts import DrainReport as DrainReport
    from mobe.core.engine.contracts import ExpectedActorError as ExpectedActorError
    from mobe.core.engine.policies import DEFAULT_POLICIES as DEFAULT_POLICIES
    from mobe.core.engine.policies import EXTERNAL_IO as EXTERNAL_IO
    from mobe.core.engine.policies import PROCESS_LIFECYCLE as PROCESS_LIFECYCLE
    from mobe.core.engine.policies import STATE_AUTHORITY as STATE_AUTHORITY
    from mobe.core.engine.policies import SupervisionPolicy as SupervisionPolicy

_EXPORTS = {
    'ActorAdmissionError': ('mobe.core.engine.contracts', 'ActorAdmissionError'),
    'ActorEvent': ('mobe.core.engine.contracts', 'ActorEvent'),
    'ActorEventKind': ('mobe.core.engine.contracts', 'ActorEventKind'),
    'ActorFailedError': ('mobe.core.engine.contracts', 'ActorFailedError'),
    'ActorHandle': ('mobe.core.engine.contracts', 'ActorHandle'),
    'ActorSnapshot': ('mobe.core.engine.contracts', 'ActorSnapshot'),
    'ActorSpec': ('mobe.core.engine.contracts', 'ActorSpec'),
    'ActorState': ('mobe.core.engine.contracts', 'ActorState'),
    'AdmissionResult': ('mobe.core.engine.contracts', 'AdmissionResult'),
    'DrainReport': ('mobe.core.engine.contracts', 'DrainReport'),
    'ExpectedActorError': ('mobe.core.engine.contracts', 'ExpectedActorError'),
    'DEFAULT_POLICIES': ('mobe.core.engine.policies', 'DEFAULT_POLICIES'),
    'EXTERNAL_IO': ('mobe.core.engine.policies', 'EXTERNAL_IO'),
    'PROCESS_LIFECYCLE': ('mobe.core.engine.policies', 'PROCESS_LIFECYCLE'),
    'STATE_AUTHORITY': ('mobe.core.engine.policies', 'STATE_AUTHORITY'),
    'SupervisionPolicy': ('mobe.core.engine.policies', 'SupervisionPolicy'),
}

__all__ = [
    "DEFAULT_POLICIES",
    "EXTERNAL_IO",
    "PROCESS_LIFECYCLE",
    "STATE_AUTHORITY",
    "ActorAdmissionError",
    "ActorEvent",
    "ActorEventKind",
    "ActorFailedError",
    "ActorHandle",
    "ActorSnapshot",
    "ActorSpec",
    "ActorState",
    "AdmissionResult",
    "DrainReport",
    "ExpectedActorError",
    "SupervisionPolicy",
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
