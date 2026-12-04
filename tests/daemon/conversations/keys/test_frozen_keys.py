"""Characterization of the conversation-key derivation (T1a step 0, 2026-11-20).

Every literal in this file was produced by the pre-change derivation —
threads.ids, threads.aliases, threads.service.official_agent_address and
conversations.record.contracts — at commit 4f53afe9b049adf6c8b5f0a59376d37e9940e1f4,
via ``uv run python generate_frozen_keys.py`` (worktree root; generator and
output are reproduced in REPORT.md).  The matrix follows plan §3.5.  These
values are the c. ids of existing conversations: any change to a tag, the
framing, the endpoint grammar or the keyed-cell formula must fail here
first (S3a, 2026-11-24, removed the owner binding and its pinned rows on
purpose: a ``user:<owner>`` counterpart is always its own conversation; I4a,
2026-11-24, retired the ``route:`` endpoint, so a route peer has no key and
only a stored stamp still files its rows), and after the derivation moves to conversations.keys
this file must keep passing byte for byte, one line unchanged.

Decision (2026-12-03, product rename): the literals were recorded again.
``DIRECT_SEED_TAG``, the kernel's mint tags and ``PAIR_SEED_TAG`` hold the
product name and changed with it, by owner ruling: the derivation seeds follow
the rename as a breaking migration (R2), so no conversation of the previous
version is read by this one.  The framing, the endpoint grammar and the
keyed-cell formula did not change.  This is the first change to the literals
since the move described above, and it touches only the derived ids, the seed
tag and the ``dc.`` conversation id that the "dc-derived" row names as its
input.  Each new id came from two sources that had to agree: the renamed
derivation, and a standard-library reference that first reproduced every
previous id from the pre-rename source.  Two literals are not expectations and
stayed: ``BOUND_THREAD`` is a stored stamp used as input, and the group id of
letter a to z is only a spelling sample.  The original generator is not in the
repository; the previous ids are those of commit ``0ca475467e``.
"""

from __future__ import annotations


import pytest

from mobe.core.domain.messaging.conversations.keys import (
    direct_key,
    direct_seed,
)
from mobe.core.domain.messaging.conversations.record.contracts import (
    conversation_attribution,
    conversation_cell_id,
    conversation_key,
    conversation_pair_key,
)
from mobe.kernel import (
    is_group_id_segment,
    is_thread_id_segment,
    mint_group_id,
    mint_thread_id,
)

ALPHA = "agent:op:node-1:alpha"
BETA = "agent:op:node-2:beta"
BETA_GOLDEN = "agent:op:node-1:beta"
ALPHA_ID = "agent:op:node-1:a.b4kuo3kxusjtp6ug25qzqycshe"
BETA_ID = "agent:op:node-2:a.xs3h24k2eippf7faqsx4qzxfdi"
USER_OP = "user:op"
USER_ANN = "user:ann"
ROUTE = "route:lark:ops"
ADAPTER4 = "adapter:op:node-1:lark"
CHANNEL4 = "channel:op:node-1:lark"
ADAPTER3 = "adapter:lark:golden-lark"
CHANNEL3 = "channel:lark:golden-lark"
DISPATCH = "agent:op:node-1:dispatch-coordinator"
HOOKS = "agent:op:node-1:_turn-hooks"
SYSTEM = "system:mobe:node-1"
BARE = "alpha"
AUTHORITY = "user:op"
BOUND_THREAD = "t.cr73ph3yqiav6fkikqpv7occla"

ALICE_CHANNEL = "channel:alice:node:alice-squire"
T_ALPHA_BETA = "t.bbrjp4wpov6cdsylxz2q2gnboq"

