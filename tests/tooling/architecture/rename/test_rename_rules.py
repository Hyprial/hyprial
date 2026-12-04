"""Unit table for the hyprial -> mobe rename rules.

Decision record (owner Allen, 2026-12-03): the rules live in
``scripts/rename/impl/rules.py`` and are the single source of what the rename
rewrites and what it protects.  A company case states which protected category
keeps its spelling, so a rule that starts renaming the company, or a protection
that widens, fails here.  A residue is an old-name token that no protection
explains; no case may leave one.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "rename"))

from impl import engine, paths, rules  # noqa: E402

GO_OLD = "code.hyprial.com/HyprialOS/harness-bridge/sidecar/hyprial-tailcat"
GO_NEW = "github.com/Hyprial/mobe/sidecar/mobe-tailcat"
LABEL_FILE = "gui/src/features/connections/credentials-view-model.ts"

CASES: tuple[tuple[str, str, str, str], ...] = (
    (
        "plain",
        "hyprial_home ~/.hyprial src/hyprial/daemon hyprial.cli 'hyprial.agent create' X-Hyprial-Request-Id",
        "mobe_home ~/.mobe src/mobe/daemon mobe.cli 'mobe.agent create' X-Mobe-Request-Id",
        "",
    ),
    (
        "caps",
        "HyprialOS Hyprial OS Hyprial-Catalog HyprialBearer HyprialOS_old HYPRIAL_HOME HYPRIAL",
        "mobe mobe Mobe-Catalog MobeBearer mobe_old MOBE_HOME MOBE",
        "",
    ),
    (
        "env tokens",
        "__HYPRIAL_DEV_PREVIEW__ REASON_HYPRIAL_HOME",
        "__MOBE_DEV_PREVIEW__ REASON_MOBE_HOME",
        "",
    ),
    (
        "standalone product",
        '登录 Hyprial the Hyprial daemon <title>Hyprial</title> alt="Hyprial"',
        '登录 mobe the mobe daemon <title>mobe</title> alt="mobe"',
        "",
    ),
    (
        "harness bridge",
        'harness-bridge mcp__harness-bridge__x HARNESS_BRIDGE_MCP_SERVER_NAME harness_bridge.ts "Harness Bridge" HarnessBridge',
        'mobe mcp__mobe__x MOBE_MCP_SERVER_NAME mobe.ts "mobe" Mobe',
        "",
    ),
    ("launchd", "com.hyprial.hyprial.daemon", "com.hyprial.mobe.daemon", "reverse_dns"),
    (
        "native bundle",
        "com.hyprial.hyprialos and com.hyprial.hyprialos.binarycookies",
        "com.hyprial.mobe and com.hyprial.mobe.binarycookies",
        "reverse_dns",
    ),
    (
        "urls",
        'OFFICIAL = "https://github.com/Hyprial/hyprial.git"',
        'OFFICIAL = "https://github.com/Hyprial/mobe.git"',
        "github_org",
    ),
    (
        "company domain",
        "issuer=https://auth.hyprial.com x=dl.hyprial.com",
        "issuer=https://auth.hyprial.com x=dl.hyprial.com",
        "company_domain",
    ),
    (
        "forgejo history",
        "see code.hyprial.com/HyprialOS/harness-bridge/pulls/1 and HyprialOS/homepage",
        "see code.hyprial.com/HyprialOS/harness-bridge/pulls/1 and HyprialOS/homepage",
        "forgejo_hosts,forgejo_history",
    ),
    (
        "forgejo owner",
        'FORGEJO_OWNER="HyprialOS"',
        'FORGEJO_OWNER="HyprialOS"',
        "forgejo_owner_literal",
    ),
    (
        "historic labels",
        "com.hyprial.daemon com.hyprial.daemon.plist com.hyprial.test.plist",
        "com.hyprial.daemon com.hyprial.daemon.plist com.hyprial.test.plist",
        "historical_label",
    ),
    (
        "local path",
        "~/Workspace/HyprialOS/wt/x and /home/u/HyprialOS/.worktrees/gui-dev01",
        "~/Workspace/HyprialOS/wt/x and /home/u/HyprialOS/.worktrees/gui-dev01",
        "forgejo_history",
    ),
    (
        "local company dir",
        "~/HyprialOS-libp2p/docs and C:\\Users\\a\\HyprialOS\\gui",
        "~/HyprialOS-libp2p/docs and C:\\Users\\a\\HyprialOS\\gui",
        "local_path",
    ),
    (
        "local hq dir",
        "claude-501/-Users-bobadmin-Workspace-HyprialOS-hq-harness-bridge/87d11f16/scratchpad",
        "claude-501/-Users-bobadmin-Workspace-HyprialOS-hq-harness-bridge/87d11f16/scratchpad",
        "local_path",
    ),
    (
        "unfinished app bundle",
        '(mount / "HyprialOS.app").is_dir() and not (mount / "HyprialOS-UNFINISHED.app")',
        '(mount / "mobe.app").is_dir() and not (mount / "mobe-UNFINISHED.app")',
        "",
    ),
    (
        "external repo",
        "harness-bridge-py harness-bridge-ts/dist/cli.js",
        "harness-bridge-py harness-bridge-ts/dist/cli.js",
        "external_repo",
    ),
    (
        "retired npm package",
        "npm uninstall -g @hyprial/harness-bridge; grep -F @hyprial/harness-bridge",
        "npm uninstall -g @hyprial/harness-bridge; grep -F @hyprial/harness-bridge",
        "retired_package",
    ),
    (
        "live npm packages still rename",
        "@hyprial/gui-app @hyprial/gui and the harness-bridge repo",
        "@mobe/gui-app @mobe/gui and the mobe repo",
        "",
    ),
    (
        "legal",
        "Hyprial Tech Hyprial（拟像未来） 拟像未来（上海）人工智能科技有限公司",
        "Hyprial Tech Hyprial（拟像未来） 拟像未来（上海）人工智能科技有限公司",
        "company_legal",
    ),
    (
        "company byline",
        "Built with ❤️ by [Hyprial](https://www.hyprial.com/)",
        "Built with ❤️ by [Hyprial](https://www.hyprial.com/)",
        "company_byline,company_domain",
    ),
    (
        "github team",
        "* @Hyprial/dev @Hyprial/prod",
        "* @Hyprial/dev @Hyprial/prod",
        "github_team",
    ),
    (
        "company mention",
        "GitHub 上 Hyprial 组织的仓库；公司 Hyprial，产品 mobe",
        "GitHub 上 Hyprial 组织的仓库；公司 Hyprial，产品 mobe",
        "company_mention",
    ),
    (
        "company model service",
        "Anthropic `https://api.anthropic.com`, Hyprial\n`https://model.hyprial.ai/v1`.",
        "Anthropic `https://api.anthropic.com`, Hyprial\n`https://model.hyprial.ai/v1`.",
        "company_model_service,company_domain",
    ),
    (
        "company vendor list",
        "DeepSeek、Hyprial 等非 OpenAI 模型厂商",
        "DeepSeek、Hyprial 等非 OpenAI 模型厂商",
        "company_model_service",
    ),
    (
        "mention",
        'mention="HyprialOS HQ Adjutant"',
        'mention="HyprialOS HQ Adjutant"',
        "company_org_mention",
    ),
    (
        "mixed line",
        "run hyprial doctor against https://auth.hyprial.com then export HYPRIAL_HOME=~/.hyprial",
        "run mobe doctor against https://auth.hyprial.com then export MOBE_HOME=~/.mobe",
        "company_domain",
    ),
    (
        "go module in sidecar",
        f'import "{GO_OLD}/internal/keys"',
        f'import "{GO_NEW}/internal/keys"',
        "forgejo_hosts",
    ),
    (
        "go module in docs stays",
        f"see {GO_OLD}/internal/keys",
        f"see {GO_OLD}/internal/keys",
        "forgejo_hosts",
    ),
)

RELATIVE: dict[str, str] = {
    "go module in sidecar": "sidecar/hyprial-tailcat/x.go",
    "go module in docs stays": "docs/design/x.md",
}


def _categories(text: str, relative: str) -> set[str]:
    return {span.category for span in rules.protected_spans(text, relative)}


@pytest.mark.parametrize(
    ("label", "text", "want", "kept"), CASES, ids=[case[0] for case in CASES]
)
def test_rule(label: str, text: str, want: str, kept: str) -> None:
    relative = RELATIVE.get(label, "src/x.py")

    got, _ = rules.apply_rules(text, relative=relative)

    assert got == want
    assert rules.residual_hits(got, relative=relative) == []
    again, replaced = rules.apply_rules(
        got, relative=relative.replace("hyprial", "mobe")
    )
    assert replaced == 0
    assert again == got
    assert _categories(text, relative) == {item for item in kept.split(",") if item}


def test_company_label_is_protected_only_in_its_own_file() -> None:
    got, _ = rules.apply_rules(
        "{ id: 'hyprial', label: 'Hyprial' },", relative=LABEL_FILE
    )
    elsewhere, _ = rules.apply_rules("label: 'Hyprial'", relative="gui/src/other.ts")

    assert got == "{ id: 'mobe', label: 'Hyprial' },"
    assert elsewhere == "label: 'mobe'"


def test_glossary_company_entry_keeps_its_spelling() -> None:
    company = "| Hyprial | 公司品牌（拟像未来），mobe 的出品方与法律主体 | 不是产品名；Hyprial 的 HYP 标志不用于 mobe |"
    product = "| local account logout | 退出本机登录：清除当前 Hyprial 实例的账号登录凭据 | x |"

    got, _ = rules.apply_rules(f"{company}\n{product}\n", relative="GLOSSARY.md")

    assert got.splitlines()[0] == company
    assert "当前 mobe 实例" in got.splitlines()[1]


def test_deployed_download_worker_keeps_its_names() -> None:
    text = 'name = "hyprial-dl"\nbucket_name = "hyprial-releases"\nroute = "hyprial-dl.example"\n'

    got, _ = rules.apply_rules(text, relative="edge/mobe-dl/wrangler.toml")

    assert (
        got
        == 'name = "hyprial-dl"\nbucket_name = "hyprial-releases"\nroute = "mobe-dl.example"\n'
    )


CHANGELOG_SYNC_TEST = "tests/tooling/release/homepage/test_public_changelog_sync.py"
ORG_CLI_TEST = "tests/shell/cli/org/test_cli_org.py"


def test_release_scope_keeps_the_organisation_name_only_as_a_scope_value() -> None:
    """Decision (2026-12-03): ``HyprialOS`` is the organisation when it is a release scope.

    The homepage changelog manifest takes a free-text scope; the base branch
    had the organisation there.  Only that value is protected: the same
    spelling as a product display name in the same file still renames.
    """

    text = (
        '    "scope": "HyprialOS",\n    "scope_zh": "HyprialOS",\n'
        "    'scope: \"HyprialOS\"\\n'\n    'scope_zh: \"HyprialOS\"\\n'\n"
        '    "productName": "HyprialOS",\n'
    )

    got, _ = rules.apply_rules(text, relative=CHANGELOG_SYNC_TEST)
    elsewhere, _ = rules.apply_rules(text, relative="tests/other.py")

    assert got == text.replace('"productName": "HyprialOS"', '"productName": "mobe"')
    assert elsewhere == text.replace("HyprialOS", "mobe")


def test_organisation_document_title_keeps_the_name_only_in_its_own_file() -> None:
    text = '        """# HyprialOS organization\n\n```yaml\n'

    got, _ = rules.apply_rules(text, relative=ORG_CLI_TEST)
    elsewhere, _ = rules.apply_rules(text, relative="tests/other.py")

    assert got == text
    assert elsewhere == '        """# mobe organization\n\n```yaml\n'


