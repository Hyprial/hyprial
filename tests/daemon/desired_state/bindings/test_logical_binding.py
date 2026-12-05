"""The binding and its durable receipt preserve the exact logical selection."""

import pytest

from mobe.core.runtime.agent.desired_state.bindings.models import ModelBindingError
from mobe.core.runtime.agent.desired_state.store import DesiredStateStore


@pytest.mark.parametrize("first_is_logical", [True, False])
def test_new_and_pre_cutover_formats_require_separate_homes(tmp_path, first_is_logical):
    from mobe.core.runtime.agent.desired_state.bindings.models import Configuration
    from .test_transactions import candidate as legacy_candidate

    store = DesiredStateStore(tmp_path / "desired.json").model_binding_store
    old = legacy_candidate()
    new = {
        "schemaVersion": 2,
        "model": "group/work",
        "harness": "pi",
        "mode": "headless",
        "intentDigest": "a" * 64,
    }
    with pytest.raises(ModelBindingError):
        Configuration.from_json(new)
    first, second = (new, old) if first_is_logical else (old, new)
    receipt = store.prepare("one", "member", "one", 0, first)
    with pytest.raises(ModelBindingError, match="binding-format"):
        store.prepare("two", "other", "two", 0, second)
    assert store.status("one", "member").pending == receipt
    assert not store.status("two", "other").operations


def test_logical_binding_and_receipt_roundtrip_without_authentication(tmp_path):
    store = DesiredStateStore(tmp_path / "desired.json")
    candidate = {
        "schemaVersion": 2,
        "harness": "pi",
        "mode": "headless",
        "model": "group/work",
        "intentDigest": "a" * 64,
    }
    args = ("a.fixture", "member", "operation", 0, candidate)
    prepared = store.model_binding_store.prepare(*args)
    done = store.model_binding_store.finalize(*args[:3], prepared.request_digest, 0)
    reopened = DesiredStateStore(store.legacy_path)
    assert reopened.model_binding_store.prepare(*args) == done
    binding = reopened.model_binding_store.status(*args[:2]).binding
    assert binding.configuration.to_json() == done.candidate.to_json() == candidate
    assert reopened.load().model_bindings == (binding,)
    for change in (
        {"schemaVersion": 3},
        {"connectionRef": "ref"},
        {"model": " group/work"},
    ):
        with pytest.raises(ModelBindingError):
            reopened.model_binding_store.prepare(
                *args[:2], "next", 1, candidate | change
            )
