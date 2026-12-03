"""``conversations.history`` on a second node while the record is still syncing.

Ruling ``docs/design/conversation-history-first-read-2026-12-01.md``: a
node that joined its owner's home has the catalog at once and the content
later, so the first read of a conversation may meet a segment it knows of
but cannot read yet.  The daemon answers what it has confirmed and says
whether that page can be confirmed complete (``pageCompleteness``).

Decision notes (2026-12-01, first read):

- Two real OrgFS nodes of one owner (``support.start_pair``).  Node A
  writes with the real ``SegmentStore`` and ``GroupLog``; node B is a
  golden daemon whose conversation placement reads B's OrgFS runtime.
- The pending state is made by a delivery gate, not by timing.  B joins
  and waits until every document's content is local; the gate then answers
  ``ORGFS_CONTENT_PENDING`` for the named segment paths until it is
  released.  A read that meets the gate is therefore pending for as long
  as the test wants, which a real sync cannot promise (it delivers a few
  milliseconds after the join).
- The gate raises exactly what the facade raises for a document whose
  content has not arrived, on both ``read_text`` and ``read_text_snapshot``,
  so no reader can tell it from the real thing.  A test that never saw the
  gate refuse has proven nothing about the pending path, so each one
  asserts the refusals.  The same gate can fail a read with another OrgFS
  error instead (``broken``), which makes a record read error.
- Two segments of one document are two writer ids: both append paths write
  only their own writer's tail segment.  The segment that carries the
  confirmed metadata and the segment that is held are therefore written by
  different writers, under the real append discipline.
- The reader daemon mints agents in id form, because a group's members
  must be ``a.<id>`` ids.  A direct cell is therefore derived from the
  daemon's own agent addresses and its entries name those addresses.
- A group's ``created`` and ``member-added`` are written by node A naming
  the id the reader daemon minted, so the reader is a current member.
- Who may stand for "a member who sees a page still syncing" is decided by
  the fold, not by the test: ``conversations.members.remove`` never removes
  a manager and a manager never leaves
  (``tests/daemon/conversations/groups/test_group_model.py``), so the
  creator's standing survives any entry a held segment may carry.  An
  ordinary member can be removed by exactly such an entry: while a segment
  is held that member's standing is unknown, not confirmed.  The positive
  group cases are therefore read by the creator; an ordinary member is the
  negative case, with the held segment carrying his removal.  An unknown
  standing is never asserted to be a refusal: the assertion is that
  nothing restricted is revealed and that, once the log is complete again,
  the answer follows the standing the complete log shows.
- The same page a real daemon answered is handed to the real CLI command
  with only the daemon request port replaced, so the CLI cases read what
  the daemon really says, not a hand-written copy of it.
- ``known_cells`` is asserted at one unchanged clock: an answer that only
  becomes right once 30 seconds pass is not the contract.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from hyprial.daemon.impl.application import DaemonRequestError
from hyprial.daemon.impl.composition.conversations import compose_conversation_recorder
from hyprial.daemon.impl.composition.conversations.placement import (
    OwnerHomeGroupPlacement,
    OwnerHomePlacement,
)
from hyprial.daemon.impl.conversations import ConversationDocuments, SegmentStore
from hyprial.daemon.impl.conversations.document import SWEEP_S
from hyprial.daemon.impl.conversations.groups import (
    CLASS_INTERACTION,
    CLASS_SYSTEM,
    EVENT_CREATED,
    EVENT_MEMBER_ADDED,
    EVENT_MEMBER_REMOVED,
    GroupEntry,
    GroupLog,
    GroupMember,
    SystemEvent,
)
from hyprial.daemon.impl.conversations.keys import direct_key
from hyprial.daemon.impl.orgfs.api import OrgFsError
from hyprial.daemon.impl.request_catalog import METHOD_REGISTRY
from hyprial.kernel import ORGFS_CONTENT_PENDING, mint_group_id, parse_agent_uri
from tests.daemon.conversations.document.document_support import cell_of, ids
from tests.daemon.conversations.two_node.support import (
    NODE_A,
    OWNER,
    Node,
    announce_until_held,
    close,
    content_arrived,
    entry,
    start_pair,
)
from tests.support.golden.app import SESSIONS, golden_daemon as golden_daemon

LEGACY = "conv-first-read"
COMPLETE = "complete"
SYNCING = "syncing"
UNKNOWN = "unknown"
AT = 1_800_000_000_000
PEER_WRITER = "node-x"
UNAVAILABLE = "unavailable"


class Gate:
    """In front of node B's facade: it holds, breaks or passes each document read."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.held: set[str] = set()
        self.broken: set[str] = set()
        self.refused: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _check(self, path: str) -> None:
        if path in self.held:
            self.refused.append(path)
            raise OrgFsError(ORGFS_CONTENT_PENDING, {"message": "segment still syncing"})
        if path in self.broken:
            self.refused.append(path)
            raise OrgFsError(UNAVAILABLE, {"message": "segment cannot be read"})

    def read_text(self, space: str, path: str) -> Any:
        self._check(path)
        return self.inner.read_text(space, path)

    def read_text_snapshot(self, space: str, path: str) -> Any:
        self._check(path)
        return self.inner.read_text_snapshot(space, path)

    def hold(self, path: str) -> str:
        """The gate refuses *path* as pending from now on; returns it for the release."""

        self.held.add(path)
        return path

    def release(self, path: str) -> None:
        self.held.discard(path)

    def break_(self, path: str) -> str:
        """The gate fails *path* with a read error from now on; returns it for the repair."""

        self.broken.add(path)
        return path

    def repair(self, path: str) -> None:
        self.broken.discard(path)

    def since(self, mark: int) -> list[str]:
        """The paths refused since *mark*."""

        return self.refused[mark:]


