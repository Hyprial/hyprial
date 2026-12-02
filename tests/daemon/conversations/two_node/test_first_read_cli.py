"""``hyprial message history`` reads what the daemon says about a page still syncing.

The CLI must tell apart every state of one ``conversations.history`` answer
(ruling ``docs/design/conversation-history-first-read-2026-12-01.md``):
a page still syncing, a confirmed empty page, an answer that fell back to
the local queue because the record could not be read, and an entry whose
body the record omitted.

Decision notes (2026-12-01, first read):

- Every page handed to the command is one a real daemon answered in this
  test's own fixture: two real OrgFS nodes and the delivery gate of
  ``test_first_read_completeness``.  Only the daemon request port is
  replaced (``tests.shell.cli.threads.support.record``), so a wrong daemon
  answer would fail here too and not be hidden by a hand-written page.
- The states are read in one space, side by side, so no state is confused
  with its neighbour: one conversation is still syncing, another is
  complete and a third cannot be read.  Every segment is written before the
  reader joins, as the gate requires.
- The syncing pages are the real first packets, read without a cursor: what
  a person sees on opening the conversation.  A direct conversation's first
  packet carries its confirmed messages, so it is not empty (the edge a
  direct conversation has, pinned in ``test_first_read_completeness``).  A
  group's first packet carries its membership entries and no message, which
  is the directory-with-nothing-to-show-yet state of the ruling.
- A range read can be empty and still syncing: ``mode=after`` past the
  newest confirmed entry of a syncing group answers no entry.  That is one
  empty range, not an empty history.
- ``--json`` is the daemon page unchanged; the human text is what a person
  is told.  What a person must never be told: "no messages" for a page that
  is still syncing, or "syncing" for a page whose record merely failed to
  read.
- A response without ``pageCompleteness`` (an older daemon) leaves the page
  unknown: an empty page then says neither that it is empty nor that it is
  syncing, because one empty page cannot show the whole history is empty.
  Such a response is the real page minus that field.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.daemon.conversations.two_node import test_first_read_completeness as daemon
from tests.daemon.conversations.two_node.test_first_read_completeness import (
    NODE_A,
    OWNER,
    PEER_WRITER,
    Direct,
    Pair,
    _group_segment,
    _ids,
    _lines,
    _message,
    _new_group,
    _opening,
    _record_segment,
    _write_direct,
    _write_group,
    isolated_orgfs_environment as isolated_orgfs_environment,
    pair as pair,
)
from tests.shell.cli.threads.support import invoke, record
from tests.support.golden.app import golden_daemon as golden_daemon

SYNCING = "history syncing"
UNAVAILABLE = "record unavailable"
EMPTY = "no messages"
OMITTED = "[body omitted: redacted]"

State = tuple[str, str, dict[str, Any]]


def _between(pair: Pair, left: str, right: str) -> Direct:
    """The direct conversation of two addresses, with ``left``'s entries."""

    conversation = Direct(pair)
    conversation.alpha = pair.address(left) if left in daemon.SESSIONS else left
    conversation.beta = pair.address(right) if right in daemon.SESSIONS else right
    conversation.cell, conversation.thread = daemon._direct_pair(
        pair, conversation.alpha, conversation.beta
    )
    return conversation


