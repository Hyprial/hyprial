#!/usr/bin/env python3
"""Publish a validated Actions artifact directory to the GitHub track Release.

The five verified wheel objects are staged before switching the SHA256SUMS
pointer. Return 2 for unavailable inputs, 4 if the pointer needs recovery,
and 1 for an invalid artifact set or publication failure.

For the first stable release after the distribution rename, GitHub Release
417392422 asset 722675407 supplies the exact previous SHA256SUMS digest.
Only a stable backup may use those old names during pointer recovery.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from scripts.ci.publish_wheels import TRACKS, require_current_track, wheel_objects
    from scripts.ci.github_publish_policy.netretry import (
        NETWORK_RETRY_ATTEMPTS,
        NETWORK_RETRY_BACKOFF,
        _backoff_for,
    )
except ModuleNotFoundError:  # direct ``python scripts/ci/...`` execution
    from publish_wheels import TRACKS, require_current_track, wheel_objects
    from github_publish_policy.netretry import (  # type: ignore[no-redef]
        NETWORK_RETRY_ATTEMPTS,
        NETWORK_RETRY_BACKOFF,
        _backoff_for,
    )

PLATFORM_TAGS = (
    "macosx_13_0_arm64",
    "macosx_13_0_x86_64",
    "manylinux_2_17_x86_64.manylinux2014_x86_64",
    "manylinux_2_17_aarch64.manylinux2014_aarch64",
    "win_amd64",
)
SUPPORTED_ABIS = ("py3-none", "cp312-abi3")
PREVIOUS_STABLE_MANIFEST_SHA256 = "33a12598f5a6043aa2e9104ac7cbc63a912f77330398efd96a499469ed588e61"


class WheelSetError(ValueError):
    """The candidate is not the complete five-platform release set."""


def asset_plan(names: list[str], version: str) -> tuple[str, ...]:
    """Return the exact release assets, refusing incomplete or extra wheels."""
    actual = set(names)
    matching_abis = [
        abi for abi in SUPPORTED_ABIS
        if actual == {f"mobe-{version}-{abi}-{platform}.whl" for platform in PLATFORM_TAGS}
    ]
    if len(names) != len(PLATFORM_TAGS) or len(matching_abis) != 1:
        missing_platforms = [
            platform for platform in PLATFORM_TAGS
            if not any(f"mobe-{version}-{abi}-{platform}.whl" in actual for abi in SUPPORTED_ABIS)
        ]
        raise WheelSetError(
            "candidate must contain exactly five platform wheels with one supported ABI; "
            f"missing platforms={missing_platforms!r}, got={sorted(actual)!r}"
        )
    return (*sorted(actual), "SHA256SUMS")


def _http(url: str, *, method: str = "GET", data: bytes | None = None,
          headers: dict[str, str] | None = None) -> tuple[int, bytes, dict[str, str]]:
    req = urllib.request.Request(url, method=method, data=data)
    for key, value in (headers or {}).items():
        if key.lower() == "authorization":
            req.add_unredirected_header(key, value)
        else:
            req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:  # the server answered, with a status
        return exc.code, exc.read(), dict(exc.headers or {})
    except (urllib.error.URLError, OSError):
        # The server did not answer at all. That is "I could not look", not
        # "it is gone": returning a status the caller would read as a failure
        # would report a network problem as a missing artefact, and the two have
        # different next actions. Status 0 means exactly "no answer".
        return 0, b"no answer", {}


def _release(repo: str, tag: str, token: str, *, dry_run: bool) -> dict[str, object]:
    api = f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(tag)}"
    status, body, _ = _http(api, headers={"Authorization": f"Bearer {token}",
                                                    "Accept": "application/vnd.github+json"})
    if status == 0:
        print(f"NOT EVALUABLE: the GitHub API did not answer: {body.decode('utf-8', 'replace')}",
              file=sys.stderr)
        raise SystemExit(2)
    if status == 200:
        return json.loads(body)
    if status != 404:
        print(f"FAIL: reading the release for {tag} returned {status}", file=sys.stderr)
        raise SystemExit(1)
    if dry_run:
        print(f"DRY RUN: release for {tag} does not exist yet; it would be created")
        return {"id": 0, "upload_url": "dry-run", "tag_name": tag}
    create = "https://api.github.com/repos/" + repo + "/releases"
    payload = json.dumps({"tag_name": tag, "name": tag, "draft": False, "prerelease": tag == "nightly"}).encode()
    status, body, _ = _http(create, method="POST", data=payload,
                            headers={"Authorization": f"Bearer {token}",
                                     "Accept": "application/vnd.github+json",
                                     "Content-Type": "application/json"})
    if status not in (200, 201):
        print(f"FAIL: creating the release for {tag} returned {status}", file=sys.stderr)
        raise SystemExit(1)
    return json.loads(body)


def _upload(upload_url: str, token: str, data: bytes, name: str, *, dry_run: bool) -> dict[str, object] | None:
    if dry_run:
        print(f"DRY RUN: would upload {name}")
        return {"id": -1, "name": name, "url": "dry-run"}
    base = upload_url.split("{", 1)[0]
    url = f"{base}?name={urllib.parse.quote(name)}&label={urllib.parse.quote(name)}"
    status, body, _ = _http(
        url, method="POST", data=data,
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/octet-stream",
                 "Content-Length": str(len(data))},
    )
    if status in (200, 201):
        asset = json.loads(body)
        if asset.get("name") == name:
            return asset
        print(f"FAIL: GitHub did not preserve asset name {name}", file=sys.stderr)
        return None
    print(f"FAIL: uploading {name} returned {status}", file=sys.stderr)
    return None


def _asset_bytes(asset: dict[str, object], token: str) -> bytes | None:
    status, body, _ = _http(
        str(asset.get("url") or ""),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/octet-stream"},
    )
    if status == 200:
        return body
    print(f"FAIL: reading existing asset {asset.get('name')} returned {status}", file=sys.stderr)
    return None


def _rename_asset(repo: str, asset_id: int, name: str, token: str, *, dry_run: bool) -> bool:
    if dry_run:
        print(f"DRY RUN: would rename asset {asset_id} to {name}")
        return True
    url = f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}"
    payload = json.dumps({"name": name, "label": name}).encode()
    status, body, _ = _http(
        url, method="PATCH", data=payload,
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
    )
    if status == 200:
        return True
    print(f"FAIL: renaming asset {asset_id} to {name} returned {status}", file=sys.stderr)
    return False


def _delete_asset(repo: str, asset_id: int, token: str, *, dry_run: bool) -> bool:
    if dry_run:
        print(f"DRY RUN: would delete asset {asset_id}")
        return True
    url = f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}"
    status, body, _ = _http(
        url, method="DELETE",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    if status == 204:
        return True
    print(f"FAIL: deleting asset {asset_id} returned {status}", file=sys.stderr)
    return False


def _rename_with_retry(
    repo: str,
    asset: dict[str, object],
    name: str,
    token: str,
    *,
    dry_run: bool,
    rename=_rename_asset,
    sleep=time.sleep,
) -> bool:
    """Rename one asset with the shared three-attempt, 10s/30s policy."""

    for attempt in range(1, NETWORK_RETRY_ATTEMPTS + 1):
        if rename(repo, int(asset["id"]), name, token, dry_run=dry_run):
            asset["name"] = name
            return True
        if attempt < NETWORK_RETRY_ATTEMPTS:
            wait = _backoff_for(attempt, NETWORK_RETRY_BACKOFF)
            print(
                f"rename asset {asset['id']} to {name}: attempt "
                f"{attempt}/{NETWORK_RETRY_ATTEMPTS} failed; retrying in {wait:g}s",
                file=sys.stderr,
            )
            sleep(wait)
    return False


def _manifest_is_complete(
    manifest: dict[str, object],
    assets: list[dict[str, object]],
    token: str,
    *,
    track: str | None = None,
    asset_bytes=_asset_bytes,
) -> bool:
    body = asset_bytes(manifest, token)
    if body is None:
        return False
    previous_stable = (
        track == "stable"
        and isinstance(manifest.get("id"), int)
        and manifest.get("name") == f"SHA256SUMS.previous-{manifest['id']}"
        and hashlib.sha256(body).hexdigest() == PREVIOUS_STABLE_MANIFEST_SHA256
    )
    lines = body.decode("utf-8", "replace").splitlines()
    entries: list[tuple[str, str]] = []
    for line in lines:
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.+!-]+\.whl)", line)
        if match is None or (not previous_stable and not match.group(2).startswith("mobe-")):
            return False
        entries.append((match.group(1), match.group(2)))
    names = [name for _digest, name in entries]
    if len(entries) != 5 or len(set(names)) != 5:
        return False
    if any(sum(name.endswith(f"-{tag}.whl") for name in names) != 1 for tag in PLATFORM_TAGS):
        return False
    by_name = {str(asset.get("name")): asset for asset in assets}
    for digest, name in entries:
        wheel = by_name.get(name)
        if wheel is None:
            return False
        wheel_body = asset_bytes(wheel, token)
        if wheel_body is None or hashlib.sha256(wheel_body).hexdigest() != digest:
            return False
    return True


def _repair_missing_manifest(
    assets: list[dict[str, object]],
    repo: str,
    token: str,
    *,
    dry_run: bool,
    repair_command: str,
    track: str | None = None,
    asset_bytes=_asset_bytes,
    rename=_rename_asset,
    sleep=time.sleep,
) -> bool:
    """Restore the newest verified manifest when the canonical name is absent."""

    if any(asset.get("name") == "SHA256SUMS" for asset in assets):
        return True
    candidates = [
        asset for asset in assets
        if str(asset.get("name", "")).startswith("SHA256SUMS.previous-")
        or str(asset.get("name", "")).startswith("SHA256SUMS.")
    ]
    if not candidates:
        return True  # first publication: there is no pointer to repair
    complete = [
        asset for asset in candidates
        if _manifest_is_complete(asset, assets, token, track=track, asset_bytes=asset_bytes)
    ]
    if not complete:
        print(
            "CANONICAL SHA256SUMS IS MISSING and no staged/backup manifest is "
            f"complete; repair command: {repair_command}",
            file=sys.stderr,
        )
        return False
    newest = max(complete, key=lambda asset: int(asset.get("id", 0)))
    if not _rename_with_retry(
        repo, newest, "SHA256SUMS", token, dry_run=dry_run,
        rename=rename, sleep=sleep,
    ):
        print(
            "CANONICAL SHA256SUMS IS MISSING; automatic repair failed for "
            f"asset {newest['name']} ({newest['id']}); repair command: {repair_command}",
            file=sys.stderr,
        )
        return False
    print(f"self-repair: restored SHA256SUMS from verified asset {newest['id']}")
    return True


def _missing_manifest_error(backup: str, repair_command: str) -> None:
    print(
        "CANONICAL SHA256SUMS IS MISSING after pointer switch and rollback retries; "
        f"backup asset: {backup}; repair command: {repair_command}",
        file=sys.stderr,
    )


def _swap_manifest_pointer(
    repo: str,
    old: dict[str, object] | None,
    staged: dict[str, object],
    token: str,
    *,
    tag: str = "",
    dry_run: bool,
    repair_command: str,
    rename=_rename_asset,
    release=_release,
    sleep=time.sleep,
) -> int:
    """Perform the two renames, rolling the old pointer back on failure."""

    backup_name = ""
    if old is not None:
        backup_name = f"SHA256SUMS.previous-{old['id']}"
        if not _rename_with_retry(
            repo, old, backup_name, token, dry_run=dry_run,
            rename=rename, sleep=sleep,
        ):
            # A PATCH can apply even when every response is lost. Re-read the
            # release before deciding whether the canonical pointer is safe.
            refreshed = release(repo, tag, token, dry_run=dry_run)
            fresh_assets = [
                item for item in refreshed.get("assets", [])
                if isinstance(item, dict)
            ]
            if any(item.get("name") == "SHA256SUMS" for item in fresh_assets):
                print(
                    "FAIL: could not move the old SHA256SUMS to its backup name; "
                    "the canonical manifest remains selected",
                    file=sys.stderr,
                )
                return 1
            remote_old = next(
                (item for item in fresh_assets if item.get("id") == old.get("id")),
                None,
            )
            if remote_old is not None and _rename_with_retry(
                repo, remote_old, "SHA256SUMS", token, dry_run=dry_run,
                rename=rename, sleep=sleep,
            ):
                print(
                    "FAIL: moving the old manifest had an ambiguous response; "
                    "previous complete manifest was restored",
                    file=sys.stderr,
                )
                return 1
            _missing_manifest_error(backup_name, repair_command)
            return 4
    if _rename_with_retry(
        repo, staged, "SHA256SUMS", token, dry_run=dry_run,
        rename=rename, sleep=sleep,
    ):
        return 0
    if old is not None and _rename_with_retry(
        repo, old, "SHA256SUMS", token, dry_run=dry_run,
        rename=rename, sleep=sleep,
    ):
        print(
            "FAIL: manifest pointer switch failed; previous complete manifest was restored",
            file=sys.stderr,
        )
        return 1
    backup = backup_name or str(staged.get("name"))
    _missing_manifest_error(backup, repair_command)
    return 4


def remove_obsolete(repo: str, token: str, assets: list, selected: set[str]) -> bool:
    success = True
    for item in assets:
        name = str(item["name"])
        obsolete_manifest = re.fullmatch(r"SHA256SUMS\.(?:previous-[0-9]+|[0-9][A-Za-z0-9.+_!-]*)", name)
        if obsolete_manifest or (name.endswith(".whl") and name not in selected):
            if not _delete_asset(repo, int(item["id"]), token, dry_run=False):
                success = False
    return success


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True, choices=sorted(TRACKS))
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--github-repo", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    if not token and not args.dry_run:
        print("NOT EVALUABLE: missing GH_TOKEN", file=sys.stderr)
        return 2
    try:
        objects = wheel_objects(args.directory, args.tag, args.source_sha)
        wheels = {Path(obj.key).name: obj.body for obj in objects[:-1]}
        names = list(wheels)
        asset_plan(names, args.version)
        desired_sums = objects[-1].body
        if args.dry_run:
            print(f"DRY RUN: verified {len(wheels)} wheels and SHA256SUMS for {args.tag}")
            return 0
        require_current_track(args.tag, args.source_sha)
    except (RuntimeError, WheelSetError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1

    repair_command = shlex.join([
        "uv", "run", "--no-project", "--python", "3.12", "python", "scripts/ci/attach_wheel_assets.py",
        "--tag", args.tag, "--version", args.version, "--source-sha", args.source_sha,
        "--directory", str(args.directory), "--github-repo", args.github_repo,
    ])
    release = _release(args.github_repo, args.tag, token, dry_run=args.dry_run)
    assets = [item for item in release.get("assets", []) if isinstance(item, dict)]
    by_name = {str(item.get("name")): item for item in assets}
    if len(by_name) != len(assets):
        print("FAIL: release contains duplicate asset names; refusing mutation", file=sys.stderr)
        return 1
    if not _repair_missing_manifest(
        assets, args.github_repo, token, dry_run=args.dry_run,
        repair_command=repair_command, track=args.tag,
    ):
        return 4
    by_name = {str(item.get("name")): item for item in assets}
    upload_url = str(release.get("upload_url") or "")
    if not upload_url:
        print("FAIL: the release has no upload_url", file=sys.stderr)
        return 1

    created: list[dict[str, object]] = []
    for name, wheel_body in wheels.items():
        digest = hashlib.sha256(wheel_body).hexdigest()
        existing = by_name.get(name)
        if existing is not None:
            body = _asset_bytes(existing, token)
            if body is None or hashlib.sha256(body).hexdigest() != digest:
                print(f"FAIL: existing candidate asset {name} has unexpected bytes; previous manifest unchanged", file=sys.stderr)
                return 1
            continue
        asset = _upload(upload_url, token, wheel_body, name, dry_run=args.dry_run)
        if asset is None:
            for made in created:
                _delete_asset(args.github_repo, int(made["id"]), token, dry_run=args.dry_run)
            print("FAIL: candidate wheel staging failed; previous complete manifest remains selected", file=sys.stderr)
            return 1
        uploaded_body = None if args.dry_run else _asset_bytes(asset, token)
        if not args.dry_run and (
            uploaded_body is None or hashlib.sha256(uploaded_body).hexdigest() != digest
        ):
            print(
                f"FAIL: uploaded candidate asset {name} did not verify; "
                "previous manifest unchanged",
                file=sys.stderr,
            )
            return 1
        created.append(asset)

    try:
        require_current_track(args.tag, args.source_sha)
    except RuntimeError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    old = by_name.get("SHA256SUMS")
    old_body = _asset_bytes(old, token) if old is not None else None
    if old is not None and old_body is None:
        print("NOT EVALUABLE: existing SHA256SUMS could not be read; refusing mutation", file=sys.stderr)
        return 2
    if old_body == desired_sums:
        if not remove_obsolete(args.github_repo, token, assets, set(names)):
            print("FAIL: complete set is selected, but obsolete assets could not all be removed", file=sys.stderr)
            return 1
        print(f"attached complete 6/6 asset set to {args.tag} (already selected)")
        return 0

    stage_name = f"SHA256SUMS.{args.version}"
    staged = by_name.get(stage_name)
    if staged is not None:
        if _asset_bytes(staged, token) != desired_sums:
            print(f"FAIL: stale staging manifest {stage_name} has unexpected bytes", file=sys.stderr)
            return 1
    else:
        staged = _upload(upload_url, token, desired_sums, stage_name, dry_run=args.dry_run)
        if staged is None:
            print("FAIL: staging manifest upload failed; previous complete manifest remains selected", file=sys.stderr)
            return 1
        if not args.dry_run and _asset_bytes(staged, token) != desired_sums:
            print(
                "FAIL: uploaded staging manifest did not verify; previous complete "
                "manifest remains selected",
                file=sys.stderr,
            )
            return 1

    # GitHub has no atomic multi-asset transaction. Move the old pointer aside,
    # then promote the verified staged manifest. Every rename, including the
    # rollback, uses the shared bounded network retry policy.
    try:
        require_current_track(args.tag, args.source_sha)
    except RuntimeError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    swap_rc = _swap_manifest_pointer(
        args.github_repo, old, staged, token, tag=args.tag,
        dry_run=args.dry_run, repair_command=repair_command,
    )
    if swap_rc != 0:
        return swap_rc

    published = _release(args.github_repo, args.tag, token, dry_run=False)
    canonical = [item for item in published.get("assets", []) if item.get("name") == "SHA256SUMS"]
    if len(canonical) != 1 or _asset_bytes(canonical[0], token) != desired_sums:
        print("FAIL: canonical manifest read-back failed after swap", file=sys.stderr)
        return 1

    if not remove_obsolete(args.github_repo, token, published["assets"], set(names)):
        print("FAIL: new complete set is selected, but old complete assets could not all be removed", file=sys.stderr)
        return 1
    print(f"attached complete 6/6 asset set to {args.tag}; manifest swapped last")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