RETIRE_NOTE = "`~/.hyprial` `com.hyprial.hyprial.daemon` `hyprial.service` `hyprial-<id>.service`"
RETIRE_MISSED = [
    "~/.hyprial/state",
    "com.hyprial.hyprial.daemon",
    "hyprial.service",
    "prefix-hyprial.service",
    "hyprial-daemon.service",
    "`hyprial`",
    "`hyprial daemon stop`",
    "the hyprial CLI",
]


def test_the_upgrade_note_names_the_retired_installation_as_it_is_on_disk() -> None:
    """Decision (2026-12-03, task brief deliverable 4): the note names what stays.

    The previous home directory and the previous service units exist on the
    user's machine under the old spelling.  The note that tells the user to
    leave them alone has to name them, so exactly those code spans are kept in
    the CHANGELOG and nowhere else.
    """

    got, replaced = rules.apply_rules(RETIRE_NOTE, relative="CHANGELOG.md")
    elsewhere, _ = rules.apply_rules(RETIRE_NOTE, relative="docs/guides/x.md")

    assert got == RETIRE_NOTE
    assert replaced == 0
    assert rules.residual_hits(RETIRE_NOTE, "CHANGELOG.md") == []
    assert elsewhere == (
        "`~/.mobe` `com.hyprial.mobe.daemon` `mobe.service` `mobe-<id>.service`"
    )