@dataclass
class Pair:
    """Node B as the reading daemon, node A as the writing peer, and the gate."""

    a: Node
    b: Node
    gate: Gate
    app: Any
    clock_ms: Any
    home: str
    delivered: bool = False

    def deliver(self) -> str:
        """Node B joins node A's home and waits until every document's content is local."""

        assert self.delivered is False, "deliver after every write and before the gate holds"
        self.delivered = True
        announce_until_held(self.a, self.home, self.b)
        self.b.fs.join(self.home)
        content_arrived(self.b, self.home)
        return self.home

    def invoke(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        return METHOD_REGISTRY.invoke(self.app, method, params, trusted_message_origin="ipc")

    def history(self, who: str, conversation: str, **params: Any) -> dict[str, Any]:
        return self.invoke("conversations.history", {**self.caller(who), "conversationId": conversation, **params})

    def group(self, who: str, conversation: str) -> dict[str, Any]:
        return self.invoke("conversations.get", {**self.caller(who), "conversationId": conversation})

    def refused(self, method: str, who: str, conversation: str) -> DaemonRequestError:
        """The error ``method`` raises for *who* about one conversation."""

        with pytest.raises(DaemonRequestError) as raised:
            self.invoke(method, {**self.caller(who), "conversationId": conversation})
        return raised.value

    def listed(self, who: str) -> dict[str, Any]:
        return self.invoke("conversations.list", {**self.caller(who), "kinds": ["direct", "group"]})

    def listed_ids(self, who: str) -> set[str]:
        return {head["conversationId"] for head in self.listed(who)["conversations"]}

    def caller(self, who: str) -> dict[str, str]:
        if who == OWNER:
            return {"from": OWNER}
        if who in SESSIONS:
            return {"from": self.address(who), "sessionRef": SESSIONS[who]}
        return {"from": who}

    def address(self, name: str) -> str:
        return str(self.app.agents.require(name).uri)

    def agent_id(self, name: str) -> str:
        parsed = parse_agent_uri(self.address(name))
        assert parsed is not None
        return parsed[2]

    def send(self, sender: str, recipient: str, key: str) -> str:
        """A real ``message.send`` on the reader daemon; the recorder is not running."""

        answer = self.app.handle(
            "message.send",
            {
                **self.caller(sender),
                "to": [recipient],
                "summary": f"summary {key}",
                "message": f"body {key}",
                "conversationId": LEGACY,
                "idempotencyKey": f"key-{key}",
            },
        )
        self.clock_ms.advance(5)
        return str(answer["messageId"])


@pytest.fixture(autouse=True)
def isolated_orgfs_environment(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """An isolated home that exists: the CLI reads reach the replaced request port."""

    (tmp_path / "home").mkdir(mode=0o700)
    (tmp_path / "state").mkdir(mode=0o700)
    monkeypatch.setenv("HYPRIAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HYPRIAL_PEER_DISCOVERY", "0")


@pytest.fixture
def pair(tmp_path, golden_daemon, monkeypatch) -> Iterator[Pair]:
    """Two nodes of one owner; B is a golden daemon reading through the gate, not joined yet.

    A test writes on node A, then calls ``deliver`` once: B joins the home
    and waits for every document's content.  Only after that may the gate
    hold or break a segment, so "held" never depends on when a real sync
    delivers.
    """

    _bus, a, b = start_pair(tmp_path)
    daemon = golden_daemon(id_form=True, user_agent=True)
    gate = Gate(b.fs)
    runtime = SimpleNamespace(facade=gate, close=lambda: None)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(daemon.app, "_require_orgfs_runtime", lambda: runtime)
            patch.setattr(daemon.app, "_orgfs_runtime", runtime)
            assert compose_conversation_recorder(
                daemon.app, fs=gate, start=False, clock_ms=daemon.clock.ms
            ) is not None
            home = a.write_space()
            assert home is not None
            yield Pair(
                a=a, b=b, gate=gate, app=daemon.app, clock_ms=daemon.clock,
                home=home,
            )
    finally:
        close(b, a)


def _direct_pair(pair: Pair, alpha: str, beta: str) -> tuple[str, str]:
    """The direct cell of the reader's two agents, and the thread its entries name."""

    thread = direct_key(alpha, beta)
    assert thread is not None
    return cell_of(alpha, beta, LEGACY), thread.id


def _lines(cell: str, thread: str, alpha: str, beta: str, *messages: tuple[str, int]) -> list[Any]:
    """One sender-copy record line per ``(message id, at ms)`` from *alpha* to *beta*."""

    return [
        entry(cell, message_id, at_ms, sender=alpha, recipient=beta,
              conversation_id=LEGACY, thread_id=thread)
        for message_id, at_ms in messages
    ]


def _write_direct(pair: Pair, cell: str, entries: list[Any], writer: str) -> None:
    SegmentStore(
        fs=lambda: pair.a.fs, space_for=lambda _owner: pair.home, writer=writer
    ).append(OWNER, cell, entries, 0)


def _record_segment(cell: str, writer: str) -> str:
    return f"cells/conversation/{cell}/rec-{writer}/000000.jsonl"


def _write_group(pair: Pair, group: str, entries: list[GroupEntry], writer: str) -> None:
    placement = OwnerHomePlacement(
        SimpleNamespace(
            _require_orgfs_runtime=lambda: SimpleNamespace(facade=pair.a.fs),
            _orgfs_runtime=SimpleNamespace(facade=pair.a.fs),
        ),
        fs=pair.a.fs,
    )
    GroupLog(placement=OwnerHomeGroupPlacement(placement, OWNER), writer=writer).append(
        group, entries
    )


def _group_segment(group: str, writer: str) -> str:
    return f"conversations/{group}/log-{writer}/000000.jsonl"


def _new_group(label: str) -> str:
    return str(mint_group_id(label.encode()))


def _member(member_id: str, name: str, *, at: int, manager: bool, address: str | None) -> GroupMember:
    return GroupMember(
        member_id=member_id, kind="user" if manager else "agent", display_name=name,
        manager=manager, joined_at_ms=at, added_by=OWNER, address=address,
    )


def _system(group: str, entry_id: str, at: int, event: SystemEvent) -> GroupEntry:
    return GroupEntry(
        entry_id=entry_id, conversation_id=group, message_class=CLASS_SYSTEM, sender=OWNER,
        created_at_ms=at, recorded_at_ms=at, writer=NODE_A, system=event,
    )


def _opening_ids(pair: Pair) -> list[str]:
    """The ids of the ``created`` and two ``member-added`` entries ``_opening`` writes."""

    return ["e-created", _added_id(pair, "alpha"), _added_id(pair, "beta")]


def _message(group: str, entry_id: str, at: int, text: str, *, writer: str) -> GroupEntry:
    body = text.encode()
    return GroupEntry(
        entry_id=entry_id, conversation_id=group, message_class=CLASS_INTERACTION, sender=OWNER,
        created_at_ms=at, recorded_at_ms=at, writer=writer, intent="request", summary=text,
        body=body, payload_sha256=hashlib.sha256(body).hexdigest(),
    )


def _opening(pair: Pair, group: str, members: tuple[str, ...] = ("alpha", "beta")) -> list[GroupEntry]:
    """``created`` by the owner, then one ``member-added`` per named agent."""

    entries = [_system(group, "e-created", AT, SystemEvent(
        EVENT_CREATED, OWNER, _member(OWNER, "op", at=AT, manager=True, address=None), "release",
    ))]
    for index, name in enumerate(members, start=1):
        member_id = pair.agent_id(name)
        entries.append(_system(group, f"e-added-{member_id}", AT + index, SystemEvent(
            EVENT_MEMBER_ADDED, member_id,
            _member(member_id, name, at=AT + index, manager=False, address=pair.address(name)),
            None,
        )))
    return entries


def _added_id(pair: Pair, name: str) -> str:
    return f"e-added-{pair.agent_id(name)}"


class Direct:
    """One direct conversation of the reader's ``alpha`` and ``beta`` agents."""

    def __init__(self, pair: Pair) -> None:
        self.pair = pair
        self.alpha = pair.address("alpha")
        self.beta = pair.address("beta")
        self.cell, self.thread = _direct_pair(pair, self.alpha, self.beta)

    def write(self, message_id: str, at: int, writer: str) -> None:
        _write_direct(
            self.pair, self.cell,
            _lines(self.cell, self.thread, self.alpha, self.beta, (message_id, at)), writer,
        )

    def segment(self, writer: str) -> str:
        return _record_segment(self.cell, writer)


def _ids(page: dict[str, Any]) -> list[str]:
    return [item["messageId"] for item in page["entries"]]


def _listed(page: dict[str, Any], conversation: str) -> dict[str, Any] | None:
    return next((head for head in page["conversations"] if head["conversationId"] == conversation), None)


def test_a_direct_conversation_whose_later_segment_is_held_says_syncing(pair: Pair) -> None:
    """AC1 (direct): the real first packet, no cursor, while the segment with ``m1`` syncs.

    The first packet is the whole tail the caller opens the conversation
    with.  What it has confirmed it answers; the same request again, with
    the very same parameters, has ``m1`` once the segment is released.
    """

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))
    same_page: dict[str, Any] = {"mode": "tail"}

    first = pair.history("alpha", direct.cell, **same_page)
    listed = pair.listed("alpha")

    assert held in pair.gate.refused
    assert first["recordAvailable"] is True
    assert ids(first) == ["seed"]
    assert first["legacyConversationId"] == LEGACY
    assert first["pageCompleteness"] == SYNCING
    assert listed["recordAvailable"] is True
    assert _listed(listed, direct.cell) is not None

    pair.gate.release(held)
    same_again = pair.history("alpha", direct.cell, **same_page)

    assert first["mode"] == same_again["mode"] == "tail"
    assert ids(same_again) == ["seed", "m1"]
    assert same_again["pageCompleteness"] == COMPLETE


