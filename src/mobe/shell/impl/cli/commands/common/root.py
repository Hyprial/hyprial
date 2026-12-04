"""The root Typer application object for the mobe CLI.

Kept in its own module so command-family modules can decorate against it
without importing the composition root (``mobe.cli``).
"""
from __future__ import annotations

from mobe.shell.impl.cli.commands.common.groups import group
from mobe.shell.impl.cli.runtime.legacy_paths import MovedPathGroup


app = group(
    add_completion=False,
    cls=MovedPathGroup,
    help="mobe command line interface.",
    rich_markup_mode="rich",
)
