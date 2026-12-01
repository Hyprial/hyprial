"""A successful history read makes the same record visible to the warm list."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from hyprial.daemon.impl.application.messaging.inbox_surface.history import _MessageHistoryMixin
from hyprial.daemon.impl.conversations import ConversationDocuments
from hyprial.daemon.impl.conversations.keys import direct_key
from hyprial.daemon.impl.conversations.record.contracts import RecordEntry, conversation_cell_id
from hyprial.daemon.impl.delivery.ports import SOURCE_INBOX, SOURCE_SENDER_COPY
from hyprial.daemon.impl.orgfs.api import OrgFsError
from hyprial.kernel import ORGFS_CONTENT_PENDING, canonical_agent_uri

OWNER = "user:op"
SENDER = canonical_agent_uri("op", "node-1", "alpha")
RECIPIENT = canonical_agent_uri("op", "node-1", "beta")


class _Reader(_MessageHistoryMixin):
    owner = OWNER
    _conversation_documents: ConversationDocuments
    _conversation_documents_for: SimpleNamespace
    _inbox = SimpleNamespace(
        conversation_groups=lambda *_args: (),
        conversation_messages=lambda *_args, **_kwargs: (),
    )

    def __init__(self, state_dir: Path, placement: SimpleNamespace):
        self.state_dir = state_dir
        self._conversation_placement = placement

    def _history_caller(self, method, params, trusted_origin):
        return SimpleNamespace(subject=SENDER)

    def _consumer_read_keys(self, participant):
        assert participant == SENDER
        return (SENDER,)


@pytest.mark.parametrize("scenario", ["pending-then-readable", "readable-then-cached", "version-changed"])
def test_history_is_visible_to_warm_list(tmp_path, monkeypatch, record_property, scenario):
    conversation = "conv-two-node"
    pair = direct_key(SENDER, RECIPIENT)
    assert pair is not None
    cell = conversation_cell_id(OWNER, pair.id, conversation)

    def message_rows(position):
        message_id = f"m{position}"
        body = f"body {message_id}".encode()
        return "".join(
            RecordEntry(
                key=f"{source}:{position}:{message_id}", source=source, position=position,
                message_id=message_id, conversation_id=conversation, thread_id=pair.id, cell_id=cell,
                sender=SENDER, recipient=RECIPIENT, intent="request", created_at_ms=position,
                recorded_at_ms=position, payload_sha256=hashlib.sha256(body).hexdigest(), body=body,
            ).to_line()
            for source in (SOURCE_SENDER_COPY, SOURCE_INBOX)
        )

    segment = message_rows(1)
    path = f"cells/conversation/{cell}/rec-node-a/0.jsonl"
    node = SimpleNamespace(kind="doc", path=path, version="v1")
    joined = False
    listed_versions = []
    facade_reads = []

    def listdir(space, prefix, *, recursive):
        assert space == "home" and recursive
        assert path.startswith(prefix + "/")
        listed_versions.append(node.version)
        return (node,)

    def read_text(space, key):
        assert (space, key) == ("home", path)
        if scenario == "pending-then-readable" and not facade_reads:
            facade_reads.append(ORGFS_CONTENT_PENDING)
            raise OrgFsError(ORGFS_CONTENT_PENDING, {})
        if scenario == "version-changed":
            if not facade_reads:
                facade_reads.append("v2")
                return segment, "v2"
            facade_reads.append("v3")
            return segment + message_rows(2), "v3"
        facade_reads.append(node.version)
        return segment, node.version

    facade = SimpleNamespace(listdir=listdir, read_text=read_text)
    placement = SimpleNamespace(
        read_fs=lambda: facade,
        read_spaces=lambda fs, authority: ("home",) if joined else (),
    )
    reader = _Reader(tmp_path, placement)
    cold = reader._ipc_conversations_list("conversations.list", {})
    documents = reader._conversation_documents
    swept_at = documents._swept_at
    assert swept_at is not None
    monkeypatch.setattr(documents, "_clock", lambda: swept_at)
    joined = True
    after_join = reader._ipc_conversations_list("conversations.list", {})
    assert cold["recordAvailable"] is after_join["recordAvailable"] is True
    assert cold["conversations"] == after_join["conversations"] == []
    assert documents.listings == documents.reads == 0

    read_segment = documents._full_segment
    logical_reads = []

    def observe_segment(fs, space, key, version):
        assert fs is facade
        reads_before = documents.reads
        entries = read_segment(fs, space, key, version)
        ids = None if entries is None else sorted({entry.message_id for entry in entries})
        logical_reads.append((space, key, version, ids, documents.reads - reads_before))
        return entries

    monkeypatch.setattr(documents, "_full_segment", observe_segment)
    markers = dict(documents._markers)
    history = reader._ipc_conversations_history("conversations.history", {"conversationId": cell})
    before_list = (documents.listings, documents.reads)
    page = reader._ipc_conversations_list("conversations.list", {})
    after_list = (documents.listings, documents.reads)

    history_messages = [(entry["messageId"], entry["createdAtMs"]) for entry in history["entries"]]
    cells = [head["conversationId"] for head in page["conversations"]]
    list_messages = [(head["lastMessageId"], head["lastMessageAtMs"]) for head in page["conversations"]]
    full_version = documents._full[("home", path)][0]
    light_version = documents._light[("home", path)][0]
    same_documents = reader._conversation_documents is documents
    same_placement = reader._conversation_documents_for is reader._conversation_placement is placement
    record_property("warm_list_observation", json.dumps({
        "cell": cell, "history_messages": history_messages, "list_cells": cells,
        "list_messages": list_messages,
        "history_available": history["recordAvailable"], "list_available": page["recordAvailable"],
        "listed_versions": listed_versions, "segment_reads": logical_reads, "facade_reads": facade_reads,
        "full_version": full_version, "light_version": light_version,
        "markers_before": markers, "markers_after": documents._markers,
        "sweep_before": swept_at, "sweep_after": documents._swept_at,
        "counters_before_list": before_list, "counters_after_list": after_list,
        "same_documents": same_documents, "same_placement": same_placement,
    }, sort_keys=True))

    segment_key = ("home", path, "v1")
    if scenario == "pending-then-readable":
        assert logical_reads == [(*segment_key, None, 1), (*segment_key, ["m1"], 1)]
        assert facade_reads == [ORGFS_CONTENT_PENDING, "v1"]
    elif scenario == "readable-then-cached":
        assert logical_reads == [(*segment_key, ["m1"], 1), (*segment_key, ["m1"], 0)]
        assert facade_reads == ["v1"]
    else:
        assert logical_reads == [(*segment_key, ["m1"], 1), (*segment_key, ["m1", "m2"], 1)]
        assert facade_reads == ["v2", "v3"]
    assert same_documents and same_placement
    assert documents._markers == markers == {}
    assert documents._swept_at == swept_at
    assert listed_versions == ["v1"]
    assert after_list == before_list == (1, len(facade_reads))
    assert history["recordAvailable"] is page["recordAvailable"] is True
    expected_messages = [("m1", 1), ("m2", 2)] if scenario == "version-changed" else [("m1", 1)]
    assert history_messages == expected_messages
    assert cells == [cell]
    assert list_messages == expected_messages[-1:]
    assert full_version == light_version == facade_reads[-1]
