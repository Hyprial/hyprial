"""Public operations of the daemon request edge."""

__all__ = ["invoke_registered_request", "invoke_member_report"]


def invoke_member_report(reports, method, params, *, require_handshake=False):
    from .request_catalog.agent.member import HANDSHAKE, REPORT_REGISTRY
    from mobe.kernel import DaemonRequestError, ipc_errors

    if not isinstance(method, str):
        raise DaemonRequestError(ipc_errors.INVALID_REQUEST, "Member report method must be a string")
    if require_handshake:
        binding = REPORT_REGISTRY.get(method)
        if binding is None or binding.handler is not HANDSHAKE.handler:
            raise DaemonRequestError(ipc_errors.CALLER_NOT_AUTHORIZED, "Replacement reporter must handshake")
    return REPORT_REGISTRY.invoke(reports, method, params, trusted_message_origin="member-relay")


def invoke_registered_request(app, method, params):
    """Invoke a registered daemon request with the catalog's validation."""
    from .request_catalog import METHOD_REGISTRY

    return METHOD_REGISTRY.invoke(app, method, params)