@pytest.mark.parametrize("text", RETIRE_MISSED)
def test_the_protection_does_not_reach_past_those_three_spellings(text: str) -> None:
    """A wider protection would hide a real residue in the live CHANGELOG."""

    got, _ = rules.apply_rules(text, relative="CHANGELOG.md")

    assert got != text
    assert rules.residual_hits(got, "CHANGELOG.md") == []


def test_the_retired_spellings_are_residue_outside_the_changelog() -> None:
    """The company segment of the launchd label is protected everywhere; the rest is not."""

    assert rules.residual_hits(RETIRE_NOTE, "docs/guides/x.md") == ["hyprial"] * 4


def test_a_changelog_whose_old_names_are_all_protected_leaves_no_residue() -> None:
    text = (
        "## [Unreleased]\n\n### Upgrade notes\n"
        "- 先卸载旧版本，再全新安装；旧的 `~/.hyprial` 和旧服务不读、不迁移、不清理。\n"
        "- launchd 为 `com.hyprial.hyprial.daemon`，systemd 为 `hyprial.service`。\n"
    )

    got, replaced = rules.apply_rules(text, relative="CHANGELOG.md")

    assert got == text
    assert replaced == 0
    assert rules.residual_hits(text, "CHANGELOG.md") == []


ISSUER_PROFILE = "src/mobe/daemon/impl/configuration/network_profile.py"
ISSUER_TEST = "tests/daemon/network/test_network_profile.py"
BINDING_PROFILE = "src/hyprial/identity/impl/device/binding/profile.py"
TAILNET_PROFILE = "src/hyprial/identity/impl/device/tailnet/authority/profile.py"


