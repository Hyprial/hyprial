from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

from typer import Exit

import pytest

from mobe.cli.commands.common.services import get_services as _cli_get_services
import mobe.cli.runtime.entry  # noqa: F401  (installs the explicit CLI composition)


def run_legacy_launcher(name, cwd, *, nickname=None, resume=None, runtime_args=(),
                        model_provider=None, model=None, ignore_stored_args=False):
    """Capture the retained launcher in isolation from the daemon-owned start command."""
    services = _cli_get_services()
    stdout, stderr = StringIO(), StringIO()
    code = 0
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            services.runtime.execute(lambda: services._start_interactive_claude(
                name=name, cwd=cwd, nickname=nickname, resume=resume, runtime_args=runtime_args,
                model_provider=model_provider, model=model, ignore_stored_args=ignore_stored_args,
                json_output=True), json_output=True)
        except Exit as error:
            code = error.exit_code
    return SimpleNamespace(exit_code=code, stdout=stdout.getvalue(), stderr=stderr.getvalue(), stderr_stream=stderr,
                           output=stdout.getvalue() + stderr.getvalue())


@pytest.fixture(autouse=True)
def _legacy_runtime_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """These pre-P22 cases pin the unconfigured interactive mode."""

    monkeypatch.setattr(_cli_get_services(), "_runtime_context_environment", lambda **_kwargs: None)


@pytest.fixture(autouse=True)
def _initialized_command_home(tmp_path: Path) -> None:
    (tmp_path / "home").mkdir(mode=0o700)
