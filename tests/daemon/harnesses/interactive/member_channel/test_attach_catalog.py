from unittest.mock import Mock

import pytest

from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.kernel import DaemonRequestError, ipc_errors


METHOD = "agent.tui.attach"
PARAMS = {"name": "helper", "member": "primary", "previousTerminal": "old-ref"}


@pytest.mark.parametrize(
    "result",
    [
        {"state": "pending"},
        {"state": "ended"},
        {"state": "attach", "terminal": "new-ref"},
    ],
)
def test_operator_attach(result):
    app = Mock()
    app._identity_binding_operator.return_value = (True, 1234)
    app._ipc_agent_tui_attach.return_value = result
    assert (
        METHOD_REGISTRY.invoke(app, METHOD, PARAMS, trusted_message_origin="ipc")
        == result
    )
    app._ipc_agent_tui_attach.assert_called_once_with(PARAMS)
    spec = METHOD_REGISTRY.get(METHOD).spec
    assert spec.audience == ("local-operator",)
    assert not spec.http_exposed


@pytest.mark.parametrize(
    "origin,operator",
    [
        (None, True),
        ("worker", True),
        ("local-gui", True),
        ("local-bootstrap", True),
        ("ipc", False),
    ],
)
def test_attach_refuses_untrusted_origin(origin, operator):
    app = Mock()
    app._identity_binding_operator.return_value = (operator, 1234)
    with pytest.raises(DaemonRequestError) as failure:
        METHOD_REGISTRY.invoke(app, METHOD, PARAMS, trusted_message_origin=origin)
    assert failure.value.code == ipc_errors.CALLER_NOT_AUTHORIZED
    app._ipc_agent_tui_attach.assert_not_called()


@pytest.mark.parametrize(
    "code",
    [ipc_errors.TERMINAL_HOST_UNAVAILABLE, ipc_errors.TERMINAL_SOCKET_PATH_TOO_LONG],
)
def test_attach_preserves_host_failures(code):
    app = Mock()
    app._identity_binding_operator.return_value = (True, 1234)
    app._ipc_agent_tui_attach.side_effect = DaemonRequestError(
        code, "Terminal host unavailable"
    )
    with pytest.raises(DaemonRequestError) as failure:
        METHOD_REGISTRY.invoke(app, METHOD, PARAMS, trusted_message_origin="ipc")
    assert failure.value.code == code


def test_attach_rejects_request_origin_and_private_result_fields():
    app = Mock()
    app._identity_binding_operator.return_value = (True, 1234)
    with pytest.raises(DaemonRequestError) as failure:
        METHOD_REGISTRY.invoke(
            app, METHOD, {**PARAMS, "origin": "ipc"}, trusted_message_origin="ipc"
        )
    assert failure.value.code == ipc_errors.INVALID_ARGUMENT
    app._ipc_agent_tui_attach.assert_not_called()
    app._ipc_agent_tui_attach.return_value = {"state": "pending", "socket": "private"}
    with pytest.raises(DaemonRequestError) as failure:
        METHOD_REGISTRY.invoke(app, METHOD, PARAMS, trusted_message_origin="ipc")
    assert failure.value.code == ipc_errors.DAEMON_ERROR
