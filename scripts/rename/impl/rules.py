"""Ordered text rules and protected spans for the hyprial -> mobe rename.

Decision record (owner Allen, 2026-12-03, docs/design/product-rename-mobe-2026-12-03.md):
- R1/R8 rename every product identifier, including the earlier name Harness Bridge.
- R3 company identifiers never change; they are masked before any rule runs and
  restored afterwards.
- R9 Forgejo history references stay, except runtime identifiers: the Go module
  path becomes the GitHub path.
- Strings a remote service validates are renamed like everything else (owner
  2026-12-03: "全部改为 mobe"); the remote side has to follow.
- Out-of-table categories (owner 2026-12-03, "按建议"): the native shell bundle id
  keeps the ``com.hyprial.`` company segment, historical launchd labels and
  local filesystem paths are protected, display names and artifacts become mobe.
- The download worker and its R2 bucket are deployed company infrastructure and
  keep their names (t1rd for the owner, 2026-12-03); only the directory moves.
- The Casdoor integration is retired in the same pull request (owner 2026-12-03,
  "改名 PR 里一并退役"); that is a separate, reviewed deletion after the rename.
- A standalone capitalised ``Hyprial`` cannot be classified by rule alone (design
  record §5.1).  Owner 2026-12-03 delegated every one of them: "我全部判定".  The
  judgement is that it names the product, and becomes ``mobe``, except where the
  words around it name the company (byline, GitHub team or organisation, "公司
  Hyprial", the GLOSSARY company entry) or the company's model service next to its
  ``model.hyprial.ai`` endpoint (vendor lists, the connections page label).  Those
  are protected by explicit phrase or file, so the residue report lists each one.
- File-scoped protection keeps a phrase only where a remote or a company asset
  owns the exact spelling; the same words elsewhere rename.
- R9: the Go module path is a runtime identifier that happens to live under a
  protected Forgejo host, so it is rewritten before masking and only inside the
  sidecar package; documentation links to the same host stay as history.
- A retired package keeps the name it was published under (tool decision
  2026-12-03, reported in the pull request).  ``@hyprial/harness-bridge`` is the
  npm package of the TypeScript CLI that was retired in 2026-09; the guides
  name it in the command that uninstalls it.  Both of its segments carry an old
  product name, so the rules turned it into ``@mobe/mobe``, a package that was
  never published, and the uninstall instruction would have removed nothing.
  Only the scoped name is protected: the private packages of the current
  product (``@hyprial/gui-app``) are renamed like everything else.
- t1rd for the owner, 2026-12-03: the download worker name ``hyprial-dl`` and its
  bucket ``hyprial-releases`` are deployed company infrastructure and keep their
  names in ``edge/mobe-dl/wrangler.toml``; only the directory moves.
- t1rd for the owner, 2026-12-03: the OIDC issuer moved to ``auth.hyprial.ai``.
  The host is a company domain (R3), so this is a pre-rule before masking, and
  only inside the files where the host is an issuer or one of its endpoints.
  It never touches the two cryptographic namespace prefixes (device binding and
  tailnet association), their vectors and their contract, which stay on ``.com``
  because the prefix is part of the signed URI; nor the design history.
  A line that names a ``/transport/`` namespace is skipped even in a listed file.
- Files are listed under the path they have when the rule runs, which is after
  the directory moves: the default profile is listed as ``src/mobe/...``.
- Local directories keep their names (owner 2026-12-03, "按建议").  The two
  company directories are protected by their exact names, ``HyprialOS-libp2p``
  and ``HyprialOS-hq``, and a directory followed by a backslash by a lookahead
  on that one character; never by the shape ``HyprialOS-`` (found 2026-12-03 by
  the collision tests): such a lookahead also swallowed
  ``HyprialOS-UNFINISHED.app``, the signed copy the packaging tools name after
  ``HyprialOS.app``, and would have left four test assertions on the old name
  while the tools moved to ``mobe``.  A directory followed by a slash reads the
  same as a Forgejo history reference and is protected as one.
- A capitalised ``HyprialOS`` that names the organisation is a company
  identifier (R3), and the product-name rule cannot tell it from the product
  display name (found 2026-12-03 by the diff against the base branch: the
  rule rewrote both).  Two test inputs held one.  The release scope of the
  homepage changelog manifest names the organisation, as does the
  ``source_url`` of the same record that the Forgejo rules already keep; the
  adopted organisation document has it in its title.  Both are protected by
  file and by the exact phrase, so the display names of the product
  (``productName``, the volume name, the window title) still rename.
- The upgrade note of the rename must name what it tells the user to leave
  behind: the previous home directory and the previous service units (task
  brief, deliverable 4: "旧的 ``~/.hyprial`` 和旧服务不读、不迁移、不清理").
  Those exist on the user's machine under the old spelling, so renaming them
  would point the note at paths no installation has (R2).  They are protected
  in ``CHANGELOG.md`` and only in code spans of exactly those three spellings:
  a narrative mention of the old name in the same file still renames and is
  still reported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

OLD = "hyprial"
NEW = "mobe"

OLD_TOKEN = re.compile(r"(?i)hyprial|harness[-_ ]bridge")
_PLACEHOLDER = "\x00"
_RUN = re.compile(r"\x00+")

GO_MODULE_OLD = "code.hyprial.com/HyprialOS/harness-bridge/sidecar/hyprial-tailcat"
GO_MODULE_NEW = "github.com/Hyprial/mobe/sidecar/mobe-tailcat"
SIDECAR_ROOT = "sidecar/"
GO_MODULE_DECLARATION = re.compile(
    r"(?m)^(module )(" + re.escape(GO_MODULE_OLD) + r")(?=\s*(?:\n|$))"
)

ISSUER_OLD = "auth.hyprial.com"
ISSUER_NEW = "auth.hyprial.ai"
_ISSUER = re.compile(re.escape(ISSUER_OLD))
_NAMESPACE_LINE = re.compile(r"/transport/(?:binding|tailnet-association)/")

ISSUER_FILES: frozenset[str] = frozenset(
    {
        "src/mobe/daemon/impl/configuration/network_profile.py",
        "edge/model-gateway/wrangler.toml",
        "edge/model-gateway/test/core.test.ts",
        "edge/model-gateway/test/handler.test.ts",
        "gui/tests/auth-client.test.ts",
        "gui/tests/native-host.test.tsx",
        "tests/daemon/network/test_network_profile.py",
        "tests/shell/profiles/test_profile_cli.py",
        "tests/shell/login/device/support.py",
        "tests/integration/identity/contracts/test_person_registry_without_binding.py",
    }
)

_PROTECTED: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("company_domain", re.compile(r"([a-z0-9-]+\.)*hyprial\.(com|ai)", re.IGNORECASE)),
    (
        "forgejo_hosts",
        re.compile(r"(?:git\.internal|code)\.hyprial\.com/[^\s\"'`)<>,;]*"),
    ),
    ("github_org", re.compile(r"\bHyprial/")),
    ("forgejo_owner_literal", re.compile(r'FORGEJO_OWNER\s*=\s*"HyprialOS"')),
    ("forgejo_history", re.compile(r"\bHyprialOS/[A-Za-z0-9_.-]+")),
    ("company_org_mention", re.compile(r"HyprialOS HQ Adjutant")),
    ("reverse_dns", re.compile(r"\bcom\.hyprial\.")),
    (
        "historical_label",
        re.compile(
            r"\bcom\.hyprial\.(?:daemon(?:-watchdog)?|infra-ops-daemon-[a-z]+|test)(?:\.plist)?\b"
        ),
    ),
    (
        "local_path",
        re.compile(r"\bHyprialOS-(?:libp2p|hq)(?:-[A-Za-z0-9_]+)*|\bHyprialOS(?=\\)"),
    ),
    (
        "company_legal",
        re.compile(
            r"Hyprial Tech|Hyprial（拟像未来）|拟像未来（上海）人工智能科技有限公司"
        ),
    ),
    ("external_repo", re.compile(r"\bharness-bridge-(?:py|ts)\b[A-Za-z0-9_.-]*")),
    ("retired_package", re.compile(r"@hyprial/harness-bridge\b")),
    ("github_team", re.compile(r"@Hyprial/[A-Za-z0-9_-]+")),
    ("company_byline", re.compile(r"by \[Hyprial\]")),
    ("company_mention", re.compile(r"(?:公司|组织) Hyprial|GitHub 上 Hyprial")),
    ("company_brand", re.compile(r"不是 Hyprial（公司品牌）")),
    (
        "company_model_service",
        re.compile(r"Hyprial(?=\s*`https://model\.hyprial\.ai)"),
    ),
    ("company_model_service", re.compile(r"DeepSeek、Hyprial 等非 OpenAI 模型厂商")),
)

FILE_PROTECTED: dict[str, tuple[str, re.Pattern[str]]] = {
    "edge/mobe-dl/wrangler.toml": (
        "deployed_infrastructure",
        re.compile(
            r'(?m)^(name\s*=\s*"hyprial-dl"|bucket_name\s*=\s*"hyprial-releases")$'
        ),
    ),
    "gui/src/features/connections/credentials-view-model.ts": (
        "company_model_service",
        re.compile(r"label: 'Hyprial'"),
    ),
    "GLOSSARY.md": ("glossary_company_entry", re.compile(r"(?m)^\| Hyprial \|.*$")),
    "tests/shell/cli/org/test_cli_org.py": (
        "organisation_name",
        re.compile(r"# HyprialOS organization"),
    ),
    "tests/tooling/release/homepage/test_public_changelog_sync.py": (
        "organisation_name",
        re.compile(r"""\bscope(?:_zh)?["']?: ["']HyprialOS["']"""),
    ),
    "CHANGELOG.md": (
        "retired_installation",
        re.compile(
            r"`~/\.hyprial`"
            r"|`com\.hyprial\.hyprial\.daemon`"
            r"|`hyprial(?:-<id>)?\.service`"
        ),
    ),
}

RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "native_bundle_id",
        re.compile(r"com\.hyprial\.hyprialos\.binarycookies"),
        "com.hyprial.mobe.binarycookies",
    ),
    ("native_bundle_id", re.compile(r"com\.hyprial\.hyprialos"), "com.hyprial.mobe"),
    ("product_name_caps", re.compile(r"HyprialOS"), NEW),
    ("product_name_caps", re.compile(r"Hyprial OS"), NEW),
    ("harness_bridge", re.compile(r"HARNESS_BRIDGE"), "MOBE"),
    ("harness_bridge", re.compile(r"harness-bridge"), NEW),
    ("harness_bridge", re.compile(r"harness_bridge"), NEW),
    ("harness_bridge", re.compile(r"Harness Bridge"), NEW),
    ("harness_bridge", re.compile(r"harness bridge"), NEW),
    ("harness_bridge", re.compile(r"HarnessBridge"), "Mobe"),
    ("env_upper", re.compile(r"HYPRIAL"), "MOBE"),
    ("product_name_caps", re.compile(r"hyprialos"), NEW),
    ("identifier_camel", re.compile(r"Hyprial(?=[A-Z0-9_-])"), "Mobe"),
    ("product_name", re.compile(r"Hyprial"), NEW),
    ("identifier_lower", re.compile(OLD), NEW),
)

_GO_MODULE = re.compile(re.escape(GO_MODULE_OLD))


@dataclass(frozen=True, slots=True)
class Span:
    """A protected span of ``text``: restored verbatim after the rules."""

    start: int
    end: int
    category: str


def protected_spans(text: str, relative: str = "") -> list[Span]:
    """Every protected span in ``text``, non-overlapping, leftmost longest."""

    candidates: list[Span] = []
    for category, pattern in _PROTECTED:
        candidates.extend(
            Span(match.start(), match.end(), category)
            for match in pattern.finditer(text)
        )
    file_protection = FILE_PROTECTED.get(relative)
    if file_protection is not None:
        category, pattern = file_protection
        candidates.extend(
            Span(match.start(), match.end(), category)
            for match in pattern.finditer(text)
        )
    chosen: list[Span] = []
    for span in sorted(candidates, key=lambda item: (item.start, -item.end)):
        if chosen and span.start < chosen[-1].end:
            continue
        chosen.append(span)
    return chosen


def mask(text: str, relative: str = "") -> str:
    """``text`` with every protected span replaced by same-length placeholders."""

    work = list(text)
    for span in protected_spans(text, relative):
        work[span.start : span.end] = [_PLACEHOLDER] * (span.end - span.start)
    return "".join(work)


def _run_count(spans: list[Span]) -> int:
    return sum(
        1
        for index, span in enumerate(spans)
        if index == 0 or span.start != spans[index - 1].end
    )


def _restore(source: str, masked: str, spans: list[Span]) -> str:
    """Put the protected runs of ``source`` back into ``masked``.

    The mask is same-length, so before any rule runs each run sits exactly on
    its span.  A rule changes the length of unprotected text only, so runs
    shift but keep their count and order: a left-to-right walk hands each run
    the text of the span it replaced.  Adjacent spans share one run and are
    restored in order.
    """

    runs = list(_RUN.finditer(masked))
    if len(runs) != _run_count(spans):
        raise ValueError(
            f"protected run count changed: {len(runs)} runs for {len(spans)} spans"
        )
    out: list[str] = []
    cursor = 0
    index = 0
    for run in runs:
        out.append(masked[cursor : run.start()])
        length = run.end() - run.start()
        while length > 0:
            span = spans[index]
            out.append(source[span.start : span.end])
            length -= span.end - span.start
            index += 1
        if length != 0:
            raise ValueError("a protected run no longer matches its spans")
        cursor = run.end()
    out.append(masked[cursor:])
    return "".join(out)


def _switch_issuer(text: str) -> tuple[str, int]:
    """The issuer host on every line but those naming a ``/transport/`` namespace."""

    lines = text.split("\n")
    hits = 0
    for index, line in enumerate(lines):
        if _NAMESPACE_LINE.search(line):
            continue
        lines[index], count = _ISSUER.subn(ISSUER_NEW, line)
        hits += count
    return "\n".join(lines), hits


def apply_rules(
    text: str, counts: dict[str, int] | None = None, *, relative: str = ""
) -> tuple[str, int]:
    """Apply the ordered rules to ``text`` with protected spans masked.

    ``relative`` is the repository path of the file.  It decides whether the
    sidecar-only module rule and the issuer rule run, and which file-scoped
    protections apply.
    """

    source = text
    replaced = 0
    if relative.startswith(SIDECAR_ROOT):
        source, hits = _GO_MODULE.subn(GO_MODULE_NEW, source)
        replaced += hits
        if counts is not None:
            counts["go_module_path"] = counts.get("go_module_path", 0) + hits
    if relative in ISSUER_FILES:
        source, hits = _switch_issuer(source)
        replaced += hits
        if counts is not None:
            counts["oidc_issuer"] = counts.get("oidc_issuer", 0) + hits
    spans = protected_spans(source, relative)
    work = mask(source, relative)
    for name, pattern, replacement in RULES:
        work, hits = pattern.subn(replacement, work)
        replaced += hits
        if counts is not None:
            counts[name] = counts.get(name, 0) + hits
    return (_restore(source, work, spans) if spans else work), replaced


def rename_token(token: str) -> str:
    """``token`` after the ordered rules, with nothing masked.

    An identifier holds no protected span: every protected pattern needs a
    character no identifier has.  So the renamed form of an identifier is the
    rules and nothing else, and the collision check reads the same table the
    rename runs.
    """

    for _, pattern, replacement in RULES:
        token = pattern.sub(replacement, token)
    return token


def residual_hits(text: str, relative: str = "") -> list[str]:
    """Old-name tokens left after masking the protected spans."""

    return [match.group(0) for match in OLD_TOKEN.finditer(mask(text, relative))]
