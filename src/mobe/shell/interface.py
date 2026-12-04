"""Explicit public bindings for the shell domain."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.shell.impl.gui.adapter.operations.client import daemon_request as daemon_request
    from mobe.shell.impl.gui.adapter.operations.client import daemon_request_once as daemon_request_once
    from mobe.shell.impl.cli.commands.workflow.run import _identity as cli_identity
    from mobe.shell.impl.cli.runtime.entry import main as main
    from mobe.shell.impl.cli.commands.routine.commands import routine_app as routine_app
    from mobe.shell.impl.upgrade_bootstrap import prime_post_install_imports as prime_post_install_imports
    from mobe.shell.impl.worker_context import worker_session_binding as worker_session_binding
    from mobe.shell.impl.cli.commands.workflow.run import workflow_app as workflow_app

_FACADE_EXPORTS = {
    'daemon_request': ('mobe.shell.impl.gui.adapter.operations.client', 'daemon_request'),
    'daemon_request_once': ('mobe.shell.impl.gui.adapter.operations.client', 'daemon_request_once'),
    'cli_identity': ('mobe.shell.impl.cli.commands.workflow.run', '_identity'),
    'main': ('mobe.shell.impl.cli.runtime.entry', 'main'),
    'prime_post_install_imports': ('mobe.shell.impl.upgrade_bootstrap', 'prime_post_install_imports'),
    'worker_session_binding': ('mobe.shell.impl.worker_context', 'worker_session_binding'),
    'routine_app': ('mobe.shell.impl.cli.commands.routine.commands', 'routine_app'),
    'workflow_app': ('mobe.shell.impl.cli.commands.workflow.run', 'workflow_app'),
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
    'daemon_request',
    'daemon_request_once',
    'cli_identity',
    'main',
    'prime_post_install_imports',
    'worker_session_binding',
    'routine_app',
    'workflow_app',
]