THREAD_MATRIX = [
    ("agent_pair_name_ab", (ALPHA, BETA)),
    ("agent_pair_name_ba", (BETA, ALPHA)),
    ("agent_pair_id_form", (ALPHA_ID, BETA_ID)),
    ("agent_pair_id_form_reversed", (BETA_ID, ALPHA_ID)),
    ("agent_route", (ALPHA, ROUTE)),
    ("agent_route_reversed", (ROUTE, ALPHA)),
    ("agent_adapter4", (ALPHA, ADAPTER4)),
    ("agent_adapter4_legacy_spelling", (ALPHA, CHANNEL4)),
    ("agent_user_unbound", (ALPHA, USER_OP)),
    ("agent_user_unbound_reversed", (USER_OP, ALPHA)),
    ("reserved_dispatch_agent", (DISPATCH, BETA)),
    ("reserved_hooks_agent", (HOOKS, ALPHA)),
    ("adapter3_agent", (ADAPTER3, ALPHA)),
    ("adapter3_legacy_spelling", (CHANNEL3, ALPHA)),
    ("user_user", (USER_OP, USER_ANN)),
    ("user_route", (USER_OP, ROUTE)),
    ("system_agent", (SYSTEM, ALPHA)),
    ("bare_name_agent", (BARE, ALPHA)),
]

PINNED = {
    "agent_pair_name_ab": (
        ("agent", ALPHA, BETA),
        "t.bbrjp4wpov6cdsylxz2q2gnboq",
        "p.6uf3b26qp5zkj5zizffu4rokti",
        "t.bbrjp4wpov6cdsylxz2q2gnboq",
        "c.74pxwkaqynvqexaboef7ebaorm",
    ),
    "agent_pair_name_ba": (
        ("agent", ALPHA, BETA),
        "t.bbrjp4wpov6cdsylxz2q2gnboq",
        "p.6uf3b26qp5zkj5zizffu4rokti",
        "t.bbrjp4wpov6cdsylxz2q2gnboq",
        "c.74pxwkaqynvqexaboef7ebaorm",
    ),
    "agent_pair_id_form": (
        ("agent", ALPHA_ID, BETA_ID),
        "t.4m7qnog5qa5wmf3k6uaegkq3ze",
        "p.xiafmwbxsbx4oyduncbofbq2na",
        "t.4m7qnog5qa5wmf3k6uaegkq3ze",
        "c.atz6ykgjo6zsb35tmjv5jy6j3u",
    ),
    "agent_pair_id_form_reversed": (
        ("agent", ALPHA_ID, BETA_ID),
        "t.4m7qnog5qa5wmf3k6uaegkq3ze",
        "p.xiafmwbxsbx4oyduncbofbq2na",
        "t.4m7qnog5qa5wmf3k6uaegkq3ze",
        "c.atz6ykgjo6zsb35tmjv5jy6j3u",
    ),
    "agent_route": (None, None, None, None, None),
    "agent_route_reversed": (None, None, None, None, None),
    "agent_adapter4": (
        ("adapter", ALPHA, ADAPTER4),
        "t.cezyyfadwmzc4fvb2nzt4ik7s4",
        "p.zerlzurn2wfvmre4wgugjnwmrm",
        "t.cezyyfadwmzc4fvb2nzt4ik7s4",
        "c.7f76loubodr4mk3eijymcwtldm",
    ),
    "agent_adapter4_legacy_spelling": (None, None, None, None, None),
    "agent_user_unbound": (
        ("user", ALPHA, USER_OP),
        "t.dwlgypurtezqv3znfjwut7ng3m",
        "p.bqldmdvbbatg33jffpkwawgqu4",
        "t.dwlgypurtezqv3znfjwut7ng3m",
        "c.fv5bhb2yehq3qfkejjt2e4sqwm",
    ),
    "agent_user_unbound_reversed": (
        ("user", ALPHA, USER_OP),
        "t.dwlgypurtezqv3znfjwut7ng3m",
        "p.bqldmdvbbatg33jffpkwawgqu4",
        "t.dwlgypurtezqv3znfjwut7ng3m",
        "c.fv5bhb2yehq3qfkejjt2e4sqwm",
    ),
    "reserved_dispatch_agent": (
        None,
        None,
        "p.o5337oleerabcpbzipvmz6e6zi",
        "p.o5337oleerabcpbzipvmz6e6zi",
        "c.qsdif2xpq2qfxeya24q5pyzlde",
    ),
    "reserved_hooks_agent": (
        None,
        None,
        "p.qhi7ikjc5p7cr4v4nefr26brxu",
        "p.qhi7ikjc5p7cr4v4nefr26brxu",
        "c.y5kf377ylm23x2aa4wj7otefzq",
    ),
    "adapter3_agent": (
        None,
        None,
        "p.spfc3lqtqlebhbacycmxstepje",
        "p.spfc3lqtqlebhbacycmxstepje",
        "c.q6tq4oufys42bmzmeztn5jx5k4",
    ),
    "adapter3_legacy_spelling": (None, None, None, None, None),
    "user_user": (
        None,
        None,
        "p.s77regxb6xaoikf35mhi2xjc2y",
        "p.s77regxb6xaoikf35mhi2xjc2y",
        "c.ev4ru4isddqifvcjd36junnonm",
    ),
    "user_route": (None, None, None, None, None),
    "system_agent": (None, None, None, None, None),
    "bare_name_agent": (None, None, None, None, None),
}

