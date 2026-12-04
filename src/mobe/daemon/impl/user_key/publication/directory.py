"""No production path or unsigned compatibility publisher.

U2 local verification does not authorize issuance, renewal or publication.
"""
from mobe.identity import UserKey
from mobe.kernel import ipc_errors


def publish():
    raise UserKey.Error(ipc_errors.USER_KEY_UNBOUND)
