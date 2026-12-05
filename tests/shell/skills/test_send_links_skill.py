"""WP8: the shipped skills must teach the send-links surface as implemented.

The operator reads ``mobe-ops`` and the agent reads ``mobe-agent``. A send
requires a summary, a batch carries inline or spilled bodies, and settlement
uses the original message ID. These tests pin the shape and validate CLI flags.
2026-11-20 (S2b): the packaged squire SKILL template test is gone with the
template.
2026-11-21 (T1b): sends no longer pass a link gate, so the skills must not
teach the send-time hold codes or the link refusals that only the gate
produced.
2026-11-22 (T2a): ``mobe agent link`` and ``mobe message thread`` are
removed from the CLI and must no longer be taught in the skills.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OPS = ROOT / "src" / "mobe" / "skills" / "mobe-ops" / "SKILL.md"
WORKFLOW = ROOT / ".agents" / "skills" / "mobe-workflow" / "SKILL.md"
MANAGED = OPS.parent.parent / "mobe-agent" / "SKILL.md"
PAC = MANAGED.parent / "references" / "pac.md"
SKILLS = (OPS, WORKFLOW, MANAGED, PAC)

RETIRED_GATE_CODES = (
    "LINK_MINTING",
    "LINK_PEER_FULL",
    "LINK_SELF_FULL",
    "LINK_WINDOW_FULL",
    "LINK_RECLAIMED",
    "LINK_UNKNOWN",
)
REFUSAL_CODES = ("MESSAGE_REPLY_UNAVAILABLE",)

# A line may mention 自动回复 only inside one of these denials; an affirmative
# sentence would be the old "the carrier replies for the model" promise.
NEGATION_MARKERS = (
    "不会在轮末替你回复",
    "不会在轮末自动回复",
    "不自动回复",
    "不会自动回复",
    "从不自动回复",
    "不再自动回复",
    "不承诺自动回复",
    "不会替你回复",
    "不替你回复",
    "不代你回复",
)


# Every inline example touching the send-links surface, e.g.
# ``mobe message send --from <自身> ... --summary "…"``.
SEND_LINK_EXAMPLE = re.compile(r"`(mobe (?:message (?:send|reply|read|ack)|outbox)\b[^`]*)`")
FLAG = re.compile(r"--[a-z][a-z-]*")


def _example_arguments(example: str) -> list[list[str]]:
    """The concrete CLI invocations one example stands for (expanding ``a|b``)."""

    path: list[str] = []
    for token in example.split()[1:]:
        if token.startswith("--"):
            break
        path.append(token)
    variants: list[list[str]] = [[]]
    for token in path:
        variants = [variant + [part] for variant in variants
                    for part in token.split("|")]
    return variants


def _accepted_flags(arguments: list[str]) -> set[str]:
    from typer.testing import CliRunner

    import mobe.cli.runtime.entry as cli

    result = CliRunner().invoke(cli.app, [*arguments, "--help"])
    assert result.exit_code == 0, (arguments, result.output)
    return set(FLAG.findall(result.output))


def test_ops_skill_documents_the_send_links_surface() -> None:
    text = OPS.read_text(encoding="utf-8")
    for token in (
        "--summary",
        "mobe message read",
        "harness_read_body",
        "openRequestsFrom",
        *REFUSAL_CODES,
        "on-request",
    ):
        assert token in text, f"mobe-ops SKILL.md no longer documents {token!r}"


def test_skills_no_longer_teach_retired_link_or_thread_cli() -> None:
    for path in SKILLS:
        text = path.read_text(encoding="utf-8")
        assert "mobe agent link" not in text, path.name
        assert "mobe message thread" not in text, path.name


def test_skills_no_longer_teach_link_gate_holds() -> None:
    for path in SKILLS:
        text = path.read_text(encoding="utf-8")
        for code in RETIRED_GATE_CODES:
            assert code not in text, f"{path.name} still teaches the retired gate code {code!r}"


def test_ops_skill_never_promises_an_automatic_reply() -> None:
    text = OPS.read_text(encoding="utf-8")
    for line in text.splitlines():
        if "自动回复" in line:
            assert any(marker in line for marker in NEGATION_MARKERS), (
                "mobe-ops SKILL.md states an automatic reply affirmatively: "
                f"{line.strip()}"
            )
    assert "不会在轮末替你回复" in text, (
        "mobe-ops SKILL.md must say the carrier does not reply for the model "
        "at end of turn"
    )


def test_ops_examples_only_use_flags_the_cli_accepts() -> None:
    """Every documented flag exists: a typo like ``outbox list --from`` fails here."""

    examples = [match.group(1) for match in SEND_LINK_EXAMPLE.finditer(
        OPS.read_text(encoding="utf-8"))]
    assert len(examples) >= 6, examples
    for example in examples:
        flags = set(FLAG.findall(example))
        for arguments in _example_arguments(example):
            missing = flags - _accepted_flags(arguments)
            assert not missing, (
                f"{example!r} uses {sorted(missing)}, which {arguments} rejects")


def test_ops_send_and_reply_examples_carry_a_summary() -> None:
    for example in (match.group(1) for match in SEND_LINK_EXAMPLE.finditer(
            OPS.read_text(encoding="utf-8"))):
        words = example.split()
        verbs = set((words[2] if len(words) > 2 and words[1] == "message" else words[1]).split("|"))
        if verbs in ({"send"}, {"reply"}) and "--from" in example:
            assert "--summary" in example, f"send/reply example without --summary: {example!r}"


def test_workflow_skill_points_to_managed_batch_and_summary_guidance() -> None:
    assert MANAGED.relative_to(ROOT).as_posix() in WORKFLOW.read_text(encoding="utf-8")
    text = MANAGED.read_text(encoding="utf-8")
    assert "summary" in text
    assert "harness_read_body" in text
    assert "delivery.text" in text
    assert "delivery.spillPath" in text
    assert "expected=reply" in text
    assert "expected=ack" in text
    assert "harness_reply" in text
    assert "harness_ack" in text
    assert "messageId" in text


def test_managed_skill_links_to_separate_pac_settlement_guidance() -> None:
    assert "[PAC](references/pac.md)" in MANAGED.read_text(encoding="utf-8")
    text = PAC.read_text(encoding="utf-8")
    for token in ("summary", "workflow_complete", "workflow_fail", "requestId", "reasonRef", "harness_ack"):
        assert token in text
