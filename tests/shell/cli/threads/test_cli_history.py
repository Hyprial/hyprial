"""Phase B CLI: ``hyprial message history --conversation`` (design §9.5).

``--conversation <c.>`` is one ``conversations.history`` page (``--mode``,
``--cursor`` and ``--limit`` pass through).  The thread view of §9.5 is
``message conversation list --thread <thread>`` followed by this command per
conversation: a merged per-thread history is a read model, so it waits for a
daemon method and the CLI publishes no ``--thread`` on ``message history``.

Decision notes for the first read (2026-12-01; ruling
``docs/design/conversation-history-first-read-2026-12-01.md``):

- A page says whether it can be confirmed complete (``pageCompleteness``),
  whether the record could be read (``recordAvailable``) and, per entry,
  why a body is missing (``bodyOmitted``).  The human text names each state
  in words and never names another: "no messages" only for a page confirmed
  complete, "history syncing" only while a segment is still syncing, and
  "record unavailable" only when the queue answered because the record
  could not be read.  ``--json`` is the daemon page untouched.
- A response without ``pageCompleteness`` comes from an older daemon and
  leaves the page unknown: one empty page cannot show that the whole
  history is empty, so it says neither "no messages" nor "history syncing".
- The pages here are written by hand because these tests pin the command's
  own words.  The same states read from a real daemon are handed to this
  command in ``tests/daemon/conversations/two_node/test_first_read_cli.py``.
- A notice is looked for in everything the command printed, stdout and
  stderr alike: which stream carries it is the implementer's choice.
"""

from __future__ import annotations

import json

import pytest

from tests.shell.cli.threads.support import (
    ALICE,
    BOB,
    C_ONE,
    OPERATOR,
    entry_row,
    invoke,
    record,
)

SYNCING = "history syncing"
UNAVAILABLE = "record unavailable"
EMPTY = "no messages"
OMITTED = "[body omitted: redacted]"
GROUP = "g." + "a" * 26
ALICE_ID = "a." + "b" * 26
BOB_ID = "a." + "c" * 26
MEMBERS = {"ok": True, "conversationId": GROUP, "members": [
    {"memberId": OPERATOR, "displayName": "op", "manager": True},
    {"memberId": ALICE_ID, "displayName": "alice", "manager": False},
    {"memberId": BOB_ID, "displayName": "bob", "manager": False},
]}


def _history(conversation: str, entries: list[dict], older: str | None = None) -> dict:
    return {
        "ok": True,
        "conversationId": conversation,
        "mode": "tail",
        "entries": entries,
        "headCursor": None,
        "nextCursor": None,
        "nextOlderCursor": older,
        "legacyConversationId": "legacy",
    }


def _page(
    conversation: str,
    entries: list[dict],
    *,
    completeness: str | None = "complete",
    available: bool | None = True,
) -> dict:
    """One ``conversations.history`` answer carrying what the daemon confirmed."""

    page = _history(conversation, entries)
    if completeness is not None:
        page["pageCompleteness"] = completeness
    if available is not None:
        page["recordAvailable"] = available
    return page


def _omitted(message_id: str, at_ms: int, reason: str) -> dict:
    """A message the record kept without its body."""

    return {**entry_row(message_id, at_ms, ALICE, BOB, ""), "bodyOmitted": reason}


def _system_entry(entry_id: str, at_ms: int, sentence: str, event: str, member_id: str) -> dict:
    """A group's membership entry, in the shape the daemon answers it."""

    return {
        "kind": "message",
        "messageId": entry_id,
        "conversationId": GROUP,
        "from": OPERATOR,
        "to": GROUP,
        "intent": "request",
        "createdAtMs": at_ms,
        "message": sentence,
        "messageClass": "system",
        "system": {"event": event, "memberId": member_id},
        "origin": {},
    }


ONE = [
    entry_row("m1", 1_000, ALICE, BOB, "first"),
    entry_row("m3", 3_000, BOB, ALICE, "third\nsecond line"),
]
OPENING = [
    _system_entry("e-created", 1_000, 'op created the group "release"', "created", OPERATOR),
    _system_entry("e-added-alice", 2_000, "op added alice", "member-added", ALICE_ID),
]