@pytest.mark.parametrize(
    ("relative", "text"),
    (
        (
            BINDING_PROFILE,
            'BINDING_URI_NAMESPACE = "https://auth.hyprial.com/transport/binding/"',
        ),
        (
            TAILNET_PROFILE,
            'NAMESPACE = "https://auth.hyprial.com/transport/tailnet-association/v1/sha256/"',
        ),
        (
            "contract/identity/transport-credential.md",
            "`https://auth.hyprial.com/transport/binding/v1/sha256/<digest>`",
        ),
        ("docs/design/x.md", "issuer=https://auth.hyprial.com"),
        ("src/hyprial/other.py", 'issuer="https://auth.hyprial.com"'),
    ),
    ids=[
        "binding namespace",
        "tailnet namespace",
        "contract",
        "design history",
        "unlisted source",
    ],
)
def test_namespace_and_history_keep_the_old_host(relative: str, text: str) -> None:
    got, replaced = rules.apply_rules(text, relative=relative)

    assert got == text
    assert replaced == 0


def test_issuer_switches_only_its_own_lines() -> None:
    counts: dict[str, int] = {}
    text = (
        "    'BINDING_URI_NAMESPACE = \"https://auth.hyprial.com/transport/binding/\"'\n"
        '    issuer="https://auth.hyprial.com",\n'
    )

    got, _ = rules.apply_rules(text, counts, relative=ISSUER_TEST)

    assert got == text.replace(
        'issuer="https://auth.hyprial.com"', 'issuer="https://auth.hyprial.ai"'
    )
    assert counts["oidc_issuer"] == 1
    assert sum(counts.values()) == 1
    again, replaced = rules.apply_rules(got, relative=ISSUER_TEST)
    assert replaced == 0
    assert again == got


