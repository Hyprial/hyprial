"""Generate or verify the exact pre-relocation sources of shared-root files.

Decision record: ``core_layout.json`` lands ``biz/impl``, ``daemon/impl``,
``identity/impl`` and ``shell/impl`` on the one ``core/app`` root, so prefix
rules alone cannot attribute an undeclared file there. This entry uses the
frozen pre/post-relocation Git objects instead of rename similarity (empty or
near-empty ``__init__`` files get arbitrarily paired by ``git log -M``).

Trust anchor: ``ANCHOR_COMMIT`` and ``ANCHOR_LAYOUT_BLOB`` below are the only
trusted inputs, pinned in this reviewed script. They are never read from
``shared_root_sources.json`` (the file under verification); the JSON's
``source`` block is generated output, not an input. Generation reads the
layout blob, the tracked file set and the rename history exclusively from the
anchor commit's Git tree and its ancestors, so the current HEAD, index and
worktree (including later real dev commits and uncommitted files) cannot
change the result, and moving the anchor is a small reviewed diff in this
file. Any missing object (shallow clone, truncated history) aborts loudly:
the check never passes without the full anchor history, so CI checkouts must
use full depth.

Algorithm: for every anchor-tree file whose maximal landing candidates are
ambiguous it walks the path chain back to the commit that first lands the
file under ``src/mobe/core/``, enumerates every pre-image candidate whose
longest-prefix ``core_layout.json`` mapping produces that exact first landing
(the scanner's three pinned file overrides compose this relocation with the
later regroup, so generation validates against the raw mapping), and checks
the candidates against the parent commit's tree. A single existing candidate
is the exact old identity; zero candidates prove a restructure-created file
(package ``__init__`` verified one by one, other new modules only summarized,
never exempted); multiple candidates fail loudly. The JSON is the read-only
evidence consumed by the resident scanner; ``check`` regenerates it from the
anchored Git objects and compares exact bytes. It also verifies the deployed
layout against the anchor because the resident scanner uses that layout.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).with_name("shared_root_sources.json")
ANCHOR_COMMIT = "3954e5c1562a15d2bf4168791089dd04463c1648"
ANCHOR_LAYOUT_BLOB = "e84a5a7bb0ada0b4ee474aa27bbf4f15801411f1"
LAYOUT_TREE_PATH = "scripts/rename/core_layout.json"
PREFIX = "src/mobe/"
CORE = "src/mobe/core/"


def _git(*args: str) -> str:
    result = subprocess.run(["git", "--no-replace-objects", *args], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(
            f"error: git {' '.join(args)} failed: {result.stderr.strip()}\n"
            f"the pinned anchor {ANCHOR_COMMIT} and its full history are required"
        )
    return result.stdout


def _pairs() -> list[tuple[str, str]]:
    blob = _git("rev-parse", f"{ANCHOR_COMMIT}:{LAYOUT_TREE_PATH}").strip()
    if blob != ANCHOR_LAYOUT_BLOB:
        raise SystemExit(f"error: anchor layout blob mismatch: {blob} != {ANCHOR_LAYOUT_BLOB}")
    raw = json.loads(_git("show", f"{ANCHOR_COMMIT}:{LAYOUT_TREE_PATH}"))
    pairs = [
        (old.replace(".", "/").removeprefix("mobe/"), new.replace(".", "/").removeprefix("mobe/"))
        for old, new in raw.items()
    ]
    return sorted(pairs, key=lambda pair: -len(pair[0]))


def _ambiguous(rel: str, pairs: list[tuple[str, str]]) -> bool:
    best, olds = 0, []
    for old, new in pairs:
        if rel == new + ".py" or rel.startswith(new + "/"):
            if len(new) > best:
                best, olds = len(new), [old]
            elif len(new) == best:
                olds.append(old)
    return any(old.startswith("daemon/") for old in olds) and any(
        not old.startswith("daemon/") for old in olds
    )


def _mapped(old: str, pairs: list[tuple[str, str]]) -> str:
    for source, target in pairs:
        if old == source + ".py" or old.startswith(source + "/"):
            return target + old[len(source):]
    return old


def _candidates(landing: str, pairs: list[tuple[str, str]]) -> list[str]:
    found = []
    for old, new in pairs:
        if landing == new + ".py" or landing.startswith(new + "/"):
            candidate = old + landing[len(new):]
            if _mapped(candidate, pairs) == landing:
                found.append(candidate)
    return sorted(set(found))


class _Trees:
    def __init__(self) -> None:
        self._cache: dict[str, set[str]] = {}

    def contains(self, commit: str, path: str) -> bool:
        if commit not in self._cache:
            listing = _git("ls-tree", "-r", "--name-only", commit, "--", "src/mobe")
            self._cache[commit] = set(listing.split())
        return PREFIX + path in self._cache[commit]


def _trace(path: str, pairs: list[tuple[str, str]], trees: _Trees) -> dict:
    log = _git("log", "--follow", "--name-status", "-M", "--format=COMMIT:%H", ANCHOR_COMMIT, "--", path)
    commit, landing, hop = None, None, None
    added = None
    for line in log.splitlines():
        if line.startswith("COMMIT:"):
            commit = line.removeprefix("COMMIT:")
            continue
        fields = line.split("\t")
        if fields[0] == "A" and len(fields) == 2:
            added = (fields[1], commit)
        if len(fields) != 3 or not fields[0].startswith(("R", "C")):
            continue
        old, new = fields[1], fields[2]
        if new.startswith(CORE) and not old.startswith(CORE):
            landing, hop = new.removeprefix(PREFIX), commit
            break
    if landing is None:
        if added is None or not added[0].startswith(CORE):
            raise ValueError(f"{path}: no core-entering relocation hop in its Git chain")
        landing, hop = added[0].removeprefix(PREFIX), added[1]
    parent = _git("rev-parse", f"{hop}^").strip()
    existing = [old for old in _candidates(landing, pairs) if trees.contains(parent, old)]
    if len(existing) > 1:
        raise ValueError(f"{path}: ambiguous pre-images at {hop}^: {existing}")
    if existing:
        return {"path": path, "old": existing[0], "commit": hop}
    return {"path": path, "old": None, "commit": hop, "init": path.endswith("/__init__.py")}


def generate() -> dict:
    if _git("rev-parse", "--is-shallow-repository").strip() == "true":
        raise SystemExit("error: native resident source verification requires a full-depth checkout")
    _git("cat-file", "-e", f"{ANCHOR_COMMIT}^{{commit}}")
    _git("cat-file", "-e", ANCHOR_LAYOUT_BLOB)
    pairs = _pairs()
    trees = _Trees()
    tracked = _git("ls-tree", "-r", "--name-only", ANCHOR_COMMIT, "--", "src/mobe/core").split()
    ambiguous = [path for path in tracked if _ambiguous(path.removeprefix(PREFIX), pairs)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        traces = list(pool.map(lambda path: _trace(path, pairs, trees), ambiguous))
    non_daemon, inits, new_modules = {}, {}, []
    daemon_renamed = 0
    for trace in traces:
        rel = trace["path"].removeprefix(PREFIX)
        old = trace["old"]
        if old is not None and old.startswith("daemon/"):
            daemon_renamed += 1
        elif old is not None:
            non_daemon[rel] = {"old": old, "commit": trace["commit"]}
        elif trace["init"]:
            inits[rel] = {"commit": trace["commit"]}
        else:
            new_modules.append(rel)
    return {
        "schema": 1,
        "source": {
            "head": ANCHOR_COMMIT,
            "layout_blob": ANCHOR_LAYOUT_BLOB,
            "generated_by": "scripts/rename/shared_root_sources.py generate",
        },
        "non_daemon": dict(sorted(non_daemon.items())),
        "new_package_inits": dict(sorted(inits.items())),
        "summary": {
            "ambiguous": len(ambiguous),
            "daemon_renamed": daemon_renamed,
            "non_daemon_renamed": len(non_daemon),
            "new_package_inits": len(inits),
            "new_modules": sorted(new_modules),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("generate", "check"))
    args = parser.parse_args(argv)
    if args.command == "check" and _git("hash-object", "--no-filters", "--", LAYOUT_TREE_PATH).strip() != ANCHOR_LAYOUT_BLOB:
        print(f"DRIFT: {LAYOUT_TREE_PATH} does not match the anchored layout blob", file=sys.stderr)
        return 1
    document = generate()
    rendered = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if args.command == "generate":
        OUTPUT.write_bytes(rendered)
        print(f"wrote {OUTPUT}")
    else:
        current = OUTPUT.read_bytes() if OUTPUT.exists() else b""
        if current != rendered:
            print(f"DRIFT: {OUTPUT} does not match the anchored Git evidence", file=sys.stderr)
            return 1
        print("OK: exact shared-root sources match the anchored Git evidence")
    print(json.dumps(document["summary"], indent=2))
    print(json.dumps(document["source"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
