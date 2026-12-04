"""The pure default-conversation id and its endpoint keys (plan slice C1).

The literal ids below pin the formula: a change of tag, framing, hash,
encoding or a key rule moves every default conversation and must fail here
first.

Decision (2026-12-03, product rename): the derived ids in this file were
recorded again. The seed tags hold the product name and changed with it, by
owner ruling (the derivation seeds follow the rename as a breaking migration,
R2). Each new value had to agree between two sources: the renamed
derivation, and a standard-library reference that had first reproduced
every previous value from the source before the rename. The framing and
the formulas did not change. The record of the re-recording is in the
module docstring of ``tests/daemon/conversations/keys/test_frozen_keys.py``.
Every pinned ``dc.`` id changed: each is a hash of the seed tag and the two endpoint keys.
"""

from __future__ import annotations

import pytest

from mobe.core.domain.messaging.conversations.ids import (
    DEFAULT_CONVERSATION_PREFIX,
    default_conversation_id,
    default_conversation_seed,
    endpoint_key,
)
from mobe.core.domain.messaging.conversations.keys import direct_endpoint
from mobe.kernel import (
    DISPATCH_SERVICE_ACTOR_NAME,
    TURN_HOOKS_ACTOR_NAME,
    canonical_agent_uri,
)

ALPHA = canonical_agent_uri("op", "node-1", "alpha")
BETA = canonical_agent_uri("op", "node-1", "beta")
DISPATCH = canonical_agent_uri("op", "node-1", DISPATCH_SERVICE_ACTOR_NAME)
HOOKS = canonical_agent_uri("op", "node-1", TURN_HOOKS_ACTOR_NAME)

AGENT_ID = "a.b4kuo3kxusjtp6ug25qzqycshe"
PEER_ID = "a.xs3h24k2eippf7faqsx4qzxfdi"


def pair_id(a: str, b: str) -> str:
    return default_conversation_id(endpoint_key(a), endpoint_key(b))


PINNED = (
    (
        canonical_agent_uri("op", "node-1", AGENT_ID),
        canonical_agent_uri("op", "node-1", PEER_ID),
        "dc.zvki2ym3gsnwlmy7oq6cdadyqi",
    ),
    (canonical_agent_uri("op", "node-1", AGENT_ID), "user:op", "dc.5c6td3acmf3wvxstfndgx7vuye"),
    (ALPHA, BETA, "dc.g2w6yfpuf6etbe23dt2z5qoqdy"),
    (ALPHA, "user:op", "dc.274nyuw5e3t2r2mjhevbzyqpse"),
    ("user:op", "user:ann", "dc.qvmcpyb4ozxjhc5azsi4fqll6i"),
    (DISPATCH, ALPHA, "dc.rbs6omxlp5lwdw56jn3xd4fyce"),
    (HOOKS, ALPHA, "dc.6xclusy2j6gli67hjbipydwe5e"),
    ("adapter:lark:golden-lark", ALPHA, "dc.baq5qs5rk77gmrrcfizdsebi7i"),
    (ALPHA, "route:golden-lark:group", "dc.gt6doehi3uv5jjd7gllui7pd3m"),
    ("adapter:op:node-1:lark", ALPHA, "dc.fxx4uopv5ljfe7k5jscsgzjh34"),
    (ALPHA, ALPHA, "dc.5mtrbzp7ksw475h3qfo2w6kqnu"),
    ("system:watchdog", "worker", "dc.toas5qj6i6usdz7zr7hqqaptxy"),
    ("", "", "dc.skjc5rnf6pnhh7woorhv2bnh74"),
)


@pytest.mark.parametrize(("a", "b", "expected"), PINNED)
def test_the_id_of_each_address_kind_is_pinned_and_symmetric(
    a: str, b: str, expected: str
) -> None:
    assert pair_id(a, b) == expected
    assert pair_id(b, a) == expected


def test_every_pinned_pair_has_its_own_id_of_one_shape() -> None:
    ids = [expected for _, _, expected in PINNED]
    assert len(set(ids)) == len(ids)
    for value in ids:
        assert value.startswith(DEFAULT_CONVERSATION_PREFIX)
        body = value[len(DEFAULT_CONVERSATION_PREFIX):]
        assert len(body) == 26
        assert set(body) <= set("abcdefghijklmnopqrstuvwxyz234567")


