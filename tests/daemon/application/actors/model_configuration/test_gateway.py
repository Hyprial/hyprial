"""S1 uses an isolated Cell and durable store with a deterministic provider port."""

import pytest

from mobe.core.app.application.model_binding.configure.service import gateway_binding
from mobe.core.runtime.agent.interface import logical_configuration
from mobe.core.runtime.ports import ModelExecution, ModelProviderError
from mobe.kernel import DaemonRequestError
from .test_coordinator import setup as setup


class Provider:
    def __init__(self):
        self.models = ("group/work", "group/other")
        self.lookups = 0
        self.on_prepare = None

    def list_models(self):
        self.lookups += 1
        if self.models is None:
            raise ModelProviderError("gateway_offline")
        return self.models

    def prepare_model(self, model_id):
        if model_id not in self.list_models():
            raise ModelProviderError("model_not_found")
        if self.on_prepare:
            self.on_prepare()
        return ModelExecution(model_id, "http://127.0.0.1:9876")


@pytest.fixture
def gateway(setup):
    app, agent, _, _, _ = setup
    app.owner = agent.owner = "alice"
    agent.uri = "member"
    app.model_provider = Provider()
    runtime, models = gateway_binding(
        app, {"name": agent.actor}, supports=lambda h, m: (h, m) == ("pi", "headless")
    )
    selection = logical_configuration(
        "member", {"model": "group/work", "mode": "headless", "harness": "pi"}
    )
    return runtime, models, app.model_provider, selection


@pytest.mark.parametrize(("change", "code"), [
    ({"connectionRef": "old"}, "MODEL_CONFIGURATION_INVALID"),
    ({"model": "group/work\n"}, "MODEL_CONFIGURATION_INVALID"),
    ({"mode": "interactive"}, "MODEL_COMBINATION_UNSUPPORTED"),
])
def test_invalid_or_unsupported_selection_precedes_directory_io(gateway, change, code):
    runtime, _, provider, _ = gateway
    selection = {"harness": "pi", "model": "group/work", "mode": "headless"} | change
    with pytest.raises(DaemonRequestError) as exc:
        runtime.configure_selection("create", 0, 1, selection)
    assert exc.value.code == code
    assert provider.lookups == 0
    assert not runtime.status().operations


def test_directory_checked_before_prepare_and_final_receipt_replays_offline(gateway):
    runtime, models, provider, selection = gateway
    provider.models = ()
    with pytest.raises(DaemonRequestError) as exc:
        runtime.configure("create", 0, 1, selection)
    assert exc.value.code == "TARGET_NOT_FOUND"
    assert not runtime.status().operations
    provider.models = (selection.model,)
    result = runtime.configure_selection(
        "create",
        0,
        1,
        {
            "harness": "pi",
            "mode": "headless",
            "model": selection.model,
        },
    )
    provider.models = None
    lookups = provider.lookups
    assert runtime.configure("create", 0, 1, selection) == result
    assert provider.lookups == lookups
    with pytest.raises(DaemonRequestError) as exc:
        models.prepare_launch(runtime, result.binding_ref, 1)
    assert exc.value.code == "SERVICE_UNAVAILABLE"


def test_recovery_compares_exact_model_and_rechecks_revision_after_gateway_io(gateway):
    runtime, models, provider, selection = gateway
    first = runtime.configure("create", 0, 1, selection)
    provider.models = ("new-member", selection.model)
    execution = models.prepare_launch(
        runtime, first.binding_ref, 1, resume_model=selection.model
    )
    assert execution.model_id == selection.model
    with pytest.raises(DaemonRequestError) as exc:
        models.prepare_launch(runtime, first.binding_ref, 1, resume_model="new-member")
    assert exc.value.code == "MODEL_RESUME_MISMATCH"
    provider.models = ("new-member",)
    with pytest.raises(DaemonRequestError) as exc:
        models.prepare_launch(
            runtime, first.binding_ref, 1, resume_model=selection.model
        )
    assert exc.value.code == "TARGET_NOT_FOUND"
    provider.models = (selection.model,)
    provider.on_prepare = lambda: runtime.configure("again", 1, 2, selection)
    with pytest.raises(DaemonRequestError, match="revision-mismatch"):
        models.prepare_launch(runtime, first.binding_ref, 1)
    provider.on_prepare = None
    assert (
        models.prepare_launch(
            runtime, first.binding_ref, 2, resume_model=selection.model
        )
        == execution
    )


def test_cancel_prepared_selection_offline_and_cleanup_blocks_launch(
    gateway, monkeypatch
):
    runtime, models, provider, selection = gateway
    with monkeypatch.context() as patch:

        def interrupted(*args):
            raise OSError("interrupted before finalize")

        patch.setattr(runtime.store, "finalize", interrupted)
        with pytest.raises(DaemonRequestError, match="state-unreadable"):
            runtime.configure("create", 0, 1, selection)
    provider.models = None
    assert runtime.cancel("create", 0).phase == "cancelled"
    assert runtime.cell.read()[1] == {"kind": "claude"}
    provider.models = (selection.model,)
    op = runtime.configure("new", 0, runtime.cell.read()[0].revision, selection)
    runtime.store.mark_cleanup(runtime.agent_id, "entity", "attempt")
    with pytest.raises(DaemonRequestError, match="destroy-cleanup-pending"):
        models.prepare_launch(runtime, op.binding_ref, 1)
