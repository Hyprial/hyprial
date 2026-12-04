"""Local model execution through the user's independently managed gateway."""

import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mobe.core.runtime.ports import ModelExecution, ModelProviderError
from mobe.kernel import (
    PrivateAccessUnsupported,
    ProcessFileLock,
    secure_private_directory,
    user_service_manager,
)

from .gateway import Gateway, discover


def command(*args: str, input_value: bytes = b"") -> bytes:
    try:
        result = subprocess.run(
            ["magpie", *args],
            input=input_value,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            env={**os.environ, "NO_COLOR": "1"},
        )
    except FileNotFoundError:
        raise ModelProviderError("service_missing") from None
    except (OSError, subprocess.TimeoutExpired):
        raise ModelProviderError("service_unavailable") from None
    if result.returncode != 0:
        raise ModelProviderError("service_unavailable")
    return result.stdout


@contextmanager
def locked(directory: Path, name: str) -> Iterator[None]:
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        secure_private_directory(directory)
        with ProcessFileLock(directory / name) as lock:
            lock.acquire(timeout=30)
            yield
    except (OSError, PrivateAccessUnsupported):
        raise ModelProviderError("private_state_unavailable") from None


def _catalog() -> tuple[Gateway, tuple[str, ...]]:
    if user_service_manager() is None:
        raise ModelProviderError("service_manager_unavailable")
    gateway = discover()
    return gateway, gateway.catalog()


def _online() -> tuple[Gateway, tuple[str, ...]] | None:
    try:
        return _catalog()
    except ModelProviderError as error:
        if error.reason != "gateway_offline":
            raise
        return None


class MagpieProvider:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def list_models(self) -> tuple[str, ...]:
        return _catalog()[1]

    def ready(self) -> tuple[Gateway, tuple[str, ...]]:
        ready = _online()
        if ready is not None:
            return ready
        with locked(self.directory, "service.lock"):
            ready = _online()
            if ready is not None:
                return ready
            status = command("daemon", "status").splitlines()
            first = status[0] if status else b""
            if b"the magpie service isn't installed" in first:
                command("daemon", "install", "--no-web")
            elif b"the magpie service is not running" in first:
                command("daemon", "start")
            elif b"the magpie service is running" not in first:
                raise ModelProviderError("service_unavailable")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                ready = _online()
                if ready is not None:
                    return ready
                time.sleep(0.1)
            raise ModelProviderError("gateway_offline")

    def prepare_model(self, model_id: str) -> ModelExecution:
        gateway, models = self.ready()
        if model_id not in models:
            raise ModelProviderError("model_not_found")
        return ModelExecution(model_id=model_id, gateway_url=gateway.url)