def test_a_group_whose_message_segment_is_held_is_enterable_and_says_syncing(pair: Pair) -> None:
    """AC1 (group): the real first packet, no cursor, with its message segment still syncing.

    The directory is enterable: the list names the group with its title and
    members.  Its first page holds the membership entries and no message,
    and says so as syncing rather than as an empty history.  The same
    request again has ``m1`` once the segment is released.
    """

    group = _new_group("first-read-group")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "m1", AT + 10, "hello", writer=PEER_WRITER)], PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, PEER_WRITER))
    same_page: dict[str, Any] = {"mode": "tail"}
    opening = _opening_ids(pair)

    listed = pair.listed(OWNER)
    first = pair.history(OWNER, group, **same_page)

    assert held in pair.gate.refused
    assert _listed(listed, group) == {
        "conversationId": group, "legacyConversationId": group, "kind": "group", "title": "release",
        "memberCount": 3, "messages": 0, "lastMessageId": None,
        "lastMessageAtMs": AT + 2, "messageClass": "interaction",
    }
    assert first["recordAvailable"] is True
    assert _ids(first) == opening
    assert [item for item in first["entries"] if item["messageClass"] == "interaction"] == []
    assert first["pageCompleteness"] == SYNCING

    pair.gate.release(held)
    same_again = pair.history(OWNER, group, **same_page)

    assert first["mode"] == same_again["mode"] == "tail"
    assert _ids(same_again) == [*opening, "m1"]
    assert same_again["pageCompleteness"] == COMPLETE