@pytest.mark.parametrize(
    "relative",
    (
        "src/mobe/daemon/impl/configuration/network_profile.py",
        "src/hyprial/daemon/impl/configuration/network_profile.py",
    ),
    ids=["after the move", "before the move"],
)
def test_default_profile_issuer_switches_only_under_its_moved_path(
    relative: str,
) -> None:
    """The rule table knows the default profile only by the path it has after
    the directory moves, and never by its old path.

    A path that does not move there, such as a file left under ``src/hyprial``
    by a branch that merged late, must not have its issuer switched: the rule
    is listed by exact path so that it cannot widen to whatever sits nearby.
    """

    got, replaced = rules.apply_rules(
        'issuer="https://auth.hyprial.com",', relative=relative
    )

    if relative == ISSUER_PROFILE:
        assert got == 'issuer="https://auth.hyprial.ai",'
        assert replaced == 1
    else:
        assert got == 'issuer="https://auth.hyprial.com",'
        assert replaced == 0


PATH_RULED: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "default profile",
        "src/hyprial/daemon/impl/configuration/network_profile.py",
        "src/mobe/daemon/impl/configuration/network_profile.py",
        'issuer="https://auth.hyprial.com"\nNAME = "hyprial-dl"\n',
        'issuer="https://auth.hyprial.ai"\nNAME = "mobe-dl"\n',
    ),
    (
        "download worker config",
        "edge/hyprial-dl/wrangler.toml",
        "edge/mobe-dl/wrangler.toml",
        'name = "hyprial-dl"\nbucket_name = "hyprial-releases"\nroute = "hyprial-dl.example"\n',
        'name = "hyprial-dl"\nbucket_name = "hyprial-releases"\nroute = "mobe-dl.example"\n',
    ),
)


@pytest.mark.parametrize(
    ("before", "after", "text", "want"),
    [case[1:] for case in PATH_RULED],
    ids=[case[0] for case in PATH_RULED],
)
def test_rules_see_a_file_under_its_path_after_the_moves(
    tmp_path: Path, before: str, after: str, text: str, want: str
) -> None:
    """The measurement before the moves and the rewrite after them agree.

    ``plan`` runs on the unrenamed tree, where these files still carry their
    old paths, and counts what the rules will do.  The rules list the runtime
    issuer and the two deployed lines by their new paths, so a measurement that
    went by the old path counted neither: the count gate then compared a number
    that did not describe the rename.
    """

    for relative in (before, after):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    change = engine.measure(tmp_path, before, {})
    after_move = engine.measure(tmp_path, after, {})

    assert engine.rule_path(before) == after
    assert (change.new if change else None, after_move.new if after_move else None) == (
        want,
        want,
    )


