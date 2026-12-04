"""The machine-readable rename manifest: rules, expected counts, exclusions, decisions.

Decision record (owner Allen, 2026-12-03): the task brief asks for one machine
readable file holding the rules, each rule's expected match count, the excluded
paths, the protected patterns and the human judgements, and requires that a rule
whose actual count differs from the expected one stops the run.
- The expected counts are measured once on the unrenamed tree the rename is run
  on, and recorded with the commit they were measured at.  A branch that runs
  the script on a different tree passes ``--accept-counts`` once, and commits
  the re-measured file with its result.
- Everything in the file that describes the tool is exported from the tool
  (``describe``): the rules, the protected patterns, the exclusions and the
  directory moves are read from the code that applies them, never typed in
  again.  A manifest that disagrees with the code is stale, and ``apply``
  refuses it: a count measured under one rule table says nothing about another.
- The human judgements are the one part no code can derive.  Each entry names
  its authority, its question and its result, and points at the protected
  categories that carry it out.  What those categories actually keep is
  measured on the tree (``kept``) and written next to the judgement, so an
  entry cannot claim to keep a spelling the tree no longer holds.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import engine, identifiers, paths, rules

MANIFEST_NAME = "rename_manifest.json"
SCHEMA_VERSION = 2
NAMESPACE_VIEW = "namespace_prefix"

TOOL_SECTIONS: tuple[str, ...] = (
    "rules",
    "pre_rules",
    "protected_patterns",
    "excluded_paths",
    "directory_moves",
    "identifier_check",
)

JUDGEMENTS: tuple[dict, ...] = (
    {
        "id": "standalone_capitalised_product_name",
        "question": "Does a standalone `Hyprial` name the product or the company?",
        "authority": "owner 2026-12-03: 我全部判定 (I judge every one of them)",
        "result": "it names the product: renamed to mobe",
        "kept_by": (
            "company_byline",
            "company_mention",
            "company_brand",
            "company_model_service",
            "glossary_company_entry",
        ),
    },
    {
        "id": "strings_a_remote_service_validates",
        "question": "Rename the strings a remote service validates or signs?",
        "authority": "owner 2026-12-03: 全部改为 mobe (rename every one of them)",
        "result": "renamed to mobe; the remote side has to follow",
        "kept_by": (),
    },
    {
        "id": "identity_server_registrations",
        "question": "app-hyprial in the signup path, the OIDC client_id, redirect URIs",
        "authority": "t1rd for the owner, 2026-12-03: server-registered identifiers are "
        "handled like the strings a remote service validates, apart from the issuer host",
        "result": "renamed to mobe",
        "kept_by": (),
    },
    {
        "id": "categories_outside_the_table",
        "question": "Native bundle id, historical launchd labels, local paths, display names",
        "authority": "owner 2026-12-03: 按建议 (follow the suggestion)",
        "result": "display names and artifacts become mobe; the native bundle id keeps "
        "its com.hyprial company segment and takes mobe as its product segment",
        "kept_by": ("historical_label", "local_path"),
    },
    {
        "id": "download_worker_and_bucket",
        "question": "edge worker hyprial-dl and its R2 bucket hyprial-releases",
        "authority": "t1rd for the owner, 2026-12-03",
        "result": "only the directory moves, to edge/mobe-dl",
        "kept_by": ("deployed_infrastructure",),
    },
    {
        "id": "oidc_issuer_host",
        "question": "auth.hyprial.com as issuer and as the owner of two signed namespaces",
        "authority": "t1rd for the owner, 2026-12-03",
        "result": "the issuer and its endpoints move to auth.hyprial.ai, in the listed "
        "files only",
        "kept_by": (NAMESPACE_VIEW,),
    },
    {
        "id": "go_module_path",
        "question": "The Go module path lives under the archived Forgejo host",
        "authority": "design record R9",
        "result": "github.com/Hyprial/mobe/sidecar/mobe-tailcat, inside the sidecar package",
        "kept_by": (),
    },
    {
        "id": "bare_product_name",
        "question": "Does the bare name mobe collide with the placeholder package?",
        "authority": "tool decision 2026-12-03, reported in the pull request",
        "result": "not reported as a collision",
        "kept_by": (),
    },
)

RULE_DECISIONS: tuple[dict, ...] = (
    {
        "id": "company_identifiers",
        "question": "Company domains, the reverse DNS company segment, GitHub and Forgejo owners",
        "authority": "design record R3",
        "result": "never renamed",
        "kept_by": (
            "company_domain",
            "company_legal",
            "company_org_mention",
            "forgejo_hosts",
            "forgejo_owner_literal",
            "github_org",
            "github_team",
            "reverse_dns",
        ),
    },
    {
        "id": "forgejo_history_and_external_repositories",
        "question": "References to the archived Forgejo repositories and to the external ones",
        "authority": "design record R6 and R9",
        "result": "kept as history",
        "kept_by": ("forgejo_history", "external_repo"),
    },
    {
        "id": "retired_packages",
        "question": "The npm package of the retired TypeScript CLI, named in the uninstall step",
        "authority": "tool decision 2026-12-03, reported in the pull request",
        "result": "kept under its published name: npm uninstall only knows that one",
        "kept_by": ("retired_package",),
    },
)


@dataclass(frozen=True, slots=True)
class Mismatch:
    rule: str
    expected: int
    actual: int


def _pattern(pattern: re.Pattern[str]) -> str:
    return pattern.pattern


def describe() -> dict:
    """The sections of the manifest that are exported from the code."""

    order: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for name, pattern, replacement in rules.RULES:
        key = (name, _pattern(pattern))
        if key in seen:
            continue
        seen.add(key)
        order.append(
            {"name": name, "pattern": _pattern(pattern), "replacement": replacement}
        )
    return {
        "rules": order,
        "pre_rules": [
            {
                "name": "go_module_path",
                "pattern": _pattern(rules.GO_MODULE_DECLARATION),
                "replacement": rules.GO_MODULE_NEW,
                "scope": f"{rules.SIDECAR_ROOT}**",
            },
            {
                "name": "oidc_issuer",
                "pattern": _pattern(rules._ISSUER),
                "replacement": rules.ISSUER_NEW,
                "scope": sorted(rules.ISSUER_FILES),
                "skipped_lines": _pattern(rules._NAMESPACE_LINE),
            },
        ],
        "protected_patterns": [
            {"category": category, "pattern": _pattern(pattern)}
            for category, pattern in rules._PROTECTED
        ]
        + [
            {"category": category, "file": relative, "pattern": _pattern(pattern)}
            for relative, (category, pattern) in sorted(rules.FILE_PROTECTED.items())
        ],
        "excluded_paths": {
            "roots": list(paths.EXCLUDED_ROOTS + paths.SHA_PINNED_SNAPSHOTS),
            "files": sorted(paths.EXCLUDED_FILES),
            "tool": paths.SELF_ROOT,
            "tool_tests": sorted(paths.TOOL_TESTS),
            "lock_files": sorted(engine.LOCK_FILES),
            "changelog": "only the preamble and [Unreleased] are rewritten",
        },
        "directory_moves": [
            {"from": old, "to": new} for old, new in paths.DIRECTORY_MOVES
        ],
        "identifier_check": {
            "report": "two old names on one new name, or an old name on a name a code "
            "file already holds",
            "shapes": [_pattern(identifiers._UPPER), _pattern(identifiers._WORD)],
            "code_suffixes": sorted(identifiers.CODE_SUFFIXES),
            "never_reported": sorted(identifiers._BARE_NEW),
        },
    }


def kept(root: Path) -> dict:
    """What each protection keeps on ``root``: spans, files and spellings.

    The counts are of old-name spans inside protected spans, on the live part
    of each file, so they are exactly the occurrences the residue report has
    to account for after the rename.
    """

    found: dict[str, Counter] = defaultdict(Counter)
    files: dict[str, set[str]] = defaultdict(set)
    for relative in engine.tracked(root):
        if paths.is_excluded(relative) or engine.is_locked(relative):
            continue
        text = engine._read(root, relative)
        if text is None or not rules.OLD_TOKEN.search(text):
            continue
        for start, end in paths.live_spans(text, relative):
            piece = text[start:end]
            for span in rules.protected_spans(piece, engine.rule_path(relative)):
                kept_text = piece[span.start : span.end]
                if not rules.OLD_TOKEN.search(kept_text):
                    continue
                found[span.category][kept_text] += 1
                files[span.category].add(relative)
                if rules._NAMESPACE_LINE.search(_line_of(piece, span)):
                    found[NAMESPACE_VIEW][kept_text] += 1
                    files[NAMESPACE_VIEW].add(relative)
    return {
        category: {
            "spans": sum(found[category].values()),
            "files": len(files[category]),
            "spellings": dict(found[category].most_common()),
        }
        for category in sorted(found)
    }


def _line_of(piece: str, span: rules.Span) -> str:
    """The line of ``piece`` that holds ``span``."""

    begin = piece.rfind("\n", 0, span.start) + 1
    end = piece.find("\n", span.end)
    return piece[begin : len(piece) if end < 0 else end]


def judgements(measured: dict) -> list[dict]:
    """The judgements and the rule decisions, each carrying what its categories keep.

    ``NAMESPACE_VIEW`` is not a protection: it is the issuer host on the lines
    that name a signed namespace, counted wherever they are, so the judgement
    on the issuer can show exactly what stays on the old host.
    """

    entries = [{"kind": "human_judgement", **entry} for entry in JUDGEMENTS] + [
        {"kind": "rule_decision", **entry} for entry in RULE_DECISIONS
    ]
    for entry in entries:
        entry["kept"] = {
            category: measured[category]
            for category in entry["kept_by"]
            if category in measured
        }
    return entries


def stale(data: dict) -> list[str]:
    """Tool sections of ``data`` that no longer equal what the code exports."""

    current = describe()
    return [name for name in TOOL_SECTIONS if data.get(name) != current[name]]


def load(path: Path) -> dict:
    """Read the manifest; a malformed one is a hard error, never a default.

    A missing manifest reads as empty so that ``--accept-counts`` can create
    it; without that flag the caller stops on the first count mismatch.
    """

    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "expected_counts": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: not a rename manifest v{SCHEMA_VERSION}")
    return data


def save(path: Path, data: dict) -> None:
    """Write the manifest, creating its directory when the path is new.

    A branch that keeps its own manifest names a directory of its own; the
    first ``--accept-counts`` on it must not fail on a directory that does not
    exist yet.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def compare(expected: dict[str, int], actual: dict[str, int]) -> list[Mismatch]:
    """Rules whose counts differ; a rule absent on both sides is equal."""

    names = sorted(set(expected) | set(actual))
    return [
        Mismatch(name, expected.get(name, 0), actual.get(name, 0))
        for name in names
        if expected.get(name, 0) != actual.get(name, 0)
    ]
