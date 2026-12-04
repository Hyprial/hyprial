"""Write the allowlist the anti-regression gate checks the repository against.

Decision record (owner Allen, 2026-12-03, task brief deliverable 3): any old
name outside the whitelist fails CI, and the whitelist only shrinks.
- The gate (``scripts/verify/check_mobe_merge_residuals.py``) is data driven
  and independent of this tool: it reads one JSON file and knows no rule. This
  module is what writes that file, from the same protections and exclusions
  that ``apply`` runs, so the two cannot disagree about what is kept.
- A file the rename excludes is exempt in full and named with its reason.
  Every other file is listed by spelling and by the exact number of times the
  old name occurs in it. The gate fails above that number and also below it:
  a count the file no longer reaches would let the next occurrence in.
- A file that holds an old name the protections do not cover is a residue. The
  allowlist never records one; ``check`` reports it and the run is not
  finished. Listing it here would turn the gate into a record of what was
  missed.
- The released sections of the CHANGELOG are history (R6) and hold old names
  that no protection keeps: they are kept by position. They are counted apart
  in ``released``, by file and spelling, and never rewritten. The live part of
  that file is scanned like any other and its old names must sit in protected
  spans. The gate splits the file itself, with a splitter of its own that the
  contract test pins to this tool's.
- Lock files are never allowed an old name, here or in the gate.
- The allowlist file itself is never listed. It spells the old names in its
  keys, and the gate neither scans it nor lets it allow a name in itself; the
  only-shrinks comparison is what holds it in check. A rerun on a tree that
  already carries the file reads the file as it is and skips it, before any
  excluded path is listed: the rename tool excludes that file too (it is data
  about the rename, see ``paths``), and listing it here as exempt would be the
  file allowing a name in itself.
- The gate and its tests spell no old name (each assembles it, as the gate
  before them did), so they are never in ``files`` and are scanned like any
  other file. Exempting them would make them files in which an old name goes
  unseen.
- The count is taken with the gate's own token, the old name in any case and
  either separator, over the whole file including its excluded spans. After
  the rename every occurrence in a live file sits inside a protected span, so
  that number is the number the protections keep, and the gate needs no
  knowledge of spans to check it.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from . import engine, paths, rules

GATE_PATH = "scripts/verify/check_mobe_merge_residuals.py"
ALLOWLIST_PATH = paths.ALLOWLIST
SCHEMA = 1

_POLICY = (
    "Old product names that stay, each by file and spelling with the exact number "
    "of times it occurs. Written by scripts/rename/rename.py allowlist from the "
    "protections of the rename; never edited to add a name. Entries only leave: "
    "the gate fails on a name that is not here, on a count above the recorded one, "
    "and on a count below it."
)

_REASONS: tuple[tuple[str, str], ...] = (
    ("scripts/rename/README.md", "the brief of the rename names what it renames"),
    ("scripts/rename/", "the rename tool names the old product on every line"),
    ("docs/design/product-rename-mobe-2026-12-03.md", "the design record of the rename"),
    ("docs/assets/brand/", "a brand asset keeps the file name it is published under"),
    ("docs/notes/", "append-only notes (R6)"),
    ("docs/evidence/", "append-only evidence (R6)"),
    ("gui/evidence/", "append-only evidence (R6)"),
    ("scripts/archived/", "archived material (R6)"),
    ("scripts/refactor/preview/", "a snapshot pinned by sha in the refactor tooling (R6)"),
    ("scripts/refactor/module-map.original.json", "a snapshot pinned by sha in the refactor tooling (R6)"),
)


def _reason(relative: str) -> str:
    if relative in paths.TOOL_TESTS:
        return "a test of the rename tool names the old spelling next to the new one"
    for prefix, reason in _REASONS:
        if relative == prefix or relative.startswith(prefix):
            return reason
    raise ValueError(f"{relative} is excluded and has no recorded reason")


def _released(relative: str) -> bool:
    """Whether ``relative`` has released sections that are kept by position."""

    return relative == paths.CHANGELOG


def build(root: Path) -> dict:
    """The allowlist for the tree at ``root``.

    Raises ``ValueError`` when the tree is not ready for one: a lock file or a
    live file still holds an old name that nothing protects. ``released`` holds
    the old names of the CHANGELOG's released sections, counted by spelling.
    """

    files: dict[str, str] = {}
    spans: dict[str, dict[str, dict]] = defaultdict(dict)
    released: dict[str, Counter] = defaultdict(Counter)
    for relative in sorted(engine.tracked(root)):
        if relative == ALLOWLIST_PATH:
            continue
        if paths.is_excluded(relative):
            files[relative] = _reason(relative)
            continue
        text = engine._read(root, relative)
        if text is None or not rules.OLD_TOKEN.search(text):
            continue
        if engine.is_locked(relative):
            raise ValueError(f"lock file {relative} still holds an old name")
        live = paths.live_spans(text, relative)
        rule_path = engine.rule_path(relative)
        counts: Counter = Counter()
        categories: dict[str, set[str]] = defaultdict(set)
        for start, end in live:
            piece = text[start:end]
            if not rules.OLD_TOKEN.search(piece):
                continue
            for match in rules.OLD_TOKEN.finditer(piece):
                counts[match.group(0)] += 1
            for span in rules.protected_spans(piece, rule_path):
                for match in rules.OLD_TOKEN.finditer(piece[span.start : span.end]):
                    categories[match.group(0)].add(span.category)
        if _released(relative):
            for match in rules.OLD_TOKEN.finditer(text):
                if not any(start <= match.start() < end for start, end in live):
                    released[relative][match.group(0)] += 1
        for spelling, count in sorted(counts.items()):
            if not categories[spelling]:
                raise ValueError(f"{relative} holds {spelling!r} outside every protection")
            spans[relative][spelling] = {
                "count": count,
                "categories": sorted(categories[spelling]),
            }
    return {
        "schema": SCHEMA,
        "policy": _POLICY,
        "files": files,
        "spans": spans,
        "released": {
            relative: dict(sorted(counts.items()))
            for relative, counts in sorted(released.items())
        },
    }


def render(data: dict) -> str:
    """The allowlist as the file holds it."""

    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write(root: Path, target: Path | None = None) -> Path:
    """Write the allowlist next to the gate, or to ``target``."""

    target = target or root / ALLOWLIST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(build(root)), encoding="utf-8")
    return target
