"""Exercise same-daemon creation with the pinned Magpie release in a disposable home."""

import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from mobe.core.edge.adapters.provider.magpie.interface import (
    MagpieAccounts,
    MagpieManagement,
    MagpieProvider,
)
from mobe.core.runtime.ports import ModelProviderError


VERSION = "0.1.5692"


def exercise(directory: Path, binary: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    for name in ("bin", "run"):
        (directory / name).mkdir(mode=0o700)
    command = directory / "bin/magpie"
    command.symlink_to(binary)
    os.environ.clear()
    os.environ.update(
        HOME=str(directory),
        PATH=str(command.parent),
        XDG_CONFIG_HOME=str(directory / "config"),
        XDG_DATA_HOME=str(directory / "data"),
        XDG_CACHE_HOME=str(directory / "cache"),
        XDG_STATE_HOME=str(directory / "state"),
        XDG_RUNTIME_DIR=str(directory / "run"),
        MAGPIE_ADDR=f"127.0.0.1:{port}",
        MAGPIE_NO_ACCOUNTS="1",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        NO_PROXY="127.0.0.1,localhost,::1",
    )
    version = subprocess.check_output([command, "--version"], text=True).strip()
    if version != f"magpie {VERSION}":
        raise RuntimeError(f"Expected magpie {VERSION}, found {version}")
    proc = subprocess.Popen(
        [command, "serve"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        provider = MagpieProvider(directory / "private")
        for _ in range(100):
            try:
                provider.list_models()
                break
            except ModelProviderError:
                if proc.poll() is not None:
                    raise RuntimeError("Isolated gateway exited") from None
                time.sleep(0.1)
        else:
            raise RuntimeError("Isolated gateway did not become ready")
        accounts = MagpieAccounts(MagpieManagement(provider))
        assert not accounts.list_accounts("deepseek")["providers"]
        barrier = Barrier(2)

        def create(key):
            barrier.wait(timeout=5)
            try:
                return accounts.import_key("deepseek", key, new=True)["state"]
            except ModelProviderError as exc:
                return exc.reason

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(create, ("synthetic-first", "synthetic-second")))
        assert sorted(results) == ["already_configured", "ready"], results
        rows = accounts.list_accounts()["providers"]
        assert [
            r["provider"] for r in rows if r["provider"].startswith("deepseek")
        ] == ["deepseek"]
        assert len(accounts.list_accounts("deepseek")["providers"][0]["keys"]) == 1
        assert accounts.import_key("deepseek", "synthetic-third")["state"] == "ready"
        assert len(accounts.list_accounts("deepseek")["providers"][0]["keys"]) == 2
        print(
            f"PASS Magpie {VERSION}: one create, one conflict, one provider, two keys after import"
        )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    executable = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="mobe-magpie-") as home:
        exercise(Path(home), executable)
