"""Path moves for the hyprial -> mobe rename.

Decision record (owner Allen, 2026-12-03, docs/design/product-rename-mobe-2026-12-03.md):
- R1 renames directories, files and everything that links to them.
- R6 keeps append-only history byte for byte, so a path under an excluded root
  is never moved or rewritten even when it carries the old name.  The two brand
  lockups under ``docs/assets/brand`` are excluded for the same reason (task
  brief); the rename design record and this tool's own brief keep their names
  because they describe the rename itself.
- The tool itself names the old product on every line; renaming it would destroy
  the next run and the record of what was done, so ``scripts/rename/`` excludes
  itself from moves and rewrites.
- The tool's own tests are excluded for the same reason (found by the count gate
  on the first real run, 2026-12-03: they became tracked files after the
  manifest was measured).  Each case there names the old spelling and the new
  one, and the rules would make the two sides equal: a table of assertions
  that still pass and no longer test anything.  They are excluded by exact
  path, not by their directory, because the gates of the earlier rename live in
  the same directory and are renamed and evolved like any other file.
- Released CHANGELOG sections are history (R6); only ``[Unreleased]`` and the
  preamble are live.  A section runs from one ``## [`` heading to the next.
  The two live parts are found by their own boundaries and never by position:
  on this repository ``## [Unreleased]`` sits below every released section,
  and the first implementation took all of them for the preamble and rewrote
  them (found 2026-12-03 when the allowlist generator refused the file).  The
  preamble ends at the first level-two heading, whatever it is.
- Multi-segment moves run before single-segment ones so a deeper path is never
  stranded under a directory that no longer exists.
- A path component is renamed by exact, case-sensitive token rather than by the
  text rules, so a file name keeps its own capitalisation pattern.
- The allowlist of the anti-regression gate
  (``scripts/verify/mobe_rename_allowlist.json``) keeps its bytes and its name.
  Its keys spell the old names on purpose, and by the text rules it is a file
  that still holds them: on the renamed tree the rules wanted to rewrite it
  (found 2026-12-03 when a second ``apply`` was not the no-op the tool
  promises).  Only ``rename.py allowlist`` writes it.  It is excluded here and
  the gate never scans it, so the two tools agree that the file is data about
  the rename and not a file to rename.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .rules import NEW, OLD

ALLOWLIST = "scripts/verify/mobe_rename_allowlist.json"

EXCLUDED_ROOTS: tuple[str, ...] = (
    "docs/notes/",
    "docs/evidence/",
    "gui/evidence/",
    "scripts/archived/",
)

EXCLUDED_FILES: frozenset[str] = frozenset(
    {
        "docs/design/product-rename-mobe-2026-12-03.md",
        "docs/assets/brand/hyprial-lockup-en-dark.png",
        "docs/assets/brand/hyprial-lockup-en-light.png",
        "scripts/rename/README.md",
        ALLOWLIST,
    }
)

SELF_ROOT = "scripts/rename/"

TOOL_TESTS: frozenset[str] = frozenset(
    {
        "tests/tooling/architecture/rename/test_rename_rules.py",
        "tests/tooling/architecture/rename/test_rename_pipeline.py",
        "tests/tooling/architecture/rename/test_rename_manifest.py",
    }
)

SHA_PINNED_SNAPSHOTS: tuple[str, ...] = (
    "scripts/refactor/module-map.original.json",
    "scripts/refactor/preview/",
)

CHANGELOG = "CHANGELOG.md"
_LIVE_SECTION = "## [Unreleased]"
_LEVEL_TWO = re.compile(r"(?m)^## ")

DIRECTORY_MOVES: tuple[tuple[str, str], ...] = (
    ("src/hyprial", "src/mobe"),
    ("crates/hyprial-core", "crates/mobe-core"),
    ("crates/hyprial-py", "crates/mobe-py"),
    ("sidecar/hyprial-tailcat", "sidecar/mobe-tailcat"),
    (
        "sidecar/mobe-tailcat/cmd/hyprial-tailcat",
        "sidecar/mobe-tailcat/cmd/mobe-tailcat",
    ),
    (
        "sidecar/mobe-tailcat/cmd/hyprial-tailcat-labrelay",
        "sidecar/mobe-tailcat/cmd/mobe-tailcat-labrelay",
    ),
    (".agents/skills/hyprial-e2e", ".agents/skills/mobe-e2e"),
    (".agents/skills/hyprial-workflow", ".agents/skills/mobe-workflow"),
    ("edge/hyprial-dl", "edge/mobe-dl"),
)

_NEW_NAME: frozenset[str] = frozenset(
    {
        "hyprial-lockup-en-dark.png",
        "hyprial-lockup-en-light.png",
    }
)


def is_excluded(relative: str) -> bool:
    """True when ``relative`` keeps its bytes and its name (R6).

    Excluded paths are history, the tool, or the tool's tests: the rename
    neither moves nor rewrites them.
    """

    if relative in EXCLUDED_FILES or relative in TOOL_TESTS:
        return True
    if relative.startswith(SELF_ROOT):
        return True
    return any(
        relative.startswith(root) for root in EXCLUDED_ROOTS + SHA_PINNED_SNAPSHOTS
    )


def live_spans(text: str, relative: str) -> list[tuple[int, int]]:
    """Character spans of ``text`` the rules may rewrite.

    Every file is live in full except the CHANGELOG: its released sections are
    history and stay byte for byte, so only the preamble and ``[Unreleased]``
    are handed to the rules.  The preamble ends at the first level-two heading
    and ``[Unreleased]`` runs to the next one, wherever each of them sits.  A
    CHANGELOG without the live heading is still rewritten in its preamble: the
    preamble describes the file and belongs to no release.
    """

    if relative != CHANGELOG:
        return [(0, len(text))] if text else []
    headings = [match.start() for match in _LEVEL_TWO.finditer(text)]
    preamble = headings[0] if headings else len(text)
    spans = [(0, preamble)] if preamble else []
    for index, start in enumerate(headings):
        if text.startswith(_LIVE_SECTION, start):
            end = headings[index + 1] if index + 1 < len(headings) else len(text)
            return [*spans, (start, end)]
    return spans


_EARLIER_NAME = re.compile(r"harness[-_]bridge", re.IGNORECASE)


def _new_component(component: str) -> str:
    """One path component after the rename.

    The earlier product name is replaced whatever its separator and
    capitalisation; the current name keeps its capitalisation pattern.
    """

    if component in _NEW_NAME:
        return component
    component = _EARLIER_NAME.sub(NEW, component)
    if OLD not in component.lower():
        return component
    lowered = component.lower()
    if lowered == OLD or lowered == "hyprialos":
        return NEW
    if component.startswith(OLD):
        return NEW + component[len(OLD) :]
    if component.endswith(OLD):
        return component[: -len(OLD)] + NEW
    if component.startswith("HyprialOS"):
        return NEW + component[len("HyprialOS") :]
    index = lowered.index(OLD)
    return component[:index] + NEW + component[index + len(OLD) :]


def renamed_path(relative: str) -> str:
    """The repository path ``relative`` takes after the rename.

    A directory move replaces the matched prefix; the directories below it and
    the leaf are renamed component by component, so a file that sits under a
    moved root and carries the old name in its own path moves in one run.
    """

    parts = list(PurePosixPath(relative).parts)
    for old, new in DIRECTORY_MOVES:
        old_parts = old.split("/")
        if parts[: len(old_parts)] == old_parts:
            parts = new.split("/") + [
                _new_component(part) for part in parts[len(old_parts) :]
            ]
            break
    else:
        parts = [_new_component(part) for part in parts]
    name = parts[-1]
    stem, dot, suffix = name.partition(".")
    if dot and _new_component(stem) != stem:
        parts[-1] = _new_component(stem) + dot + suffix
    return "/".join(parts)


def moves_for(paths: list[str]) -> list[tuple[str, str]]:
    """Every ``(old, new)`` file move implied by ``paths``, excluded paths kept."""

    pairs: list[tuple[str, str]] = []
    for relative in sorted(paths):
        if is_excluded(relative):
            continue
        target = renamed_path(relative)
        if target != relative:
            pairs.append((relative, target))
    return pairs
