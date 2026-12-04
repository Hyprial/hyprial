"""Check the immutable dev candidate and advance the formal refs in one Git transaction."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

from check_release_changelog import section_spans
from release_tracks import TrackError, Tracks


def prepare(tag: str, sha: str, *, create: bool, notes: Path | None, resume: bool = False) -> None:
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2,3}", tag):
        raise TrackError("expected v followed by a stable release version")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise TrackError("expected the complete candidate commit SHA")
    tracks = Tracks()
    tracks.network("fetch", "--no-tags", "origin", "+refs/heads/dev:refs/remotes/origin/dev")
    if tracks.git("rev-parse", f"{sha}^{{commit}}") != sha or not tracks.ancestor(sha, "origin/dev"):
        raise TrackError("candidate is outside dev history")
    if tracks.git("show", f"{sha}:VERSION") != tag[1:]:
        raise TrackError("candidate VERSION differs from tag")
    changelog = tracks.git("show", f"{sha}:CHANGELOG.md")
    matches = [(start, end) for version, start, end in section_spans(changelog + "\n") if version == tag[1:]]
    if len(matches) != 1:
        raise TrackError("expected one candidate CHANGELOG section")
    start, end = matches[0]
    lines = changelog.splitlines()[start - 1:end - 1]
    if not any(line.strip() and not line.lstrip().startswith(("#", "<!--")) for line in lines[1:]):
        raise TrackError("empty candidate CHANGELOG section")
    version_object, version_commit = tracks.tag(tag)
    previous, stable = tracks.tag("stable")
    nightly_object, nightly = tracks.tag("nightly")
    if version_object:
        if resume and create and version_commit == stable == sha and nightly and tracks.ancestor(sha, nightly):
            print(f"Verified completed atomic tag transaction for {tag} at {sha}")
            return
        raise TrackError(f"immutable tag already exists: {tag}")
    if stable and not tracks.ancestor(stable, sha):
        raise TrackError("refusing backwards or divergent stable move")
    refs = {tag: "", "stable": previous}
    if not nightly or not tracks.ancestor(sha, nightly):
        refs["nightly"] = nightly_object
    if notes:
        notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"candidate {sha} -> {', '.join(refs)}")
    if create:
        leases = [f"--force-with-lease=refs/tags/{name}:{old}" for name, old in refs.items()]
        specs = [f"{sha}:refs/tags/{name}" for name in refs]
        tracks.git("push", "--atomic", *leases, "origin", *specs)
        for name in refs:
            if tracks.tag(name)[1] != sha:
                raise TrackError(f"remote ref verification failed: {name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("sha")
    parser.add_argument("--create", action="store_true")
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--resume", action="store_true", help="Reconcile a previous successful push on a job retry")
    args = parser.parse_args()
    try:
        prepare(args.tag, args.sha, create=args.create, notes=args.notes, resume=args.resume)
    except TrackError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