CONVERSATION_ID_MATRIX = [
    (None, f"{T_ALPHA_BETA}\0", "c.74pxwkaqynvqexaboef7ebaorm"),
    ("", f"{T_ALPHA_BETA}\0", "c.74pxwkaqynvqexaboef7ebaorm"),
    (
        "dc.g2w6yfpuf6etbe23dt2z5qoqdy",
        f"{T_ALPHA_BETA}\0dc.g2w6yfpuf6etbe23dt2z5qoqdy",
        "c.xs3m2dayq57d4lnehtrz6o7qym",
    ),
    (
        "conv-custom-1",
        f"{T_ALPHA_BETA}\0conv-custom-1",
        "c.eqngow5ns2v2cz4rjweitrowt4",
    ),
    (
        "g.abcdefghijklmnopqrstuvwxyz",
        f"{T_ALPHA_BETA}\0g.abcdefghijklmnopqrstuvwxyz",
        "c.gcd3eeifoah4d4dp5fihkbwpau",
    ),
]

STAMP_MATRIX = [
    (
        "t.2mmfpzailaf25yaccm3ufwx4ae",
        b"cross-node-sender-stamp",
        ALPHA,
        BETA,
        "c.xj7iwgxlk6tyemedcrwi2ltpt4",
    ),
    (
        "t.ca2bmf4he4gqc2kpnkdzpebdtu",
        b"inherited-thread",
        USER_OP,
        ROUTE,
        "c.rgsgc5nl2txehijmvx4aojyxrq",
    ),
]

def _thread_id(a: str, b: str) -> str | None:
    key = direct_key(a, b)
    return None if key is None else key.id


@pytest.mark.parametrize(
    ("name", "pair"), THREAD_MATRIX, ids=[row[0] for row in THREAD_MATRIX]
)
def test_every_pair_pins_its_thread_pair_key_and_cell(name: str, pair: tuple[str, str]) -> None:
    a, b = pair
    fields, thread_id, pair_key, attribution, cell = PINNED[name]

    key = direct_key(a, b)
    found = None if key is None else (key.kind, key.agent, key.counterpart)
    assert found == fields
    assert _thread_id(a, b) == thread_id
    assert conversation_pair_key(a, b) == pair_key
    assert conversation_attribution(_thread_id(a, b), a, b) == attribution
    if attribution is None:
        assert cell is None
        return
    assert is_thread_id_segment(attribution) or attribution.startswith("p.")
    assert conversation_key(attribution, None) == f"{attribution}\0"
    assert conversation_cell_id(AUTHORITY, attribution, None) == cell


def test_the_seed_framing_is_pinned_bytes() -> None:
    key = direct_key(ALPHA, BETA)
    assert key is not None
    assert direct_seed(key) == (
        b"mobe-thread-v1\0"
        + b"\x00\x00\x00\x05agent"
        + len(ALPHA).to_bytes(4, "big")
        + ALPHA.encode()
        + len(BETA).to_bytes(4, "big")
        + BETA.encode()
    )
    assert _thread_id(ALPHA, BETA) == T_ALPHA_BETA