def test_a_group_whose_created_segment_is_held_is_not_found_and_not_listed(pair: Pair) -> None:
    """AC1 (group): the tree names the group, but ``created`` itself has not arrived."""

    group = _new_group("first-read-created-held")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "m1", AT + 10, "hello", writer=PEER_WRITER)], PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, NODE_A))

    error = pair.refused("conversations.history", OWNER, group)
    listed = pair.listed(OWNER)

    assert held in pair.gate.refused
    assert error.code == "CONVERSATION_NOT_FOUND"
    assert error.data == {"conversationId": group}
    assert _listed(listed, group) is None

    pair.gate.release(held)
    after = pair.history(OWNER, group)

    assert _listed(pair.listed(OWNER), group) is not None
    assert [item["messageId"] for item in after["entries"]] == [*_opening_ids(pair), "m1"]
    assert after["pageCompleteness"] == COMPLETE


def test_a_direct_conversation_without_confirmed_metadata_is_not_revealed(pair: Pair) -> None:
    """AC1 (direct): only the space tree names the cell and the caller's queue is empty."""

    direct = Direct(pair)
    direct.write("m1", AT, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))

    first = pair.history("alpha", direct.cell)
    listed = pair.listed("alpha")

    assert held in pair.gate.refused
    assert first["entries"] == []
    assert first["recordAvailable"] is True
    assert first["legacyConversationId"] is None
    assert first["pageCompleteness"] == COMPLETE
    assert SYNCING not in json.dumps(first)
    assert _listed(listed, direct.cell) is None