@pytest.mark.parametrize(
    ("legacy", "current"),
    (
        ("channel:op:node-1:lark", "adapter:op:node-1:lark"),
        ("channel:lark:golden-lark", "adapter:lark:golden-lark"),
    ),
)
def test_the_retired_channel_prefix_is_not_read_as_adapter(
    legacy: str, current: str
) -> None:
    assert endpoint_key(legacy) == legacy
    assert pair_id(legacy, ALPHA) != pair_id(current, ALPHA)


@pytest.mark.parametrize(
    "address",
    (
        ALPHA,
        DISPATCH,
        "user:op",
        "adapter:op:node-1:lark",
    ),
)
def test_a_key_that_is_an_address_agrees_with_thread_endpoints(address: str) -> None:
    endpoint = direct_endpoint(address)
    assert endpoint is not None
    assert endpoint_key(address) == endpoint.uri


@pytest.mark.parametrize(
    ("owner", "machine"),
    (("op", "node-2"), ("op", "laptop"), ("ann", "node-1"), ("ann", "elsewhere")),
)
def test_an_id_form_agent_keeps_its_conversations_under_another_address(
    owner: str, machine: str
) -> None:
    here = canonical_agent_uri("op", "node-1", AGENT_ID)
    moved = canonical_agent_uri(owner, machine, AGENT_ID)
    peer = canonical_agent_uri("op", "node-1", PEER_ID)

    assert endpoint_key(here) == endpoint_key(moved) == AGENT_ID
    for other in (peer, "user:op", "route:golden-lark:group", ALPHA):
        assert pair_id(here, other) == pair_id(moved, other) == pair_id(other, moved)
    moved_peer = canonical_agent_uri(owner, machine, PEER_ID)
    assert pair_id(here, peer) == pair_id(moved, moved_peer)


def test_a_name_form_agent_is_keyed_by_its_full_address() -> None:
    """A name cannot be mapped to its id without the hosting node's registry."""

    assert endpoint_key(ALPHA) == ALPHA
    elsewhere = canonical_agent_uri("op", "node-2", "alpha")
    assert pair_id(ALPHA, BETA) != pair_id(elsewhere, BETA)
    id_form = canonical_agent_uri("op", "node-1", AGENT_ID)
    assert pair_id(ALPHA, BETA) != pair_id(id_form, BETA)


@pytest.mark.parametrize(
    "address",
    ("agent:op:node-1:a.short", "agent:op:node-1:A.B4KUO3KXUSJTP6UG25QZQYCSHE", AGENT_ID),
)
def test_only_an_exact_id_segment_of_an_agent_address_is_an_id_key(
    address: str,
) -> None:
    assert endpoint_key(address) == address


@pytest.mark.parametrize(
    "address",
    ("alpha", "Agent:op:node-1:alpha", " user:op", "agent:op:node-1", "system:x", ""),
)
def test_an_address_without_a_canonical_form_is_used_exactly(address: str) -> None:
    assert endpoint_key(address) == address
    assert address.encode() in default_conversation_seed(endpoint_key(address), BETA)


def test_addresses_are_not_folded_into_each_other() -> None:
    assert pair_id("user:op", ALPHA) != pair_id("user:OP", ALPHA)
    assert pair_id(ALPHA, BETA) != pair_id(ALPHA, "user:op")


def test_the_seed_is_length_framed_so_a_boundary_shift_changes_the_id() -> None:
    assert default_conversation_seed("ab", "c") != default_conversation_seed("a", "bc")
    assert default_conversation_id("ab", "c") != default_conversation_id("a", "bc")


@pytest.mark.parametrize("value", (None, 7, b"agent", "\ud800", "x" * 70_000))
def test_the_function_is_total(value: object) -> None:
    derived = pair_id(value, ALPHA)  # type: ignore[arg-type]
    assert derived.startswith(DEFAULT_CONVERSATION_PREFIX)
    assert derived == pair_id(ALPHA, value)  # type: ignore[arg-type]
    assert default_conversation_id(value, ALPHA) == derived  # type: ignore[arg-type]
