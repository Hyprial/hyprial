"""Validate candidate selection, staged workflow provenance and native wheel digests."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[2]
SHA = re.compile(r"[0-9a-f]{40}")
TRACKS = {"stable", "nightly", "internal"}


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def staged_attempt(run: dict, run_id: int, repo: str, track: str, sha: str) -> int:
    expected = {
        "id": run_id,
        "path": ".github/workflows/wheel-release.yml",
        "head_branch": "dev",
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "display_title": f"wheel-release {track} {sha} dry_run=true",
    }
    for key, value in expected.items():
        if run.get(key) != value:
            raise ValueError(f"staged run {run_id} has unexpected {key}")
    if (run.get("head_repository") or {}).get("full_name") != repo:
        raise ValueError("staged run belongs to another repository")
    attempt = run.get("run_attempt")
    if type(attempt) is not int or attempt < 1:
        raise ValueError("missing staged attempt")
    if not SHA.fullmatch(str(run.get("head_sha"))):
        raise ValueError("invalid staged workflow commit")
    return attempt


def admit(*, rehearsal_tag: str | None = None) -> None:
    dry = os.environ["DRY_RUN"] == "true"
    if rehearsal_tag is not None and not dry:
        raise ValueError("the PyPI candidate target requires dry_run=true")
    sha = os.environ["SOURCE_SHA"]
    track = os.environ["MOBE_RELEASE_TRACK"]
    if not SHA.fullmatch(sha) or track not in TRACKS:
        raise ValueError("expected a full candidate commit and a supported track")
    if git("rev-parse", f"{sha}^{{commit}}") != sha:
        raise ValueError("candidate must identify a commit")
    git("merge-base", "--is-ancestor", sha, os.environ["GITHUB_SHA"])
    base = git("show", f"{sha}:VERSION")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", base):
        raise ValueError("invalid candidate VERSION")
    version = base if track == "stable" else f"{base}+g{sha[:7]}"
    staged = os.environ["STAGED_RUN_ID"]
    if rehearsal_tag is not None:
        if track != "stable" or rehearsal_tag != f"v{base}":
            raise ValueError("the candidate tag must match the committed stable VERSION")
    elif dry and staged:
        raise ValueError("dry runs build a new candidate and take no staged_run_id")
    outputs = [f"version={version}", f"base_version={base}"]
    if rehearsal_tag is not None or not dry:
        if not re.fullmatch(r"[1-9][0-9]*", staged):
            raise ValueError("staged artifact selection requires the successful dry-run ID")
        repo = os.environ["GITHUB_REPOSITORY"]
        response = subprocess.check_output(["gh", "api", f"repos/{repo}/actions/runs/{staged}"])
        run = json.loads(response)
        attempt = staged_attempt(run, int(staged), repo, track, sha)
        git("merge-base", "--is-ancestor", sha, run["head_sha"])
        git("merge-base", "--is-ancestor", run["head_sha"], os.environ["GITHUB_SHA"])
        outputs.append(f"artifact=mobe-wheels-{track}-{sha}-{attempt}")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as target:
        print(*outputs, sep="\n", file=target)


def manifest(directory: Path, create: bool) -> None:
    sha = os.environ["SOURCE_SHA"]
    version = os.environ["MOBE_TAILCAT_WHEEL_VERSION"]
    verifier = runpy.run_path(str(ROOT / "scripts/ci/verify_tailcat_wheels.py"))
    native = runpy.run_path(str(ROOT / "src/mobe/cli/packaging/native_engine.py"))
    entries = []
    for target, (platform, tailcat, *_rest) in verifier["TARGETS"].items():
        name = f"mobe-{version}-cp312-abi3-{platform}.whl"
        path = directory / name
        with zipfile.ZipFile(path) as archive:
            release = json.loads(archive.read("mobe/_gui/release.json"))
            if release.get("sourceCommit") != sha:
                raise ValueError(f"{name}: sourceCommit differs from candidate")
            if target.startswith("linux/"):
                for member in ("mobe/_core/actors.abi3.so", tailcat):
                    needed, floor = native["elf_dependencies"](archive.read(member))
                    if any(lib.startswith("libpython") for lib in needed):
                        raise ValueError(f"{member} links libpython")
                    native["platform_tag_for_floor"](platform, floor, environ={})
                    print(f"{name}: {member}: GLIBC {floor}, NEEDED {needed}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        entries.append((name, digest))
    sums = directory / "SHA256SUMS"
    allowed = {name for name, _ in entries}
    if not create:
        allowed.add(sums.name)
    if {p.name for p in directory.iterdir()} != allowed:
        raise ValueError("wheel directory contains unexpected files")
    expected = "".join(f"{digest}  {name}\n" for name, digest in sorted(entries)).encode("ascii")
    if create:
        sums.write_bytes(expected)
    elif sums.read_bytes() != expected:
        raise ValueError("staged SHA256SUMS differs from wheel bytes")


if __name__ == "__main__":
    if sys.argv[1:] == ["admit"]:
        admit()
    elif sys.argv[1:] == ["admit-candidate"]:
        admit(rehearsal_tag=os.environ["TAG"])
    elif len(sys.argv) == 3 and sys.argv[1] in ("make-manifest", "check-manifest"):
        manifest(Path(sys.argv[2]), sys.argv[1] == "make-manifest")
    else:
        raise SystemExit("usage: wheel_release_run.py {admit,admit-candidate} | {make-manifest,check-manifest} DIR")