def _reader_documents(pair: Pair) -> ConversationDocuments:
    """The daemon's own read model, as ``conversations.list`` built and left it."""

    assert pair.listed("alpha")["recordAvailable"] is True
    documents = pair.app._conversation_documents
    assert isinstance(documents, ConversationDocuments)
    return documents


def test_read_cell_reports_the_entries_it_has_and_what_is_still_pending(pair: Pair) -> None:
    """``read_cell`` answers the confirmed entries and names the segment still syncing."""

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))
    documents = _reader_documents(pair)

    read = documents.read_cell(direct.cell)

    assert held in pair.gate.refused
    assert [item.message_id for item in read.entries] == ["seed"]
    assert read.pending is True

    pair.gate.release(held)
    after = documents.read_cell(direct.cell)

    assert [item.message_id for item in after.entries] == ["seed", "m1"]
    assert after.pending is False


def test_read_cell_is_not_pending_for_a_conversation_whose_every_segment_is_local(pair: Pair) -> None:
    """Nothing held: the same reader says so, which tells a stuck ``True`` from a real one."""

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    documents = _reader_documents(pair)

    read = documents.read_cell(direct.cell)

    assert pair.gate.refused == []
    assert [item.message_id for item in read.entries] == ["seed", "m1"]
    assert read.pending is False


def test_a_released_segment_is_known_again_without_waiting_for_the_sweep(pair: Pair) -> None:
    """``known_cells`` retries a segment it last met pending, at once and not after ``SWEEP_S``.

    The clock is never moved by the test.  The read taken while the gate
    was shut is the control: the same clock, the same reader, and ``m1``
    unknown, so ``m1`` becoming known is the retry and not a second sweep.
    """

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))
    documents = _reader_documents(pair)
    clock = documents._clock
    while_held = documents.known_cells()

    assert held in pair.gate.refused
    assert [item.message_id for item in while_held[direct.cell]] == ["seed"]

    pair.gate.release(held)
    released = documents.known_cells()

    assert documents._clock is clock
    assert documents._swept_at is not None
    assert clock() - documents._swept_at < SWEEP_S
    assert [item.message_id for item in released[direct.cell]] == ["seed", "m1"]


def _reader_group_log(pair: Pair) -> GroupLog:
    """The reader daemon's group log over the same placement its requests read."""

    return GroupLog(
        placement=OwnerHomeGroupPlacement(pair.app._conversation_placement, OWNER), writer="reader",
    )


def test_read_status_reports_the_entries_it_has_and_what_is_still_pending(pair: Pair) -> None:
    """``GroupLog.read_status`` answers the confirmed entries and names a pending segment."""

    group = _new_group("first-read-read-status")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "m1", AT + 10, "hello", writer=PEER_WRITER)], PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, PEER_WRITER))

    read = _reader_group_log(pair).read_status(group)

    assert held in pair.gate.refused
    assert [item.entry_id for item in read.entries] == _opening_ids(pair)
    assert read.pending is True

    pair.gate.release(held)
    after = _reader_group_log(pair).read_status(group)

    assert [item.entry_id for item in after.entries] == [*_opening_ids(pair), "m1"]
    assert after.pending is False


def test_an_earlier_message_still_syncing_is_missed_by_paging_after_the_head(pair: Pair) -> None:
    """AC2 (direct): ``m2`` is visible, the earlier ``m1`` is held; only the same page again has it."""

    direct = Direct(pair)
    direct.write("m1", AT, PEER_WRITER)
    direct.write("m2", AT + 10, NODE_A)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))
    same_page: dict[str, Any] = {"mode": "tail", "limit": 10}

    first = pair.history("alpha", direct.cell, **same_page)

    assert held in pair.gate.refused
    assert first["mode"] == "tail"
    assert ids(first) == ["m2"]
    assert first["headCursor"] is not None
    assert first["pageCompleteness"] == SYNCING

    pair.gate.release(held)
    forward = pair.history("alpha", direct.cell, mode="after", cursor=first["headCursor"], limit=10)
    again = pair.history("alpha", direct.cell, **same_page)

    assert forward["entries"] == []
    assert [item["messageId"] for item in again["entries"]] == ["m1", "m2"]
    assert again["pageCompleteness"] == COMPLETE


