"""Organization network services over OrgFS (tailnet cutover §4.3)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobe.core.domain.cells.kinds.org.network.directory import OrgFsDirectoryStore as OrgFsDirectoryStore
    from mobe.core.domain.cells.kinds.org.network.ipc import directory_peers_for_app as directory_peers_for_app
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_create as ipc_org_create
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_delete as ipc_org_delete
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_execute as ipc_org_execute
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_invite as ipc_org_invite
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_join as ipc_org_join
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_leave as ipc_org_leave
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_list as ipc_org_list
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_network as ipc_org_network
    from mobe.core.domain.cells.kinds.org.network.ipc import ipc_org_remove as ipc_org_remove
    from mobe.core.domain.cells.kinds.org.network.ipc import process_leave_requests_for_app as process_leave_requests_for_app
    from mobe.core.domain.cells.kinds.org.network.ipc import publish_self_for_app as publish_self_for_app
    from mobe.core.domain.cells.kinds.org.network.ipc import start_casdoor_membership_sync as start_casdoor_membership_sync
    from mobe.core.domain.cells.kinds.org.network.ipc import stop_casdoor_membership_sync as stop_casdoor_membership_sync
    from mobe.core.domain.cells.kinds.org.network.policy import OrgFsDerivedPolicy as OrgFsDerivedPolicy
    from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkError as OrgNetworkError
    from mobe.core.domain.cells.kinds.org.network.service import OrgNetworkService as OrgNetworkService

_EXPORTS = {
    'OrgFsDirectoryStore': ('mobe.core.domain.cells.kinds.org.network.directory', 'OrgFsDirectoryStore'),
    'directory_peers_for_app': ('mobe.core.domain.cells.kinds.org.network.ipc', 'directory_peers_for_app'),
    'ipc_org_create': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_create'),
    'ipc_org_delete': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_delete'),
    'ipc_org_execute': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_execute'),
    'ipc_org_invite': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_invite'),
    'ipc_org_join': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_join'),
    'ipc_org_leave': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_leave'),
    'ipc_org_list': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_list'),
    'ipc_org_network': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_network'),
    'ipc_org_remove': ('mobe.core.domain.cells.kinds.org.network.ipc', 'ipc_org_remove'),
    'process_leave_requests_for_app': ('mobe.core.domain.cells.kinds.org.network.ipc', 'process_leave_requests_for_app'),
    'publish_self_for_app': ('mobe.core.domain.cells.kinds.org.network.ipc', 'publish_self_for_app'),
    'start_casdoor_membership_sync': ('mobe.core.domain.cells.kinds.org.network.ipc', 'start_casdoor_membership_sync'),
    'stop_casdoor_membership_sync': ('mobe.core.domain.cells.kinds.org.network.ipc', 'stop_casdoor_membership_sync'),
    'OrgFsDerivedPolicy': ('mobe.core.domain.cells.kinds.org.network.policy', 'OrgFsDerivedPolicy'),
    'OrgNetworkError': ('mobe.core.domain.cells.kinds.org.network.service', 'OrgNetworkError'),
    'OrgNetworkService': ('mobe.core.domain.cells.kinds.org.network.service', 'OrgNetworkService'),
}

__all__ = [
    "OrgFsDerivedPolicy",
    "OrgFsDirectoryStore",
    "OrgNetworkError",
    "OrgNetworkService",
    "directory_peers_for_app",
    "ipc_org_create",
    "ipc_org_delete",
    "ipc_org_execute",
    "ipc_org_invite",
    "ipc_org_join",
    "ipc_org_leave",
    "ipc_org_list",
    "ipc_org_network",
    "ipc_org_remove",
    "process_leave_requests_for_app",
    "publish_self_for_app",
    "start_casdoor_membership_sync",
    "stop_casdoor_membership_sync",
]


def __getattr__(name: str):
    try:
        module, symbol = _EXPORTS[name]
    except KeyError:
        raise AttributeError(name) from None
    from importlib import import_module

    value = getattr(import_module(module), symbol)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
