"""provider_availability_contract: selection scenarios."""

from __future__ import annotations
import pytest
from mobe.core.domain.messaging.dispatch import matrix
from mobe.identity import RuntimeCapability

from .support import (
    _EXPECTED_SELECTION_CALL_SITES,
    _dead_run,
    _owner_key,
    _capability_store,
    _selection_call_sites,
)


_SELECTION_SOURCE_MOVES = {
    "daemon/impl/application/actors/routines.py": "core/app/application/actors/routines.py",
    "daemon/impl/application/workflows.py": "core/app/application/workflows.py",
    "daemon/impl/pac/actors/coordinator/types.py": "core/domain/pac/actors/coordinator/types.py",
    "shell/impl/cli/commands/workflow/internal/dispatch.py": "cli/commands/workflow/internal/dispatch.py",
}


def test_pc1_every_selection_reader_is_covered():
    """Coverage table for the negative claim.

    Mutation contract: adding a production caller of ``resolve`` (or an alias)
    anywhere under ``src/mobe`` makes this test red until the new entry is
    accounted for.
    """

    expected = set()
    for site in _EXPECTED_SELECTION_CALL_SITES:
        path, symbol = site.split(":", 1)
        expected.add(f"{_SELECTION_SOURCE_MOVES[path]}:{symbol}")

    assert _selection_call_sites() == expected


@pytest.mark.parametrize("tier", ["fast", "strong", "super"])
def test_pc1_selection_reads_no_runtime_fact(monkeypatch, tier):
    """No probe, no capability read, and the declared head wins every time.

    Mutation contract: restoring the old ``if observed.status ==
    "unavailable": continue`` / first-live branch makes this red on the spy
    (the profile read) or on the selected candidate.
    """

    monkeypatch.setattr(
        matrix,
        "recorded_capabilities",
        lambda: pytest.fail("selection read the recorded capabilities"),
    )
    monkeypatch.setattr(
        "mobe.core.runtime.harness.probe._subprocess_runner",
        lambda *_: pytest.fail("selection probed a harness"),
    )
    choice = matrix.resolve(tier)
    assert choice.selected == matrix.TIERS[tier][0]
    assert choice.probed is False
    assert choice.readings == ()
    from mobe.cli.runtime.entry import _workflow_tier_launches
    from mobe.core.app.application.workflows import _exact_tier_launches
    from mobe.core.domain.pac.contracts.workflow import launch

    for tier_launches in (_workflow_tier_launches(), _exact_tier_launches()):
        planned = launch({"tier": tier}, "workflow.launch", tier_launches=tier_launches)
        assert (planned["harness"], planned["provider"], planned["model"]) == choice.selected
    minimum = matrix.resolve_minimum_tier(tier)
    assert minimum.selected == matrix.minimum_pool(tier)[0]


def test_pc1_diagnosis_cannot_feed_selection():
    """``--probe`` readings are returned and read by nothing else.

    Mutation contract: wiring ``diagnose``'s result into ``resolve`` (or
    caching it as an availability fact) makes this red: the tier that would be
    "dead" is still resolved to its declared head.
    """

    readings = matrix.diagnose("fast", runner=lambda *_: _dead_run())
    assert [r.status for r in readings] == ["unavailable"] * len(matrix.TIERS["fast"])
    assert matrix.resolve("fast").selected == matrix.TIERS["fast"][0]


@pytest.mark.parametrize("tier", ["fast", "strong", "super"])
def test_pc3_marked_head_is_still_selected_and_mark_survives(tier, monkeypatch):
    """The marked candidate is the head of its pool and must still win.

    Mutation contract: restoring only ``if observed.status == "unavailable":
    continue`` makes this red (the selection moves to the second candidate);
    the bytes assertion proves the mark was not deleted to make it pass.
    """

    store = _capability_store()
    head = matrix.TIERS[tier][0]
    store.set(
        _owner_key(),
        RuntimeCapability(
            harness=head.harness,
            provider=head.provider,
            model=head.model,
            status="unavailable",
            reason="usage-limit",
            detail="quota readout",
            probed_at="2026-09-07T00:00:00Z",
        ),
    )
    before = store.path.read_bytes()
    monkeypatch.setattr(
        "mobe.core.runtime.harness.probe._subprocess_runner",
        lambda *_: pytest.fail("selection probed a harness"),
    )

    assert matrix.resolve(tier).selected == head
    assert matrix.resolve_minimum_tier(tier).selected == matrix.minimum_pool(tier)[0]
    # The mark is still written and still readable: it is diagnostic data now,
    # not a gate, and deleting it is not how this contract is satisfied.
    assert store.path.read_bytes() == before
    readings = matrix.diagnose(
        tier, capabilities=store.list(_owner_key()), runner=lambda *_: _dead_run()
    )
    assert readings[0].diagnostic_mark is not None
    # No probe happened above, so the diagnosis is the only thing that talked
    # to the provider; selection did not.
    assert matrix.resolve(tier).readings == ()


def test_pc3_all_marked_pool_still_resolves():
    """A fully marked pool has no fallback to reach: the head is launched."""

    store = _capability_store()
    tier = "super"
    for candidate in matrix.TIERS[tier]:
        store.set(
            _owner_key(),
            RuntimeCapability(
                harness=candidate.harness,
                provider=candidate.provider,
                model=candidate.model,
                status="unavailable",
                reason="usage-limit",
                probed_at="2026-09-07T00:00:00Z",
            ),
        )
    assert matrix.resolve(tier).selected == matrix.TIERS[tier][0]
    assert (
        matrix.resolve_minimum_tier("strong").selected
        == matrix.minimum_pool("strong")[0]
    )