def _read_pages(pair: Pair) -> dict[str, State]:
    """Real daemon pages by state: ``(reader, conversation, page)``.

    ``syncing`` is ``alpha``'s with ``beta``: the queue holds one message
    of it, one recorded message is confirmed and the segment with ``m1`` is
    held.  ``unreadable`` and ``bare`` each have their one segment broken
    by the gate, a read error; the queue holds a message of ``unreadable``
    and none of ``bare``, so one answer falls back to the queue with
    something to show and the other with nothing.  ``omitted`` is
    ``beta``'s with ``gamma`` and holds a message the record kept without
    its body.  ``bare`` is ``gamma``'s with the owner.  ``quiet`` is
    ``alpha``'s with the owner and nothing was ever recorded in it, so its
    history is confirmed empty.
    """

    syncing = Direct(pair)
    pair.send("alpha", syncing.beta, "q1")
    syncing.write("seed", daemon.AT, NODE_A)
    syncing.write("m1", daemon.AT + 10, PEER_WRITER)
    unreadable = _between(pair, "alpha", "gamma")
    pair.send("alpha", unreadable.beta, "q2")
    unreadable.write("done", daemon.AT, NODE_A)
    bare = _between(pair, "gamma", OWNER)
    bare.write("done", daemon.AT, NODE_A)
    omitted = _between(pair, "beta", "gamma")
    [placeholder] = _lines(
        omitted.cell, omitted.thread, omitted.alpha, omitted.beta, ("m9", daemon.AT)
    )
    _write_direct(pair, omitted.cell, [placeholder.placeholder("redacted")], PEER_WRITER)
    quiet = _between(pair, "alpha", OWNER)
    assert len({syncing.cell, unreadable.cell, omitted.cell, bare.cell, quiet.cell}) == 5
    group = _new_group("first-read-cli-group")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "g1", daemon.AT + 10, "held", writer=PEER_WRITER)], PEER_WRITER)
    pair.deliver()
    pair.gate.hold(syncing.segment(PEER_WRITER))
    pair.gate.hold(_group_segment(group, PEER_WRITER))

    direct_default = pair.history("alpha", syncing.cell)
    direct_first = pair.history("alpha", syncing.cell, mode="tail")
    group_first = pair.history(OWNER, group, mode="tail")
    group_range = pair.history(OWNER, group, mode="after", cursor=group_first["headCursor"])
    pair.gate.break_(_record_segment(unreadable.cell, NODE_A))
    pair.gate.break_(_record_segment(bare.cell, NODE_A))
    fallback = pair.history("alpha", unreadable.cell)
    fallback_empty = pair.history("gamma", bare.cell)
    pair.gate.repair(_record_segment(unreadable.cell, NODE_A))
    pair.gate.repair(_record_segment(bare.cell, NODE_A))
    return {
        "direct-default-page-syncing": ("alpha", syncing.cell, direct_default),
        "direct-first-packet-syncing": ("alpha", syncing.cell, direct_first),
        "group-first-packet-syncing": (OWNER, group, group_first),
        "group-empty-range-syncing": (OWNER, group, group_range),
        "queue-fallback": ("alpha", unreadable.cell, fallback),
        "queue-fallback-empty": ("gamma", bare.cell, fallback_empty),
        "confirmed-empty": ("alpha", quiet.cell, pair.history("alpha", quiet.cell)),
        "body-omitted": ("beta", omitted.cell, pair.history("beta", omitted.cell)),
    }


@pytest.fixture
def pages(pair: Pair) -> dict[str, State]:
    pages = _read_pages(pair)
    for state in pages.values():
        assert state[2]["ok"] is True
    assert "m1" not in _ids(pages["direct-first-packet-syncing"][2])
    assert pages["direct-default-page-syncing"][2]["entries"]
    assert "headCursor" not in pages["direct-default-page-syncing"][2]
    assert pages["direct-first-packet-syncing"][2]["headCursor"] is not None
    assert pages["group-first-packet-syncing"][2]["headCursor"] is not None
    assert [item for item in pages["group-first-packet-syncing"][2]["entries"]
            if item["messageClass"] == "interaction"] == []
    assert pages["group-empty-range-syncing"][2]["entries"] == []
    assert pages["confirmed-empty"][2]["entries"] == []
    assert pages["confirmed-empty"][2]["legacyConversationId"] is None
    assert pages["queue-fallback"][2]["recordAvailable"] is False
    assert pages["queue-fallback"][2]["entries"]
    assert pages["queue-fallback-empty"][2]["recordAvailable"] is False
    assert pages["queue-fallback-empty"][2]["entries"] == []
    assert pages["queue-fallback-empty"][2]["legacyConversationId"] is None
    assert "m9" in _ids(pages["body-omitted"][2])
    return pages


def _arguments(pair: Pair, who: str, conversation: str) -> tuple[str, ...]:
    """The command line reading *conversation* as *who*: the owner, or an agent by address."""

    if who == OWNER:
        return ("history", "--conversation", conversation)
    return ("history", "--conversation", conversation, "--on-behalf-of", pair.address(who))


def _answers(conversation: str, page: dict[str, Any]) -> dict[str, Any]:
    answers: dict[str, Any] = {"conversations.history": page}
    if conversation.startswith("g."):
        answers["conversations.get"] = {"ok": True, "conversationId": conversation}
    return answers