MOVED_PATHS: tuple[tuple[str, str], ...] = (
    ("src/hyprial/daemon/x.py", "src/mobe/daemon/x.py"),
    (
        "sidecar/hyprial-tailcat/cmd/hyprial-tailcat/main.go",
        "sidecar/mobe-tailcat/cmd/mobe-tailcat/main.go",
    ),
    (
        "sidecar/hyprial-tailcat/cmd/hyprial-tailcat-labrelay/main_test.go",
        "sidecar/mobe-tailcat/cmd/mobe-tailcat-labrelay/main_test.go",
    ),
    (
        "sidecar/hyprial-tailcat/internal/keys/keys.go",
        "sidecar/mobe-tailcat/internal/keys/keys.go",
    ),
    ("src/hyprial/skills/hyprial-ops/SKILL.md", "src/mobe/skills/mobe-ops/SKILL.md"),
    ("src/hyprial/skills/zen-hyprial/SKILL.md", "src/mobe/skills/zen-mobe/SKILL.md"),
    ("edge/hyprial-dl/wrangler.toml", "edge/mobe-dl/wrangler.toml"),
    ("edge/hyprial-dl/src/hyprial_worker.ts", "edge/mobe-dl/src/mobe_worker.ts"),
    ("tests/x/test_hyprial_rename.py", "tests/x/test_mobe_rename.py"),
    (
        "tests/daemon/harnesses/pi/extension/test_pi_harness_bridge_extension.py",
        "tests/daemon/harnesses/pi/extension/test_pi_mobe_extension.py",
    ),
    ("docs/a.b.hyprial.md", "docs/a.b.mobe.md"),
)

EXCLUDED_PATHS: tuple[str, ...] = (
    "scripts/rename/README.md",
    "scripts/rename/impl/rules.py",
    "docs/notes/hyprial/pac-draft.json",
    "docs/evidence/hyprial/uv.lock",
    "gui/evidence/hyprial/x.png",
    "scripts/archived/hyprial_tool.py",
    "docs/design/product-rename-mobe-2026-12-03.md",
    "docs/assets/brand/hyprial-lockup-en-dark.png",
    "scripts/refactor/preview/module-map.original.json",
)


@pytest.mark.parametrize(("old", "new"), MOVED_PATHS)
def test_path_moves_in_one_run(old: str, new: str) -> None:
    assert paths.renamed_path(old) == new
    assert paths.renamed_path(new) == new
    assert paths.moves_for([old]) == [(old, new)]


@pytest.mark.parametrize("old", EXCLUDED_PATHS)
def test_excluded_path_neither_moves_nor_rewrites(old: str) -> None:
    assert paths.is_excluded(old)
    assert paths.moves_for([old]) == []


TOOL_TESTS: tuple[str, ...] = (
    "tests/tooling/architecture/rename/test_rename_rules.py",
    "tests/tooling/architecture/rename/test_rename_pipeline.py",
    "tests/tooling/architecture/rename/test_rename_manifest.py",
)


def test_the_rules_would_turn_a_tool_test_case_into_a_tautology() -> None:
    """What the rename does to an assertion that names both the old and the new.

    This is the accident the exclusion of ``TOOL_TESTS`` prevents, stated on
    one line: after the rules the two sides are equal, and the assertion
    passes for good without testing anything.
    """

    sample = 'assert rules.rename_token("HYPRIAL_HOME") == "MOBE_HOME"\n'

    renamed, _ = rules.apply_rules(sample, relative="tests/x/test_any.py")

    assert renamed == 'assert rules.rename_token("MOBE_HOME") == "MOBE_HOME"\n'
    assert renamed != sample


