"""The shell bootstrap is the one owner of the post-install module warmup."""

from __future__ import annotations

from mobe.shell import prime_post_install_imports
from mobe.cli.commands.socialware.commands import (
    _prime_post_install_restart_imports,
)


def test_cli_preload_is_the_public_shell_capability() -> None:
    assert _prime_post_install_restart_imports() == prime_post_install_imports()


def test_shell_bootstrap_loads_the_named_daemon_and_identity_modules() -> None:
    primed = prime_post_install_imports()
    assert "mobe.core.runtime.harness.model_provider" in primed
    assert "mobe.core.domain.cells.kinds.agent.runtime" in primed


def test_shell_public_face_has_no_desktop_network_adapter() -> None:
    import mobe.shell as shell

    assert "desktop_network" not in dir(shell)
    assert not hasattr(shell, "desktop_network")