def test_a_group_message_still_syncing_is_missed_by_paging_after_the_head(pair: Pair) -> None:
    """AC2 (group): ``m2`` is visible, the earlier ``m1`` is held; only the same page again has it."""

    group = _new_group("first-read-paging")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "m1", AT + 10, "one", writer=PEER_WRITER)], PEER_WRITER)
    _write_group(pair, group, [_message(group, "m2", AT + 20, "two", writer="node-y")], "node-y")
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, PEER_WRITER))
    opening = _opening_ids(pair)
    same_page: dict[str, Any] = {"mode": "tail", "limit": 10}

    first = pair.history(OWNER, group, **same_page)

    assert held in pair.gate.refused
    assert _ids(first) == [*opening, "m2"]
    assert first["headCursor"] is not None
    assert first["pageCompleteness"] == SYNCING

    pair.gate.release(held)
    forward = pair.history(OWNER, group, mode="after", cursor=first["headCursor"], limit=10)
    again = pair.history(OWNER, group, **same_page)

    assert forward["entries"] == []
    assert _ids(again) == [*opening, "m1", "m2"]
    assert again["pageCompleteness"] == COMPLETE


def _another(pair: Pair, first: Direct, peer: str) -> Direct:
    """A second direct conversation of the same reader, with another counterpart."""

    other = Direct(pair)
    other.beta = peer
    other.cell, other.thread = _direct_pair(pair, other.alpha, peer)
    assert other.cell != first.cell
    return other


def test_a_conversation_confirmed_empty_is_complete(pair: Pair) -> None:
    """AC3 (a): the caller's whole visible history is empty and that is confirmed."""

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    quiet = _another(pair, direct, pair.address("gamma"))
    pair.deliver()

    page = pair.history("alpha", quiet.cell)
    listed = pair.listed("alpha")

    assert pair.gate.refused == []
    assert page["entries"] == []
    assert page["recordAvailable"] is True
    assert page["legacyConversationId"] is None
    assert _listed(listed, quiet.cell) is None
    assert page["pageCompleteness"] == COMPLETE


def test_a_group_confirmed_empty_of_messages_is_complete(pair: Pair) -> None:
    """AC3 (a): a group with its membership entries only has a complete history."""

    group = _new_group("first-read-empty-group")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    pair.deliver()

    page = pair.history("alpha", group)

    assert pair.gate.refused == []
    assert _ids(page) == [*_opening_ids(pair)]
    assert page["recordAvailable"] is True
    assert page["pageCompleteness"] == COMPLETE


def test_a_record_read_error_answers_from_the_queue_and_is_not_syncing(pair: Pair) -> None:
    """AC3 (b): the record cannot be read; the queue answers and nothing says syncing."""

    direct = Direct(pair)
    sent = [pair.send("alpha", direct.beta, "q1"), pair.send("beta", direct.alpha, "q2")]
    direct.write("seed", AT, NODE_A)
    pair.deliver()
    broken = pair.gate.break_(direct.segment(NODE_A))

    page = pair.history("alpha", direct.cell)
    listed = pair.listed("alpha")

    assert broken in pair.gate.refused
    assert page["recordAvailable"] is False
    assert listed["recordAvailable"] is False
    assert "seed" not in ids(page)
    assert sorted(ids(page)) == sorted(sent)
    assert [item["message"] for item in page["entries"]] == ["body q1", "body q2"]
    assert page["legacyConversationId"] == LEGACY
    assert page["pageCompleteness"] == UNKNOWN
    assert SYNCING not in json.dumps(page)

    pair.gate.repair(broken)
    after = pair.history("alpha", direct.cell)

    assert after["recordAvailable"] is True
    assert sorted(ids(after)) == sorted([*sent, "seed"])
    assert after["pageCompleteness"] == COMPLETE


def test_a_record_read_error_for_an_empty_queue_is_unknown_not_complete(pair: Pair) -> None:
    """AC3 (b): the record cannot be read and the queue holds nothing: neither empty nor syncing."""

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    pair.deliver()
    pair.gate.break_(direct.segment(NODE_A))

    page = pair.history("beta", direct.cell)

    assert direct.segment(NODE_A) in pair.gate.refused
    assert page["entries"] == []
    assert page["recordAvailable"] is False
    assert page["legacyConversationId"] is None
    assert page["pageCompleteness"] == UNKNOWN