@pytest.mark.parametrize("relative", TOOL_TESTS)
def test_the_tool_s_own_tests_keep_the_old_names_they_assert_about(
    relative: str,
) -> None:
    """The tool's tests stay as written, like the tool they test.

    The first real run stopped on the count gate for this reason: the tests
    became tracked files after the manifest was measured, and the counts they
    added were the old names they assert about.  Left in scope, the rename would
    have turned every case into a tautology that still passes.
    """

    assert paths.is_excluded(relative)
    assert paths.moves_for([relative]) == []
    assert engine.measure(ROOT.parent, relative, {}) is None
    assert "HYPRIAL_HOME" in (ROOT / relative).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "relative",
    (
        "tests/tooling/architecture/rename/test_hyprial_rename_contract.py",
        "tests/tooling/architecture/rename/test_repository_rename.py",
        "tests/tooling/architecture/merge/test_hyprial_merge_residuals.py",
    ),
)
def test_the_gates_of_the_earlier_rename_are_renamed_like_any_other_file(
    relative: str,
) -> None:
    """They guarded the rename before this one and are evolved for this one."""

    assert not paths.is_excluded(relative)


def test_plain_files_keep_their_name() -> None:
    for name in (
        "CHANGELOG.md",
        "GLOSSARY.md",
        "README.md",
        "tests/daemon/harnesses/harness.py",
    ):
        assert paths.moves_for([name]) == []


def test_go_mod_module_line_is_rewritten_and_nothing_else(tmp_path: Path) -> None:
    """``go.mod`` is a lock file except for its ``module`` line.

    The Go import rewrite points every import at the new module path, so a
    ``go.mod`` that still declared the old one would not build.  The line keeps
    its ``module`` keyword; a comment on any other line is left alone because
    the file is regenerated by ``go mod tidy``, not by the text rules.
    """

    sidecar = tmp_path / "sidecar/mobe-tailcat/go.mod"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text(
        f"module {GO_OLD}\n\n// hyprial in a comment stays\n", encoding="utf-8"
    )
    counts: dict[str, int] = {}

    changed = engine.measure(tmp_path, "sidecar/mobe-tailcat/go.mod", counts)

    assert changed is not None
    assert changed.new == f"module {GO_NEW}\n\n// hyprial in a comment stays\n"
    assert counts == {"go_module_path": 1}


def test_go_mod_without_the_old_module_is_untouched(tmp_path: Path) -> None:
    other = tmp_path / "edge/derpmap/test/schema/go.mod"
    other.parent.mkdir(parents=True)
    other.write_text("module derpmapschema\n", encoding="utf-8")

    assert engine.measure(tmp_path, "edge/derpmap/test/schema/go.mod", {}) is None


def test_go_sum_is_a_lock_file_and_go_mod_is_not() -> None:
    assert engine.is_locked("sidecar/mobe-tailcat/go.sum")
    assert not engine.is_locked("sidecar/mobe-tailcat/go.mod")
    assert engine.is_locked("uv.lock")
    assert engine.is_locked("gui/package-lock.json")


RENAMED_PROFILE = "src/mobe/daemon/impl/configuration/network_profile.py"


def test_issuer_switch_follows_the_file_after_its_directory_moved(
    tmp_path: Path,
) -> None:
    """The pipeline measures a file under the path it has after the moves.

    The default profile sits under ``src/hyprial`` before the rename and under
    ``src/mobe`` once the directory has moved, and the issuer rule runs after
    the moves.  A registration that names only the old path would leave the one
    runtime issuer on the old host while every test value moved on.
    """

    profile = tmp_path / RENAMED_PROFILE
    profile.parent.mkdir(parents=True)
    profile.write_text(
        "DEFAULT_PROFILE = NetworkProfile(\n"
        '    org="mobe",\n'
        '    issuer="https://auth.hyprial.com",\n'
        ")\n",
        encoding="utf-8",
    )
    counts: dict[str, int] = {}

    change = engine.measure(tmp_path, RENAMED_PROFILE, counts)

    assert change is not None
    assert 'issuer="https://auth.hyprial.ai",' in change.new
    assert counts["oidc_issuer"] == 1
