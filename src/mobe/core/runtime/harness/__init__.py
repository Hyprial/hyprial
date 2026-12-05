"""Claude, Pi, Codex, and packaged Jev harness processes."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .terminal.recovery import reconcile_snapshot as reconcile_snapshot
    from .terminal.carrier import MemberCarrierBinding as MemberCarrierBinding
    from .terminal.carrier import MemberCarrierReports as MemberCarrierReports
    from .capabilities import launch_model_selection_error as launch_model_selection_error
    from .runtime.interactive_env import safe_gateway_setting as safe_gateway_setting
    from mobe.core.edge.adapters.harness.agent_sdk import ClaudeAgentSdkProcess as ClaudeAgentSdkProcess
    from mobe.core.edge.adapters.harness.codex.client import CodexAppServerClient as CodexAppServerClient
    from mobe.core.edge.adapters.harness.codex.client import CodexAppServerProcess as CodexAppServerProcess
    from mobe.core.edge.adapters.harness.codex.app_server import CodexInteractiveAppServer as CodexInteractiveAppServer
    from mobe.core.edge.adapters.harness.codex.carrier import CodexInteractiveCarrier as CodexInteractiveCarrier
    from mobe.core.runtime.harness.protocol.common import HarnessStartError as HarnessStartError
    from mobe.core.runtime.harness.runtime.launcher import HarnessLauncher as HarnessLauncher
    from mobe.core.runtime.harness.runtime.launcher import is_streaming_spec as is_streaming_spec
    from mobe.core.edge.adapters.harness.pi.rpc_client import PiRpcClient as PiRpcClient
    from mobe.core.edge.adapters.harness.pi.rpc_process import PiRpcProcess as PiRpcProcess
    from mobe.core.edge.adapters.harness.python_worker import PythonHarnessProcess as PythonHarnessProcess
    from mobe.core.runtime.harness.streaming.base import BaseTurnProcess as BaseTurnProcess
    from mobe.core.runtime.harness.streaming.base import ConcurrentTurnProcess as ConcurrentTurnProcess
    from mobe.core.runtime.harness.streaming.process import SequentialTurnProcess as SequentialTurnProcess
    from mobe.core.runtime.harness.streaming.process import StreamingTurnProcess as StreamingTurnProcess
    from mobe.core.runtime.harness.streaming.protocol import TurnClient as TurnClient
    from mobe.core.runtime.harness.turn_delivery.turn.turn_runtime import TurnRuntime as TurnRuntime

_EXPORTS = {
    "reconcile_snapshot": ("mobe.core.runtime.harness.terminal.recovery", "reconcile_snapshot"),
    "MemberCarrierBinding": ("mobe.core.runtime.harness.terminal.carrier", "MemberCarrierBinding"),
    "MemberCarrierReports": ("mobe.core.runtime.harness.terminal.carrier", "MemberCarrierReports"),
    "launch_model_selection_error": ("mobe.core.runtime.harness.capabilities", "launch_model_selection_error"),
    "safe_gateway_setting": ("mobe.core.runtime.harness.runtime.interactive_env", "safe_gateway_setting"),
    'ClaudeAgentSdkProcess': ('mobe.core.edge.adapters.harness.agent_sdk', 'ClaudeAgentSdkProcess'),
    'CodexAppServerClient': ('mobe.core.edge.adapters.harness.codex.client', 'CodexAppServerClient'),
    'CodexAppServerProcess': ('mobe.core.edge.adapters.harness.codex.client', 'CodexAppServerProcess'),
    'CodexInteractiveAppServer': ('mobe.core.edge.adapters.harness.codex.app_server', 'CodexInteractiveAppServer'),
    'CodexInteractiveCarrier': ('mobe.core.edge.adapters.harness.codex.carrier', 'CodexInteractiveCarrier'),
    'HarnessStartError': ('mobe.core.runtime.harness.protocol.common', 'HarnessStartError'),
    'HarnessLauncher': ('mobe.core.runtime.harness.runtime.launcher', 'HarnessLauncher'),
    'is_streaming_spec': ('mobe.core.runtime.harness.runtime.launcher', 'is_streaming_spec'),
    'PiRpcClient': ('mobe.core.edge.adapters.harness.pi.rpc_client', 'PiRpcClient'),
    'PiRpcProcess': ('mobe.core.edge.adapters.harness.pi.rpc_process', 'PiRpcProcess'),
    'PythonHarnessProcess': ('mobe.core.edge.adapters.harness.python_worker', 'PythonHarnessProcess'),
    'BaseTurnProcess': ('mobe.core.runtime.harness.streaming.base', 'BaseTurnProcess'),
    'ConcurrentTurnProcess': ('mobe.core.runtime.harness.streaming.base', 'ConcurrentTurnProcess'),
    'SequentialTurnProcess': ('mobe.core.runtime.harness.streaming.process', 'SequentialTurnProcess'),
    'StreamingTurnProcess': ('mobe.core.runtime.harness.streaming.process', 'StreamingTurnProcess'),
    'TurnClient': ('mobe.core.runtime.harness.streaming.protocol', 'TurnClient'),
    'TurnRuntime': ('mobe.core.runtime.harness.turn_delivery.turn.turn_runtime', 'TurnRuntime'),
}

__all__ = [
    "MemberCarrierBinding",
    "MemberCarrierReports",
    "ClaudeAgentSdkProcess",
    "BaseTurnProcess",
    "CodexAppServerClient",
    "CodexAppServerProcess",
    "CodexInteractiveAppServer",
    "CodexInteractiveCarrier",
    "ConcurrentTurnProcess",
    "HarnessLauncher",
    "HarnessStartError",
    "PiRpcClient",
    "PiRpcProcess",
    "PythonHarnessProcess",
    "SequentialTurnProcess",
    "StreamingTurnProcess",
    "TurnClient",
    "TurnRuntime",
    "is_streaming_spec",
    "launch_model_selection_error",
    "reconcile_snapshot",
    "safe_gateway_setting",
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
