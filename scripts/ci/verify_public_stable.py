"""Compare anonymous GitHub, R2 and PyPI stable downloads against the accepted wheel manifest."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote, urlsplit
from urllib.request import urlopen

from r2_upload import PUBLIC_BASE, public_request
from stable_release import resolve, verify_release


def read(url: str) -> bytes:
    with urlopen(public_request(url), timeout=90) as response:
        return response.read()


def digest(url: str) -> str:
    with urlopen(public_request(url), timeout=120) as response:
        return hashlib.file_digest(response, "sha256").hexdigest()


def verify(tag: str, directory: Path) -> None:
    sha = resolve(tag)
    verify_release(tag, directory, download=False)
    base = f"{PUBLIC_BASE}/wheel/stable"
    manifest = (directory / "SHA256SUMS").read_bytes()
    github = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/releases/download/stable"
    if read(f"{base}/SHA256SUMS") != manifest or read(f"{github}/SHA256SUMS") != manifest:
        raise ValueError("public stable manifests differ from the accepted bytes")
    entries = json.loads(read(f"https://pypi.org/pypi/mobe/{tag[1:]}/json"))["urls"]
    files = {row["filename"]: row for row in entries}
    if len(entries) != 5 or set(files) != {p.name for p in directory.glob("*.whl")}:
        raise ValueError("unexpected files on PyPI")
    for line in manifest.decode("ascii").splitlines():
        expected, name = line.split("  ")
        row = files[name]
        parts = urlsplit(row["url"])
        if (parts.scheme, parts.hostname) != ("https", "files.pythonhosted.org") or row["packagetype"] != "bdist_wheel":
            raise ValueError(f"unexpected distribution on PyPI: {name}")
        actual = [digest(f"{host}/{quote(name)}") for host in (github, base)]
        actual.extend([row["digests"]["sha256"], digest(row["url"])])
        if any(value != expected for value in actual):
            raise ValueError(f"digest mismatch: {name}")
        print(f"{expected}  {name}  GitHub/R2/PyPI PASS")
    if resolve(tag) != sha:
        raise ValueError("stable moved during public validation")


if __name__ == "__main__":
    verify(sys.argv[1], Path(sys.argv[2]))
