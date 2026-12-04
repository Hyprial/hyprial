"""Preserve the recorded UUID seed keys for call sites moved by #163."""

from random import Random

import pytest

from tests.support.golden.app import SeededUuid4

_RECORDED_UUID_SITES = {
    "mobe.core.app.lifecycle.observation.projection:LifecycleObservationProjection.publish": (
        "mobe.daemon.impl.lifecycle.observation.projection:LifecycleObservationProjection.publish"
    ),
    "mobe.core.domain.cells.kinds.agent.registry._base:Agent.minted": (
        "mobe.identity.impl.agents.registry._base:Agent.minted"
    ),
    "mobe.core.domain.pac.graphs.edits:create_graph": (
        "mobe.daemon.impl.pac.graphs.edits:create_graph"
    ),
    "mobe.core.domain.pac.workflows.graphs:compile_workflow_in_transaction": (
        "mobe.daemon.impl.pac.workflows.graphs:compile_workflow_in_transaction"
    ),
    "mobe.core.domain.pac.workflows.runtime.core:_GraphWorkflowServiceCore._request": (
        "mobe.daemon.impl.pac.workflows.runtime.core:_GraphWorkflowServiceCore._request"
    ),
}


@pytest.fixture(autouse=True)
def preserve_recorded_uuid_seeds(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = SeededUuid4._stream

    def recorded_stream(seeded: SeededUuid4, site: str) -> Random:
        return stream(seeded, _RECORDED_UUID_SITES.get(site, site))

    monkeypatch.setattr(SeededUuid4, "_stream", recorded_stream)
