"""The ``mobe`` command-line shell: commands/ (Typer command families),
runtime/ (the composition root that wires them and binds CliServices) and
inventory.py (the registered command inventory behind ``mobe help``).
"""

__all__ = ["main"]


def __getattr__(name: str):
    if name != "main":
        raise AttributeError(name)
    from .runtime.entry import main

    return main
