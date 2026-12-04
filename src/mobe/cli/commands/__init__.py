"""CLI command families composed by mobe.cli."""

"""Command families for the mobe CLI.

Modules here own Typer command registrations; ``mobe.cli`` is the
composition root that imports them in the original registration order and
re-exports their public names.
"""
