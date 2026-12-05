"""Bind the PyPI upload to the wheel bytes of a published stable GitHub Release."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.request import Request, urlopen

from r2_upload import Object, verify_public
from release_tracks import Tracks
from verify_tailcat_wheels import verify_set


def require_pypi_approval() -> None:
    """Check the public protection rule and this workflow run's deployment review."""
    base = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}"

    def read(path):
        request = Request(f"{base}/{path}", headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "mobe-release-verify/1",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    environment = read("environments/pypi")
    if environment["name"].lower() != "pypi" or not any(
        reviewer["type"] in {"User", "Team"} and reviewer["reviewer"]["id"]
        for rule in environment["protection_rules"] if rule["type"] == "required_reviewers"
        for reviewer in rule["reviewers"]
    ):
        raise ValueError("pypi must have a required reviewer before publication")

    reviews = read(f"actions/runs/{os.environ['GITHUB_RUN_ID']}/approvals")
    if not any(
        target["id"] == environment["id"] and target["name"].lower() == "pypi"
        for review in reviews if review["state"] == "approved"
        for target in review["environments"]
    ):
        raise ValueError("this workflow run has no approved deployment review for pypi")


def verify_manifest(manifest: Path, wheels: list[Path]) -> None:
    expected = {}
    for wheel in wheels:
        with wheel.open("rb") as stream:
            expected[wheel.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    remaining = expected.copy()
    for line in manifest.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([\w.+-]+\.whl)", line, re.ASCII)
        if not match or remaining.pop(match[2], None) != match[1]:
            raise ValueError("unexpected file, duplicate, or digest mismatch in SHA256SUMS")
    if remaining:
        raise ValueError("incomplete SHA256SUMS")


def resolve(tag: str) -> str:
    if not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){2,}", tag):
        raise ValueError("expected a stable release tag")
    tracks = Tracks()
    sha = tracks.tag(tag)[1]
    if not sha or tracks.tag("stable")[1] != sha or not tracks.ancestor(sha, "origin/dev"):
        raise ValueError(f"{tag} must select the published stable commit in dev history")
    if tracks.git("show", f"{sha}:VERSION") != tag[1:]:
        raise ValueError("tag differs from candidate VERSION")
    return sha


def verify_release(tag: str, directory: Path, download: bool) -> str:
    sha = resolve(tag)
    if download:
        repo = os.environ["GITHUB_REPOSITORY"]
        release = json.loads(subprocess.check_output([
            "gh", "release", "view", "stable", "--repo", repo, "--json", "tagName,isDraft,isPrerelease,assets",
        ]))
        names = [asset["name"] for asset in release["assets"]]
        if release["tagName"] != "stable" or release["isDraft"] or release["isPrerelease"]:
            raise ValueError("stable Release must be public and final")
        if names.count("SHA256SUMS") != 1 or len(names) != 6 or sum(n.endswith(".whl") for n in names) != 5:
            raise ValueError("expected exactly five wheels and SHA256SUMS on stable")
        directory.mkdir(parents=True, exist_ok=False)
        subprocess.run(["gh", "release", "download", "stable", "--repo", repo, "--dir", str(directory)], check=True)
    wheels = verify_set(directory, tag[1:], sha, track="stable")
    if {p.name for p in directory.iterdir()} != {"SHA256SUMS", *(w.name for w in wheels)}:
        raise ValueError("unexpected file in stable distribution")
    verify_manifest(directory / "SHA256SUMS", wheels)
    if resolve(tag) != sha:
        raise ValueError("stable moved during verification")
    print(f"Verified {tag} from {sha}")
    print((directory / "SHA256SUMS").read_text(encoding="ascii"), end="")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as stream:
            print(f"sha={sha}", file=stream)
    return sha


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--require-approval", action="store_true")
    args = parser.parse_args(argv)
    expected = verify_release(args.tag, args.directory, args.download)
    for asset in sorted(args.directory.iterdir()):
        verify_public(Object(f"wheel/stable/{asset.name}", asset.read_bytes(), "application/octet-stream"))
    if resolve(args.tag) != expected:
        raise ValueError("stable moved during R2 verification")
    if args.require_approval:
        require_pypi_approval()


if __name__ == "__main__":
    main()