def test_a_direct_message_recorded_without_its_body_names_why(pair: Pair) -> None:
    """AC3 (c): a placeholder entry is a known message with ``bodyOmitted`` and no body."""

    direct = Direct(pair)
    [placeholder] = _lines(direct.cell, direct.thread, direct.alpha, direct.beta, ("m1", AT + 10))
    direct.write("seed", AT, NODE_A)
    _write_direct(pair, direct.cell, [placeholder.placeholder("redacted")], PEER_WRITER)
    pair.deliver()

    page = pair.history("alpha", direct.cell)
    [omitted] = [item for item in page["entries"] if item["messageId"] == "m1"]

    assert pair.gate.refused == []
    assert ids(page) == ["seed", "m1"]
    assert omitted["message"] == ""
    assert omitted["bodyOmitted"] == "redacted"
    assert page["recordAvailable"] is True
    assert page["pageCompleteness"] == COMPLETE


def test_a_group_message_recorded_without_its_body_names_why(pair: Pair) -> None:
    """AC3 (c): a group entry stored as a placeholder keeps its position and says why."""

    group = _new_group("first-read-omitted-group")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    placeholder = dataclasses.replace(
        _message(group, "m9", AT + 10, "", writer=PEER_WRITER),
        body=b"", body_omitted="too-large",
    )
    _write_group(pair, group, [placeholder], PEER_WRITER)
    pair.deliver()

    page = pair.history("alpha", group)
    [omitted] = [item for item in page["entries"] if item["messageId"] == "m9"]

    assert pair.gate.refused == []
    assert _ids(page) == [*_opening_ids(pair), "m9"]
    assert omitted["message"] == ""
    assert omitted["bodyOmitted"] == "too-large"
    assert page["pageCompleteness"] == COMPLETE


def test_a_caller_outside_a_syncing_direct_conversation_learns_nothing_of_it(pair: Pair) -> None:
    """AC3 (d): an authenticated caller who is not a party sees no existence and no sync state."""

    direct = Direct(pair)
    direct.write("seed", AT, NODE_A)
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))

    outsider = pair.history("gamma", direct.cell)
    owner = pair.history(OWNER, direct.cell)
    listed_gamma = pair.listed("gamma")
    listed_owner = pair.listed(OWNER)

    assert held in pair.gate.refused
    assert outsider["entries"] == []
    assert outsider["recordAvailable"] is True
    assert outsider["legacyConversationId"] is None
    assert outsider["pageCompleteness"] == COMPLETE
    assert SYNCING not in json.dumps(outsider)
    assert owner["entries"] == []
    assert owner["pageCompleteness"] == COMPLETE
    assert _listed(listed_gamma, direct.cell) is None
    assert _listed(listed_owner, direct.cell) is None


def test_a_non_member_of_a_syncing_group_is_refused_as_a_non_member(pair: Pair) -> None:
    """AC3 (d): membership is checked first; a non-member learns nothing, not even that it syncs."""

    group = _new_group("first-read-non-member")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [_message(group, "m1", AT + 10, "hello", writer=PEER_WRITER)], PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, PEER_WRITER))

    refused = pair.refused("conversations.history", "gamma", group)
    refused_get = pair.refused("conversations.get", "gamma", group)
    member = pair.history(OWNER, group)

    assert held in pair.gate.refused
    assert refused.code == "CONVERSATION_NOT_MEMBER"
    assert refused.data == {"conversationId": group}
    assert (refused_get.code, refused_get.data) == (refused.code, refused.data)
    assert group not in pair.listed_ids("gamma")
    assert _ids(member) == [*_opening_ids(pair)]
    assert member["pageCompleteness"] == SYNCING


def _standing(pair: Pair, who: str, group: str) -> tuple[object, object, bool]:
    """What ``history``, ``get`` and ``list`` each answer *who* about one group.

    A refusal is ``(code, data)``; anything else is the answer itself.
    """

    answers: list[object] = []
    for method in ("conversations.history", "conversations.get"):
        try:
            answers.append(pair.invoke(method, {**pair.caller(who), "conversationId": group}))
        except DaemonRequestError as error:
            answers.append((error.code, error.data))
    return answers[0], answers[1], group in pair.listed_ids(who)


def _kept_secret(pair: Pair) -> tuple[str, ...]:
    """What only a current member of the group may see: its title, another member, its messages."""

    return ("release", "private", '"m1"', _added_id(pair, "beta"), "beta")


