"""Compose the public member start request into a registered Agent and a lifecycle launch."""

from __future__ import annotations

from dataclasses import replace
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from hyprial.daemon.impl.adapters.spec import is_adapter_provider
from hyprial.daemon.impl.harnesses.actor.io_port import (
    HarnessCwdMissingError,
    validate_harness_cwd,
)
from hyprial.daemon.impl.ipc.params import (
    JsonObject,
    _optional_string_param,
    _required_string,
)
from .preflight import check_member
from .orchestrator import start_member
from hyprial.identity import RUNTIME_HEADLESS, RUNTIME_INTERACTIVE
from hyprial.kernel import DECLARED_HARNESSES, DaemonRequestError, HarnessLaunchSpec, ipc_errors


class _AgentStartMixin:
    """Application cluster mixin; the state owner is DaemonApplication."""

    def _ipc_agent_start(self, params) -> Any:
        plain_name = _required_string(params.get("name"), "name")
        agent = self.agents.get(plain_name)
        name = agent.actor if agent is not None else self.agents.native_actor(plain_name)
        requested_harness = _optional_string_param(params.get("harness"), "harness")
        requested_provider = _optional_string_param(params.get("provider"), "provider")
        requested_model = _optional_string_param(params.get("model"), "model")
        requested_member = _optional_string_param(params.get("member"), "member")
        requested_cwd = _optional_string_param(params.get("cwd"), "cwd")
        session_ref = _optional_string_param(params.get("sessionRef"), "sessionRef")
        if session_ref is not None and agent is None:
            raise DaemonRequestError(ipc_errors.AGENT_NOT_FOUND, "Resume requires an existing Agent.")
        members = [item for item in self.desired_state.load().harnesses
                   if item.name == name and (item.member or name) == (requested_member or name)]
        retained = next((item for item in members if item.status == "stopped" and requested_harness in (None, item.harness)), None)
        mode = params.get("mode", "headless")
        headless = mode == "headless"
        from hyprial.daemon.impl.application.model_binding.admission import pin, status

        binding = (None if agent is None else status(
            self, agent, requested_member if requested_member not in (None, name) else agent.uri,
        ).binding)
        harness = requested_harness or (
            retained.harness if retained is not None else
            binding.configuration.harness if binding is not None else
            agent.preferred_harness if agent is not None else None
        )
        if harness is None:
            intents = [item.harness for item in members]
            if len(intents) == 1:
                harness = intents[0]
        if harness is None:
            raise DaemonRequestError(
                ipc_errors.INVALID_ARGUMENT,
                "agent.start needs a harness: pass harness, or register a "
                "preferred harness by creating the agent first",
            )
        selected = pin(self, HarnessLaunchSpec(harness, name, headless, member=requested_member,
                       model=requested_model, model_provider=requested_provider))
        if "approve" in params:
            if harness != "pi" or not isinstance(params["approve"], bool):
                raise DaemonRequestError(
                    ipc_errors.INVALID_ARGUMENT, "approve is a Pi-only boolean"
                )
            if params["approve"] is False:
                raise DaemonRequestError(
                    "PI_P2_LAUNCH_UNTRUSTED", "Pi working directory was not approved"
                )
            if requested_cwd is None or not requested_cwd.strip():
                raise DaemonRequestError(
                    ipc_errors.INVALID_ARGUMENT, "Pi approval requires explicit cwd"
                )
        if is_adapter_provider(harness):
            raise DaemonRequestError(
                ipc_errors.USE_ADAPTER_COMMAND,
                f"{harness} is an external-platform adapter; use "
                "'hyprial adapter start <name>'",
            )
        if harness not in DECLARED_HARNESSES:
            raise DaemonRequestError(
                ipc_errors.INVALID_ARGUMENT,
                f"unknown harness {harness!r}; expected one of "
                f"{', '.join(sorted(DECLARED_HARNESSES))}",
            )
        check_member(self, agent, selected, members)
        prior = next((item for item in members if item.harness == harness), None)
        pinned_binary: str | None = None
        if harness in {"claude", "pi", "codex", "agy"} and (
            prior is None or not prior.command
        ):
            pinned_binary = shutil.which(harness)
            if pinned_binary is None:
                raise DaemonRequestError(
                    ipc_errors.HARNESS_BINARY_MISSING,
                    f"{harness} binary not found on PATH; install it (or fix "
                    f"PATH) before starting a {harness} connector",
                )
        if prior is not None:
            cwd = prior.cwd
            command = list(prior.command) if prior.command else None
        else:
            cwd = agent.cwd if agent is not None and agent.cwd else None
            if harness == "jev":
                command = [
                    os.path.abspath(sys.executable),
                    "-m",
                    "hyprial.daemon.impl.harnesses.python_worker._python_worker",
                    "--kind",
                    "jev",
                ]
            else:
                command = None
        if pinned_binary is not None:
            command = [os.path.abspath(pinned_binary)]
        if requested_cwd is not None:
            if not Path(requested_cwd).is_absolute():
                raise DaemonRequestError(
                    ipc_errors.INVALID_ARGUMENT, "cwd must be an absolute directory path"
                )
            try:
                validate_harness_cwd(
                    HarnessLaunchSpec(harness, name, headless=headless, cwd=requested_cwd)
                )
            except HarnessCwdMissingError as error:
                raise DaemonRequestError(error.code, str(error)) from error
            cwd = requested_cwd
            if params.get("approve") is True:
                try:
                    cwd = str(Path(requested_cwd).resolve(strict=True))
                except OSError as error:
                    raise DaemonRequestError(
                        "HARNESS_CWD_MISSING", "Approved working directory is unavailable"
                    ) from error
        if cwd is None:
            cwd = self._agent_session_domains.agent.resolve_workspace_path(name)
        create_params: JsonObject = {
            "name": name,
            "existing": "reuse",
            "harness": harness,
            "runtime": RUNTIME_HEADLESS if headless else RUNTIME_INTERACTIVE,
            "cwd": str(cwd),
            "member": requested_member or name,
        }
        if binding is None and requested_provider is not None and harness != "jev":
            create_params["provider"] = requested_provider
        if binding is None and requested_model is not None and harness != "jev":
            create_params["model"] = requested_model
        moved_pi = False
        if harness == "pi" and retained is not None and requested_cwd is not None:
            try:
                canonical_cwd = Path(cwd).resolve(strict=True)
            except (OSError, RuntimeError) as error:
                raise DaemonRequestError(ipc_errors.HARNESS_CWD_MISSING, "Working directory is unavailable") from error
            moved_pi = retained.cwd is None or canonical_cwd != Path(retained.cwd)
            cwd = str(canonical_cwd)
            create_params["cwd"] = cwd
        inherited = retained.args if retained is not None else ()
        if moved_pi:
            inherited = tuple(arg for arg in inherited if arg != "--approve")
        args = list(params.get("args", inherited))
        if params.get("approve") is True and "--approve" not in args:
            args.append("--approve")
        if session_ref is None and retained is not None:
            session_ref = retained.session_ref
        launch: JsonObject = {
            "provider": harness,
            "name": name,
            "headless": headless,
            "args": args,
            "cwd": str(cwd),
            "ignoreStoredHarnessArgs": (
                params.get("ignoreStoredHarnessArgs") is True
            ),
        }
        if command:
            launch["command"] = command
        if requested_provider is not None and harness != "jev":
            launch["modelProvider"] = requested_provider
        if requested_model is not None and harness != "jev":
            launch["model"] = requested_model
        if selected.model_binding is not None:
            launch.update(modelBinding=dict(selected.model_binding), model=selected.model,
                          modelProvider=selected.model_provider)
        if requested_member is not None:
            launch["member"] = requested_member
        for key in ("effort", "nickname"):
            if key in params:
                launch[key] = params[key]
        if session_ref is not None:
            launch["sessionRef"] = session_ref
        return start_member(self, agent, launch, create_params,
                            replace(selected, cwd=str(cwd), args=tuple(args), session_ref=session_ref),
                            retained=retained, exclude_stored_pi_approval=moved_pi)


__all__ = ["_AgentStartMixin"]
