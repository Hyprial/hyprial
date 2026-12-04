"""Public CLI composition boundary for command families.

The process entry owns argv, machine-compatibility rewrites and process
exits.  Command families must not import that entry: they register against a
:class:`CliRuntime`, which supplies the two cross-cutting ports every command
needs:

* :meth:`CliRuntime.request` -- the one daemon request client.  The resolver
  is read on every call, so a composition root (or a test) can replace the
  request callable without rebuilding the tree.
* :meth:`CliRuntime.execute` -- the one result boundary.  Operations return a
  :class:`~mobe.cli.output.CliResult` or ``CliStream``; this
  method delegates to the existing ``cli/output.run_command`` renderer.  A
  family never writes stdout/stderr itself.

Minimal B/C usage (registration happens in A's shared
``runtime/registration.py``; the family module only exports the registrar)::

    import typer
    from mobe.cli.output import CliResult
    from mobe.cli.runtime.composition import CliRuntime

    def register_conversations(app: typer.Typer, runtime: CliRuntime) -> None:
        @app.command("list")
        def conversation_list(json_output: bool = typer.Option(False, "--json")) -> None:
            operation = lambda: CliResult(runtime.request("conversations.list", {}))
            runtime.execute(operation, json_output=json_output)

    # A-owned shared wiring:
    runtime.add_registrar(register_conversations, parent=conversation_app)

No placeholder command is registered for an unimplemented family: the
registrar is only called when the real handler exists.  The runtime does not
import the process entry, a command family, Typer's app globals or output
internals, so it can be constructed by a focused test or by a future CLI
composition root.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import typer

JsonObject = dict[str, Any]


class RequestPort(Protocol):
    """The generic daemon request callable injected by the composition root."""

    def __call__(
        self,
        method: str,
        params: JsonObject | None = None,
        *,
        timeout: float | None = None,
        timeout_allowance: float = 0.0,
        restore_wait: float | None = None,
        tty_fd: int | None = None,
    ) -> Any: ...


class ExecutePort(Protocol):
    """The single CliResult/CliStream output boundary."""

    def __call__(
        self,
        operation: Callable[[], Any],
        *,
        json_output: bool,
        json_indent: int | None = None,
        allow_missing_home: bool = False,
        ensure_daemon: bool = True,
    ) -> None: ...


class CommandRegistrar(Protocol):
    """A B/C-style family registrar: register commands, receive live ports."""

    def __call__(self, app: typer.Typer, runtime: "CliRuntime") -> Mapping[str, Any] | None: ...


@dataclass(frozen=True)
class CliRuntime:
    """Live ports and registration surface for one CLI composition root.

    ``request_resolver`` and ``execute_resolver`` are *resolvers*, not bound
    functions: every call resolves the current port.  This preserves the
    existing per-invocation injection contract without making command
    families read a service locator or the entry module.
    """

    app: typer.Typer
    request_resolver: Callable[[], RequestPort]
    execute_resolver: Callable[[], ExecutePort]
    worker_session_resolver: Callable[[], Any] | None = None
    workflow_tier_resolver: Callable[[], Mapping[str, tuple[str, str | None, str]]] | None = None

    def workflow_tier_launches(self) -> Mapping[str, tuple[str, str | None, str]]:
        """Return trusted exact-tier selections for offline workflow authoring."""
        if self.workflow_tier_resolver is None:
            raise RuntimeError("workflow tier launch data is not configured")
        return self.workflow_tier_resolver()

    def request(
        self,
        method: str,
        params: JsonObject | None = None,
        *,
        timeout: float | None = None,
        timeout_allowance: float = 0.0,
        restore_wait: float | None = None,
        tty_fd: int | None = None,
    ) -> Any:
        """Call the injected daemon request client."""

        kwargs: dict[str, Any] = {}
        if timeout is not None:
            kwargs["timeout"] = timeout
        if timeout_allowance:
            kwargs["timeout_allowance"] = timeout_allowance
        if restore_wait is not None:
            kwargs["restore_wait"] = restore_wait
        if tty_fd is not None:
            kwargs["tty_fd"] = tty_fd
        from mobe.cli.output import notice

        def show_notices(value: Any) -> None:
            if method.startswith("org.") and isinstance(value, dict):
                messages = value.get("notices", [])
                if isinstance(messages, list):
                    for message in messages:
                        if isinstance(message, str):
                            notice(message)

        try:
            result = (
                self.request_resolver()(method, **kwargs) if params is None
                else self.request_resolver()(method, params, **kwargs)
            )
        except Exception as error:
            show_notices(getattr(error, "data", None))
            raise
        show_notices(result)
        return result

    def worker_session_binding(self) -> Any:
        """Resolve the carrier binding lazily for this operation."""

        if self.worker_session_resolver is None:
            raise RuntimeError("worker session resolver is not configured")
        return self.worker_session_resolver()

    def execute(
        self,
        operation: Callable[[], Any],
        *,
        json_output: bool,
        json_indent: int | None = None,
        allow_missing_home: bool = False,
        ensure_daemon: bool = True,
    ) -> None:
        """Run one operation through the only result/error output path.

        ``ensure_daemon=False`` marks a command that observes or controls the
        daemon: a connect failure never starts it.
        """

        kwargs: dict[str, Any] = {"json_output": json_output}
        if json_indent is not None:
            kwargs["json_indent"] = json_indent
        if allow_missing_home:
            kwargs["allow_missing_home"] = True
        if not ensure_daemon:
            kwargs["ensure_daemon"] = False
        self.execute_resolver()(operation, **kwargs)

    def add_family(
        self,
        family: typer.Typer,
        *,
        name: str,
        parent: typer.Typer | None = None,
        hidden: bool = False,
    ) -> typer.Typer:
        """Attach one command family to the root (or a parent group)."""

        (parent or self.app).add_typer(family, name=name, hidden=hidden)
        return family

    def add_registrar(
        self,
        register: CommandRegistrar,
        *,
        parent: typer.Typer | None = None,
    ) -> Mapping[str, Any]:
        """Run a family registrar with the live runtime.

        The returned mapping is the registrar's callback namespace.  It is
        intentionally not merged into the runtime or the entry: callers that
        need named callbacks own that mapping.
        """

        return register(parent or self.app, self) or {}
