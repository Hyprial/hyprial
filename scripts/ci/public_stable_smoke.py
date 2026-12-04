"""Install and exercise the staged wheel or both public distribution paths on one native host."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen

from r2_upload import PUBLIC_BASE, public_request


def check_install(root: Path, version: str, wheel: Path | None, channel: str) -> None:
    config = root / "config"
    bindir = root / "bin"
    env = dict(os.environ, MOBE_HOME=str(root / "home"), XDG_CONFIG_HOME=str(config),
               UV_TOOL_DIR=str(root / "tools"), UV_TOOL_BIN_DIR=str(bindir),
               UV_CACHE_DIR=str(root / "cache"), UV_NO_CONFIG="1", MOBE_TRACK="stable")
    env.pop("MOBE_DL_BASE", None)
    windows = os.name == "nt"
    if channel == "r2":
        script = "install.ps1" if windows else "install.sh"
        with urlopen(public_request(f"{PUBLIC_BASE}/{script}"), timeout=60) as response:
            data = response.read()
        with urlopen(public_request(f"{PUBLIC_BASE}/{script}.sha256"), timeout=60) as response:
            checksum = response.read().decode("ascii").strip()
        if checksum != f"{hashlib.sha256(data).hexdigest()}  {script}":
            raise ValueError("public installer checksum mismatch")
        local = root / script
        local.write_bytes(data)
        command = ["pwsh", "-NoProfile", "-File", str(local)] if windows else ["sh", str(local)]
    else:
        requirement = str(wheel) if wheel else f"mobe=={version}"
        command = ["uv", "tool", "install", "--python", "3.12", "--default-index",
                   "https://pypi.org/simple", requirement]
    subprocess.run(command, check=True, env=env, cwd=root)
    exe = str(bindir / ("mobe.exe" if windows else "mobe"))
    info = json.loads(subprocess.check_output([exe, "version", "--json"], env=env, cwd=root))
    if info.get("ok") is not True or info.get("packageVersion") != version:
        raise ValueError(f"{channel}: unexpected installed version")
    receipt = config / "mobe" / "install.json"
    if channel == "pypi":
        if receipt.exists():
            raise ValueError("unexpected installer receipt in PyPI installation")
        for subcommand in (["daemon", "upgrade"], ["daemon", "upgrade", "run"]):
            result = json.loads(subprocess.check_output([exe, *subcommand, "--json"], env=env, cwd=root))
            if (result.get("ok") is not True or result.get("skipped") is not True
                    or result.get("upgraded") is not False or result.get("skipReason") != "uv tool upgrade mobe"):
                raise ValueError(f"unexpected package index upgrade response from {' '.join(subcommand)}")
    elif channel == "r2":
        install = json.loads(receipt.read_text(encoding="utf-8-sig"))["install"]
        if (install["installed_version"], install["track"], install["digest_verification"]) != (version, "stable", "pass"):
            raise ValueError("public installer receipt disagrees with release")
    print(f"PASS {channel} {info['packageVersion']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    for source in (["wheel"] if args.wheel else ["r2", "pypi"]):
        with tempfile.TemporaryDirectory() as tmp:
            check_install(Path(tmp), args.version, args.wheel.resolve() if args.wheel else None, source)