def test_conversation_history_json_is_the_daemon_page(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = _history(C_ONE, ONE)
    calls = record(monkeypatch, {"conversations.history": answer})

    result = invoke("history", "--conversation", C_ONE, "--on-behalf-of", ALICE, "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == answer
    assert calls == [
        ("conversations.history", {"from": OPERATOR, "onBehalfOf": ALICE, "conversationId": C_ONE})
    ]


def test_conversation_paging_flags_pass_through(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record(monkeypatch, {"conversations.history": _history(C_ONE, [])})

    result = invoke(
        "history", "--conversation", C_ONE, "--mode", "older", "--cursor", "k1",
        "--limit", "10", "--json",
    )

    assert result.exit_code == 0, result.output
    assert calls == [
        (
            "conversations.history",
            {"from": OPERATOR, "conversationId": C_ONE, "mode": "older", "cursor": "k1", "limit": 10},
        )
    ]


def test_history_renders_one_block_per_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    record(monkeypatch, {"conversations.history": _history(C_ONE, ONE, older="o-1")})

    result = invoke("history", "--conversation", C_ONE, "--on-behalf-of", ALICE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        f"1970-01-01T00:00:01Z  {ALICE} -> {BOB}  request  m1",
        "  first",
        f"1970-01-01T00:00:03Z  {BOB} -> {ALICE}  request  m3",
        "  third",
        "  second line",
        f"older: --conversation {C_ONE} --mode older --cursor o-1",
    ]


def test_a_confirmed_empty_history_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    record(monkeypatch, {"conversations.history": _page(C_ONE, [], completeness="complete")})

    result = invoke("history", "--conversation", C_ONE)

    assert result.exit_code == 0, result.output
    assert result.stdout == "no messages\n"


def test_history_without_a_conversation_is_an_invalid_argument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = record(monkeypatch, {})

    result = invoke("history", "--json")

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False and payload["code"] == "INVALID_ARGUMENT"
    assert "message conversation list" in payload["error"]
    assert calls == []


def test_history_publishes_no_thread_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record(monkeypatch, {})

    help_text = invoke("history", "--help")
    refused = invoke("history", "--thread", "t.alice-bob", "--json")

    assert help_text.exit_code == 0, help_text.output
    assert "--thread" not in help_text.output
    assert refused.exit_code == 2
    assert calls == []


def test_the_older_hint_can_be_run_as_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record(
        monkeypatch,
        {"conversations.history": lambda params: _history(C_ONE, ONE, older="o-1")},
    )

    first = invoke("history", "--conversation", C_ONE)
    hint = first.stdout.splitlines()[-1].removeprefix("older: ").split()
    again = invoke("history", *hint)

    assert again.exit_code == 0, again.output
    assert calls[-1] == (
        "conversations.history",
        {"from": OPERATOR, "conversationId": C_ONE, "mode": "older", "cursor": "o-1"},
    )


def _human(monkeypatch: pytest.MonkeyPatch, conversation: str, page: dict) -> str:
    """Everything the human page printed for *page*, stdout and stderr alike."""

    answers = {"conversations.history": page}
    if conversation == GROUP:
        answers["conversations.get"] = MEMBERS
    record(monkeypatch, answers)
    result = invoke("history", "--conversation", conversation)
    assert result.exit_code == 0, result.output
    return result.output


STATES = [
    ("syncing-empty", _page(C_ONE, [], completeness="syncing"), (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("syncing-partial", _page(C_ONE, ONE, completeness="syncing"), (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("queue-empty", _page(C_ONE, [], completeness="unknown", available=False), (UNAVAILABLE,), (SYNCING, EMPTY)),
    ("queue-partial", _page(C_ONE, ONE, completeness="unknown", available=False), (UNAVAILABLE,), (SYNCING,)),
    ("complete-empty", _page(C_ONE, []), (EMPTY,), (SYNCING, UNAVAILABLE)),
    ("complete-partial", _page(C_ONE, ONE), (), (SYNCING, UNAVAILABLE, EMPTY)),
]
GROUP_STATES = [
    ("complete-empty", _page(GROUP, []), (EMPTY,), (SYNCING, UNAVAILABLE)),
    ("complete-partial", _page(GROUP, OPENING), (), (SYNCING, UNAVAILABLE, EMPTY)),
    ("syncing-empty", _page(GROUP, [], completeness="syncing"), (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("syncing-partial", _page(GROUP, OPENING, completeness="syncing"), (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("queue-empty", _page(GROUP, [], completeness="unknown", available=False), (UNAVAILABLE,), (SYNCING, EMPTY)),
]


@pytest.mark.parametrize(("page", "spoken", "unspoken"), [s[1:] for s in STATES], ids=[s[0] for s in STATES])
def test_the_human_page_names_one_state_and_no_other(
    monkeypatch: pytest.MonkeyPatch, page: dict, spoken: tuple, unspoken: tuple
) -> None:
    """Direct conversation, read as the owner: what a person is told per page state."""

    printed = _human(monkeypatch, C_ONE, page)

    for words in spoken:
        assert words in printed, printed
    for words in unspoken:
        assert words not in printed, printed


@pytest.mark.parametrize("page", [s[1] for s in STATES], ids=[s[0] for s in STATES])
def test_the_json_page_is_the_daemon_page_with_its_completeness(
    monkeypatch: pytest.MonkeyPatch, page: dict
) -> None:
    record(monkeypatch, {"conversations.history": page})

    result = invoke("history", "--conversation", C_ONE, "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == page


@pytest.mark.parametrize(
    ("page", "notice"),
    [
        (_page(C_ONE, ONE, completeness="syncing"), SYNCING),
        (_page(C_ONE, ONE, completeness="unknown", available=False), UNAVAILABLE),
    ],
    ids=["syncing", "queue-fallback"],
)
def test_a_page_with_a_notice_keeps_every_confirmed_entry(
    monkeypatch: pytest.MonkeyPatch, page: dict, notice: str
) -> None:
    """A partial page shows its entries as a complete one does, and names its state."""

    with_notice = _human(monkeypatch, C_ONE, page).splitlines()
    complete = _human(monkeypatch, C_ONE, _page(C_ONE, ONE)).splitlines()

    kept = [line for line in with_notice if line in complete]
    assert kept == complete, with_notice
    added = [line for line in with_notice if line not in complete]
    assert added, with_notice
    assert all(notice in line for line in added), with_notice


def test_a_group_page_still_syncing_keeps_its_entries_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page(GROUP, OPENING, completeness="syncing")

    printed = _human(monkeypatch, GROUP, page)

    assert 'op created the group "release"' in printed
    assert "op added alice" in printed
    assert SYNCING in printed and EMPTY not in printed and UNAVAILABLE not in printed


def test_an_entry_recorded_without_its_body_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    record(monkeypatch, {"conversations.history": _page(C_ONE, [_omitted("m2", 2_000, "redacted")])})

    result = invoke("history", "--conversation", C_ONE)

    assert result.exit_code == 0, result.output
    assert f"1970-01-01T00:00:02Z  {ALICE} -> {BOB}  request  m2" in result.output
    assert OMITTED in result.output


@pytest.mark.parametrize(
    ("conversation", "page"),
    [(C_ONE, _history(C_ONE, [])), (GROUP, _history(GROUP, []))],
    ids=["direct", "group"],
)
def test_an_empty_page_from_an_older_daemon_stays_unknown(
    monkeypatch: pytest.MonkeyPatch, conversation: str, page: dict
) -> None:
    """No ``pageCompleteness`` at all: the page is neither confirmed empty nor syncing."""

    printed = _human(monkeypatch, conversation, page)

    assert EMPTY not in printed and SYNCING not in printed and UNAVAILABLE not in printed


@pytest.mark.parametrize(("page", "spoken", "unspoken"), [s[1:] for s in GROUP_STATES], ids=[s[0] for s in GROUP_STATES])
def test_the_human_group_page_names_one_state_and_no_other(
    monkeypatch: pytest.MonkeyPatch, page: dict, spoken: tuple, unspoken: tuple
) -> None:
    """Group conversation: the same states, printed from a group page."""

    printed = _human(monkeypatch, GROUP, page)

    for words in spoken:
        assert words in printed, printed
    for words in unspoken:
        assert words not in printed, printed


@pytest.mark.parametrize("page", [s[1] for s in GROUP_STATES], ids=[s[0] for s in GROUP_STATES])
def test_the_group_json_page_is_the_daemon_page(
    monkeypatch: pytest.MonkeyPatch, page: dict
) -> None:
    calls = record(monkeypatch, {"conversations.history": page, "conversations.get": MEMBERS})

    result = invoke("history", "--conversation", GROUP, "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == page
    assert [method for method, _params in calls] == ["conversations.history"]