@pytest.mark.parametrize(
    ("conversation_id", "key_bytes", "cell"),
    CONVERSATION_ID_MATRIX,
    ids=["none", "empty", "dc-derived", "caller-custom", "group-spelling"],
)
def test_each_conversation_id_pins_its_keyed_cell(
    conversation_id: str | None, key_bytes: str, cell: str
) -> None:
    assert conversation_key(T_ALPHA_BETA, conversation_id) == key_bytes
    assert conversation_cell_id(AUTHORITY, T_ALPHA_BETA, conversation_id) == cell


def test_none_and_empty_conversation_ids_are_one_conversation() -> None:
    assert conversation_key(T_ALPHA_BETA, None) == conversation_key(T_ALPHA_BETA, "")
    assert conversation_cell_id(AUTHORITY, T_ALPHA_BETA, None) == conversation_cell_id(
        AUTHORITY, T_ALPHA_BETA, ""
    )


@pytest.mark.parametrize(
    ("stamp", "seed", "a", "b", "cell"),
    STAMP_MATRIX,
    ids=["cross-node-sender", "reply-inherited"],
)
def test_a_stored_stamp_wins_over_inference(
    stamp: str, seed: bytes, a: str, b: str, cell: str
) -> None:
    assert mint_thread_id(seed) == stamp
    assert conversation_attribution(stamp, a, b) == stamp
    assert conversation_cell_id(AUTHORITY, stamp, None) == cell


def test_group_ids_never_come_from_this_derivation() -> None:
    group = "g.abcdefghijklmnopqrstuvwxyz"
    assert is_group_id_segment(group)
    assert not is_thread_id_segment(group)
    assert mint_group_id(b"frozen-keys-sample") == "g.thm6zrdblp7fnfi5rhx5v7qzqy"
    thread_ids = [
        pinned[1] for pinned in PINNED.values() if pinned[1] is not None
    ] + [BOUND_THREAD] + [row[0] for row in STAMP_MATRIX]
    for thread_id in thread_ids:
        assert is_thread_id_segment(thread_id)
        assert not is_group_id_segment(thread_id)


def test_literals_already_pinned_elsewhere_in_the_repo_reproduce() -> None:
    assert _thread_id(ALPHA, BETA) == "t.bbrjp4wpov6cdsylxz2q2gnboq"
    adapter_thread = _thread_id("adapter:op:node-1:golden-lark", BETA_GOLDEN)
    assert adapter_thread == "t.6mwhrk7wifkcsalr5simdplxhu"
    assert (
        conversation_cell_id(AUTHORITY, adapter_thread, "lark-conversation-1")
        == "c.3ylujjhrm3pzcbhrhvvezzbax4"
    )
    user_thread = _thread_id(USER_OP, BETA_GOLDEN)
    assert user_thread == "t.jbxrxh7ekcvxvpgspdneovvq34"
    assert (
        conversation_cell_id(AUTHORITY, user_thread, "conv-owner")
        == "c.2spczclfu7wcacve7bwjvnzb6u"
    )


def test_the_frozen_cell_literals_pin_the_record_directory_paths() -> None:
    """Review R2: the frozen ``c.`` literals name the record directories."""

    from mobe.core.domain.messaging.conversations.record.segments import SegmentStore

    store = SegmentStore(fs=lambda: None, space_for=lambda _a: None, writer="node-1")
    default_cell = "c.74pxwkaqynvqexaboef7ebaorm"
    binding_cell = "c.4hpfukhmm5mrwyno7kiaadsnky"
    assert default_cell == conversation_cell_id(AUTHORITY, T_ALPHA_BETA, None)
    assert binding_cell == conversation_cell_id(
        "user:alice", BOUND_THREAD, None
    )
    assert store.directory(default_cell) == (
        f"cells/conversation/{default_cell}/rec-node-1"
    )
    assert store.segment_path(default_cell, 0) == (
        f"cells/conversation/{default_cell}/rec-node-1/000000.jsonl"
    )
    assert store.segment_path(default_cell, 7) == (
        f"cells/conversation/{default_cell}/rec-node-1/000007.jsonl"
    )
    assert store.segment_path(binding_cell, 0) == (
        f"cells/conversation/{binding_cell}/rec-node-1/000000.jsonl"
    )
