"""Identifier collisions of the hyprial -> mobe rename.

Decision record (owner Allen, 2026-12-03, task brief deliverable 1):
- The rename stops on a collision and leaves the naming to a person.  Both old
  prefixes, ``HYPRIAL_`` and the earlier ``HARNESS_BRIDGE_``, become ``MOBE_``,
  so two constants, environment variables or error codes that are distinct
  today could land on one name.
- A name collides in two cases: two different old identifiers map to it, or an
  old identifier maps to a name a code file already holds.  Both are a decision
  for a person, and the two are reported apart.
- The renamed form of an identifier is whatever the rule table makes of it
  (``rules.rename_token``); no second mapping is written here, so the collision
  check cannot drift from the rename.
- The bare names the rules produce, ``mobe``, ``Mobe`` and ``MOBE``, are never
  reported.  Every old spelling of the product name lands on them by the
  decisions of design record section 4, and the placeholder package already
  carries ``mobe`` for the same product.  A longer name built on them is
  checked in full.
- A name already present counts only in a code or configuration file.  In
  prose a new name is a description of the rename, not a declaration that
  would clash; the two old names mapping to one new name are reported
  wherever they are.
- Identifiers are found by shape over the masked text: upper case separated by
  ``_`` or ``-`` (constants, environment variables, error codes, HTTP header
  names), and any other word built of letters, digits and ``_`` (snake case,
  CamelCase, every language's symbol).  A hyphenated word in lower case is
  prose as often as a name, so a hyphen separates identifiers only in upper
  case.
- Protected spans, excluded paths and lock files contribute nothing: they keep
  their bytes, so no name inside them moves.
- Released CHANGELOG sections are history and are skipped like every other
  byte the rules do not touch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import engine, paths, rules

_UPPER = re.compile(r"(?<![A-Za-z0-9_-])[A-Z0-9]+(?:[_-][A-Z0-9]+)+(?![A-Za-z0-9_-])")
_WORD = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z0-9_]+(?![A-Za-z0-9_])")
_NEW_PIECE = re.compile("mobe", re.IGNORECASE)
_BARE_NEW: frozenset[str] = frozenset({rules.NEW, "Mobe", "MOBE"})

CODE_SUFFIXES: frozenset[str] = frozenset(
    {
        ".c",
        ".cfg",
        ".conf",
        ".cpp",
        ".css",
        ".go",
        ".h",
        ".hpp",
        ".html",
        ".ini",
        ".js",
        ".json",
        ".jsonc",
        ".jsx",
        ".m",
        ".mm",
        ".plist",
        ".py",
        ".rs",
        ".sh",
        ".swift",
        ".toml",
        ".ts",
        ".tsx",
        ".yaml",
        ".yml",
    }
)


@dataclass(frozen=True, slots=True)
class Clash:
    """A new name that two old names, or an old name and the tree, both claim."""

    new: str
    olds: tuple[str, ...]
    paths: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.new} <- {', '.join(self.olds)} [{', '.join(self.paths)}]"


@dataclass(slots=True)
class Survey:
    """Every identifier the rename moves, and every code identifier it leaves alone."""

    moved: dict[str, dict[str, str]] = field(default_factory=dict)
    present: dict[str, str] = field(default_factory=dict)

    def clashes(self) -> list[Clash]:
        """New names that more than one old name, or an old name and a code file, claim."""

        found: list[Clash] = []
        for new in sorted(self.moved):
            if new in _BARE_NEW:
                continue
            olds = self.moved[new]
            if len(olds) > 1:
                names = sorted(olds)
                found.append(
                    Clash(new, tuple(names), tuple(olds[name] for name in names))
                )
            elif new in self.present:
                (old, path), *_ = olds.items()
                found.append(
                    Clash(new, (old, f"already in {self.present[new]}"), (path,))
                )
        return found


def file_names(text: str, relative: str, survey: Survey, *, code: bool) -> None:
    """Add to ``survey`` every identifier of one live span of ``relative``."""

    final = engine.rule_path(relative)
    source = text
    if final in rules.ISSUER_FILES:
        source, _ = rules._switch_issuer(source)
    masked = rules.mask(source, final)
    if final.startswith(rules.SIDECAR_ROOT):
        masked = rules._GO_MODULE.sub(rules.GO_MODULE_NEW, masked)
    seen: set[str] = set()
    for pattern in (_UPPER, _WORD):
        for match in pattern.finditer(masked):
            token = match.group(0)
            if token in seen:
                continue
            seen.add(token)
            new = rules.rename_token(token)
            if new != token:
                survey.moved.setdefault(new, {}).setdefault(token, relative)
            elif code and _NEW_PIECE.search(token):
                survey.present.setdefault(token, relative)


def is_code(relative: str) -> bool:
    """True when ``relative`` declares identifiers rather than describing them.

    The suffix is compared with its dot (``Path.suffix``), so a file without
    one, or one whose directory carries a dot, is classified by its own name.
    """

    return Path(relative).suffix.lower() in CODE_SUFFIXES


def survey_tree(root: Path) -> Survey:
    """The identifiers of every file the rename may rewrite."""

    survey = Survey()
    for relative in engine.tracked(root):
        if paths.is_excluded(relative) or engine.is_locked(relative):
            continue
        text = engine._read(root, relative)
        if text is None:
            continue
        for start, end in paths.live_spans(text, relative):
            file_names(text[start:end], relative, survey, code=is_code(relative))
    return survey


def tree_clashes(root: Path) -> list[Clash]:
    """Every identifier collision the rename would create on ``root``."""

    return survey_tree(root).clashes()
