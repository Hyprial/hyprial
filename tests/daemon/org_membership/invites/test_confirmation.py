"""Explicit org join preserves declared wire errors."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from mobe.core.edge.api.request_catalog import METHOD_REGISTRY
from mobe.identity import decode_invite
from mobe.kernel import DaemonRequestError, MethodError, validate_method_spec


def test_method_spec_can_preserve_legacy_orgfs_error_spelling():
    template = METHOD_REGISTRY.get("hosts").spec
    validate_method_spec(replace(template, errors=(MethodError("no-holder-online"),)))


@pytest.mark.parametrize("code", ["mixedCase", "bad/code", "bad code", ""])
def test_method_spec_still_rejects_malformed_error_codes(code):
    template = METHOD_REGISTRY.get("hosts").spec
    with pytest.raises(ValueError):
        validate_method_spec(replace(template, errors=(MethodError(code),)))


def test_join_is_declared_and_preserves_invalid_invite_error(monkeypatch):
    from mobe.core.domain.cells.kinds.org.network import ipc

    monkeypatch.setattr(ipc, "_join_and_settle", lambda app, link: decode_invite(link))
    assert "org.join" in METHOD_REGISTRY.names
    with pytest.raises(DaemonRequestError) as error:
        METHOD_REGISTRY.invoke(SimpleNamespace(), "org.join", {"link": "v2.invalid"})
    assert error.value.code == "INVITE_MALFORMED"


@pytest.mark.parametrize("code", ["no-holder-online", "not-a-member", "AUTHORITY_UNREACHABLE"])
def test_join_errors_keep_their_published_codes(monkeypatch, code):
    from mobe.core.domain.cells.kinds.org.network import ipc
    from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError
    from mobe.core.edge.adapters.storage.replicated_spaces.api import OrgFsError

    def fail(app, link):
        if code.isupper():
            raise OrgNetworkError(code, "unavailable")
        raise OrgFsError(code, {"spaceId": "space-acme"})

    monkeypatch.setattr(ipc, "_join_and_settle", fail)
    with pytest.raises(DaemonRequestError) as error:
        METHOD_REGISTRY.invoke(SimpleNamespace(), "org.join", {"link": "v2.payload"})
    assert error.value.code == code
    if not code.isupper():
        assert error.value.data == {"spaceId": "space-acme"}
