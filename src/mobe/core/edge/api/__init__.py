"""Public operations of the daemon request edge."""

__all__ = ["invoke_registered_request"]


def invoke_registered_request(app, method, params):
    """Invoke a registered daemon request with the catalog's validation."""
    from .request_catalog import METHOD_REGISTRY

    return METHOD_REGISTRY.invoke(app, method, params)