def test_a_member_removed_by_a_held_segment_is_not_confirmed_while_it_is_held(pair: Pair) -> None:
    """AC3 (d): the held segment carries ``alpha``'s removal, so his standing is unknown meanwhile.

    While the segment is held nothing of the group may reach him through
    ``history``, ``get`` or ``list``: not its title, members, messages, nor
    the entries that name other members.  How the daemon words a standing it
    cannot confirm is its own choice, so no particular refusal is asserted.
    Once the log is whole again he is the non-member the complete log says.
    """

    group = _new_group("first-read-held-removal")
    _write_group(pair, group, _opening(pair, group), NODE_A)
    _write_group(pair, group, [
        _system(group, "removed", AT + 10, SystemEvent(EVENT_MEMBER_REMOVED, pair.agent_id("alpha"))),
    ], PEER_WRITER)
    _write_group(pair, group, [_message(group, "m1", AT + 20, "private", writer="node-y")], "node-y")
    pair.deliver()
    held = pair.gate.hold(_group_segment(group, PEER_WRITER))
    secrets = _kept_secret(pair)

    creator = pair.history(OWNER, group)
    while_held = _standing(pair, "alpha", group)
    pair.gate.release(held)
    once_whole = _standing(pair, "alpha", group)

    assert held in pair.gate.refused
    assert while_held[2] is False
    for answer in while_held[:2]:
        assert all(secret not in json.dumps(answer, sort_keys=True) for secret in secrets), answer
    not_member = ("CONVERSATION_NOT_MEMBER", {"conversationId": group})
    assert once_whole == (not_member, not_member, False)
    assert _ids(creator) == [*_opening_ids(pair), "m1"]
    assert creator["pageCompleteness"] == SYNCING
    assert pair.history(OWNER, group)["pageCompleteness"] == COMPLETE


class HeldElsewhere:
    """Another direct conversation and another group, each with a segment the gate holds."""

    def __init__(self, pair: Pair, reader: Direct) -> None:
        self.direct = _another(pair, reader, pair.address("gamma"))
        self.direct.write("x1", AT, PEER_WRITER)
        self.group = _new_group("first-read-held-elsewhere")
        _write_group(pair, self.group, _opening(pair, self.group), NODE_A)
        _write_group(
            pair, self.group, [_message(self.group, "g1", AT + 10, "held", writer=PEER_WRITER)],
            PEER_WRITER,
        )

    def hold(self, pair: Pair) -> None:
        pair.gate.hold(self.direct.segment(PEER_WRITER))
        pair.gate.hold(_group_segment(self.group, PEER_WRITER))


def test_another_conversation_still_syncing_does_not_reach_this_one(pair: Pair) -> None:
    """AC3 (e): a pending segment elsewhere leaves this direct conversation and this group complete."""

    reader = Direct(pair)
    reader.write("seed", AT, NODE_A)
    elsewhere = HeldElsewhere(pair, reader)
    clean = _new_group("first-read-clean-group")
    _write_group(pair, clean, _opening(pair, clean), NODE_A)
    pair.deliver()
    elsewhere.hold(pair)

    listed = pair.listed("alpha")
    this_direct = pair.history("alpha", reader.cell)
    this_group = pair.history(OWNER, clean)
    that_group = pair.history(OWNER, elsewhere.group)

    assert elsewhere.direct.segment(PEER_WRITER) in pair.gate.refused
    assert _group_segment(elsewhere.group, PEER_WRITER) in pair.gate.refused
    assert listed["recordAvailable"] is True
    assert ids(this_direct) == ["seed"]
    assert this_direct["recordAvailable"] is True
    assert this_direct["pageCompleteness"] == COMPLETE
    assert _ids(this_group) == [*_opening_ids(pair)]
    assert this_group["recordAvailable"] is True
    assert this_group["pageCompleteness"] == COMPLETE
    assert _ids(that_group) == [*_opening_ids(pair)]
    assert that_group["pageCompleteness"] == SYNCING


def test_a_direct_first_packet_is_never_empty_while_its_queue_head_exists(pair: Pair) -> None:
    """The edge of a direct conversation's first packet.

    A direct conversation has confirmed metadata only through a queue head
    or a visible recorded message, and a queue head is a queue row: the
    first packet then carries that row.  So an empty first packet that is
    still syncing cannot be built for a direct conversation without
    deleting queue rows or inventing a directory, and this test pins the
    reason.  For a group it can: its directory is its membership entries,
    which are not messages.
    """

    direct = Direct(pair)
    sent = pair.send("alpha", direct.beta, "q1")
    direct.write("m1", AT + 10, PEER_WRITER)
    pair.deliver()
    held = pair.gate.hold(direct.segment(PEER_WRITER))

    first = pair.history("alpha", direct.cell)
    listed = pair.listed("alpha")

    assert held in pair.gate.refused
    assert ids(first) == [sent]
    assert first["recordAvailable"] is True
    assert first["legacyConversationId"] == LEGACY
    assert _listed(listed, direct.cell) is not None
    assert first["pageCompleteness"] == SYNCING
