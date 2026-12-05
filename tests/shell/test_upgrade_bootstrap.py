"""The shell bootstrap is the one owner of the post-install module warmup.

Decision (2026-12-05, shell retirement round 3): the old shell public face
keeps exactly one export, ``prime_post_install_imports``.  ``main``,
``daemon_request``, ``daemon_request_once``, ``cli_identity``,
``worker_session_binding``, ``routine_app`` and ``workflow_app`` had no
product caller left; their two live test consumers go through the providers
that already delivered the behaviour.  The warmup itself is unchanged and is
still called by the current product operation, so the two warmup tests below
must stay green before and after the retirement.
"""

from __future__ import annotations

import pytest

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


@pytest.mark.parametrize("name", [
    "main",
    "daemon_request",
    "daemon_request_once",
    "cli_identity",
    "worker_session_binding",
    "routine_app",
    "workflow_app",
])
def test_shell_public_face_retires_the_seven_unused_facade_exports(name: str) -> None:
    import mobe.shell as shell

    assert name not in shell.__all__
    with pytest.raises(AttributeError) as caught:
        getattr(shell, name)
    assert name in str(caught.value)
    assert name not in dir(shell)


def test_shell_public_face_keeps_only_the_post_install_warmup() -> None:
    import mobe.shell as shell

    assert shell.__all__ == ["prime_post_install_imports"]


def test_shell_public_face_has_no_desktop_network_adapter() -> None:
    import mobe.shell as shell

    assert "desktop_network" not in dir(shell)
    assert not hasattr(shell, "desktop_network")
