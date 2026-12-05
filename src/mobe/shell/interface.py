"""Explicit public bindings for the shell domain."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.app.upgrade_bootstrap import prime_post_install_imports as prime_post_install_imports

_FACADE_EXPORTS = {
    'prime_post_install_imports': ('mobe.core.app.upgrade_bootstrap', 'prime_post_install_imports'),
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
    'prime_post_install_imports',
]