def _run(
    pair: Pair, monkeypatch: pytest.MonkeyPatch, conversation: str, page: dict[str, Any], who: str
) -> tuple[Any, Any]:
    """The human page and the ``--json`` page the CLI prints for *page*."""

    answers = _answers(conversation, page)
    record(monkeypatch, answers)
    human = invoke(*_arguments(pair, who, conversation))
    record(monkeypatch, answers)
    return human, invoke(*_arguments(pair, who, conversation), "--json")


STATES = [
    ("direct-default-page-syncing", (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("direct-first-packet-syncing", (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("group-first-packet-syncing", (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("group-empty-range-syncing", (SYNCING,), (EMPTY, UNAVAILABLE)),
    ("queue-fallback", (UNAVAILABLE,), (SYNCING, EMPTY)),
    ("queue-fallback-empty", (UNAVAILABLE,), (SYNCING, EMPTY)),
    ("confirmed-empty", (EMPTY,), (SYNCING, UNAVAILABLE)),
]


@pytest.mark.parametrize(("state", "spoken", "unspoken"), STATES, ids=[state[0] for state in STATES])
def test_the_human_page_names_its_state_and_no_other(
    pages: dict[str, State],
    pair: Pair,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    spoken: tuple[str, ...],
    unspoken: tuple[str, ...],
) -> None:
    who, conversation, page = pages[state]

    human, machine = _run(pair, monkeypatch, conversation, page, who)

    assert human.exit_code == 0, human.output
    for words in spoken:
        assert words in human.stdout, human.stdout
    for words in unspoken:
        assert words not in human.stdout, human.stdout
    assert machine.exit_code == 0, machine.output
    assert json.loads(machine.stdout) == page


NOTICED = [("direct-first-packet-syncing", SYNCING), ("queue-fallback", UNAVAILABLE)]


@pytest.mark.parametrize(("state", "notice"), NOTICED, ids=[state[0] for state in NOTICED])
def test_the_confirmed_entries_are_shown_beside_the_notice(
    pages: dict[str, State], pair: Pair, monkeypatch: pytest.MonkeyPatch, state: str, notice: str
) -> None:
    """A partial page keeps every confirmed entry and adds its notice."""

    who, conversation, page = pages[state]
    shown = [item["messageId"] for item in page["entries"]]
    assert shown

    human, _machine = _run(pair, monkeypatch, conversation, page, who)

    assert human.exit_code == 0, human.output
    assert notice in human.stdout, human.stdout
    assert len(human.stdout.splitlines()) > len(shown)
    for message_id in shown:
        assert message_id in human.stdout, human.stdout


def test_a_group_first_packet_shows_the_directory_and_says_syncing(
    pages: dict[str, State], pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    who, group, page = pages["group-first-packet-syncing"]

    human, _machine = _run(pair, monkeypatch, group, page, who)

    assert human.exit_code == 0, human.output
    assert 'op created the group "release"' in human.stdout
    assert "op added alpha" in human.stdout and "op added beta" in human.stdout
    assert SYNCING in human.stdout and EMPTY not in human.stdout


def test_an_entry_recorded_without_its_body_says_why(
    pages: dict[str, State], pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    who, conversation, page = pages["body-omitted"]

    human, machine = _run(pair, monkeypatch, conversation, page, who)

    assert machine.exit_code == 0, machine.output
    assert json.loads(machine.stdout) == page
    assert json.loads(machine.stdout)["entries"][0]["bodyOmitted"] == "redacted"
    assert human.exit_code == 0, human.output
    assert OMITTED in human.stdout, human.stdout


@pytest.mark.parametrize("state", ["confirmed-empty", "group-empty-range-syncing"])
def test_an_empty_page_from_an_older_daemon_stays_unknown(
    pages: dict[str, State], pair: Pair, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    who, conversation, page = pages[state]
    older = {key: value for key, value in page.items() if key != "pageCompleteness"}

    human, _machine = _run(pair, monkeypatch, conversation, older, who)

    assert human.exit_code == 0, human.output
    assert older["entries"] == []
    assert EMPTY not in human.stdout, human.stdout
    assert SYNCING not in human.stdout, human.stdout
    assert UNAVAILABLE not in human.stdout, human.stdout
