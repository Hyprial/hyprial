"""Authenticated HTTP device removal with real OrgFS replicas and a sidecar fixture."""

from pathlib import Path
from threading import Event

from mobe import __version__
from mobe.core.edge.api.request_catalog.registry import METHOD_REGISTRY
from mobe.core.edge.api.request_http.config import Budgets, RequestHttpConfig
from mobe.core.edge.api.request_http.server import RequestHttpServer
from mobe.kernel import DaemonRequestError
from tests.daemon.org.cell_actor.test_org_cell_actor import joined_org as joined_org
from tests.integration.request_http.conftest import HttpProcess, Isolation


def test_org_remove_only_device_receives_preview_and_preserves_seat(joined_org, tmp_path: Path) -> None:
    owner, member, org, space_id = joined_org
    owner.epoch = "org-remove-http-test"
    owner._restore_done = Event()
    owner._restore_done.set()
    config = RequestHttpConfig(
        socket_path=tmp_path / "daemon.sock",
        owner=owner.owner,
        actor=f"user:{owner.owner}",
        host="127.0.0.1",
        port=0,
        allowed_origins=(),
        allowed_hosts=("127.0.0.1",),
        budgets=Budgets(15.0, 5.0, 30.0, 262144, 8388608, 8, 5.0),
        runtime_dir=tmp_path / "http-runtime",
        source=tmp_path / "request-http.json",
    )

    backend_errors: list[str] = []

    def request_once(method, params, **_kwargs):
        if method == "ping":
            return {
                "version": __version__, "nodeId": owner.node_id, "owner": owner.owner,
                "epoch": owner.epoch, "phase": "serving",
            }
        try:
            return METHOD_REGISTRY.invoke(owner, method, params)
        except DaemonRequestError as error:
            backend_errors.append(f"{error.code}: {error}")
            raise

    fs = owner._require_orgfs_runtime().facade
    acl_id = fs.space_meta(space_id)["aclSpaceId"]
    user = f"user:{member.owner}"
    members = owner._forwarding_supervisor.tailnets[space_id]["members"]
    assert [device_id for device_id, row in members.items()
            if row["owner"] == member.owner and row["state"] == "active"] == [member.node_id]

    server = RequestHttpServer(config, request_once=request_once)
    server.start()
    try:
        isolation = Isolation(tmp_path, owner.mobe_home, owner.state_dir, tmp_path, config.runtime_dir, {})
        http = HttpProcess(isolation, None, server.endpoint, server.token, {}, tmp_path / "http.log")
        path = "/daemon/request/org.remove"
        params = {"org": org, "user": user, "deviceIds": [member.node_id]}
        status, _, denied = http.request("POST", path, body=params, token="wrong")
        assert (status, denied["code"], denied["dispatch"]) == (401, "HTTP_UNAUTHORIZED", "not-dispatched")
        status, _, invalid = http.request("POST", path, body={**params, "membershipAction": "preserved"})
        assert (status, invalid["code"], invalid["dispatch"]) == (400, "INVALID_ARGUMENT", "not-dispatched")

        status, _, preview_response = http.request("POST", path, body=params)
        assert (status, preview_response["dispatch"]) == (200, "dispatched"), (preview_response, backend_errors)
        preview = preview_response["result"]
        assert preview["phase"] == "pending-confirmation"
        assert preview["confirmed"] is False
        assert preview["selectedDeviceIds"] == [member.node_id]
        assert preview["remainingDeviceIds"] == []
        assert preview["membershipAction"] == "preserved"
        assert owner._forwarding_supervisor.tailnets[space_id]["members"][member.node_id]["state"] == "active"

        operation_id = preview["operationId"]
        assert isinstance(operation_id, str) and operation_id
        status, _, confirmed_response = http.request(
            "POST", path, body={**params, "confirmed": True, "operationId": operation_id},
        )
        assert (status, confirmed_response["dispatch"]) == (200, "dispatched"), confirmed_response
        confirmed = confirmed_response["result"]
        assert confirmed["phase"] == "complete"
        assert confirmed["confirmed"] is True
        assert confirmed["operationId"] == operation_id
        assert confirmed["selectedDeviceIds"] == [member.node_id]
        assert confirmed["remainingDeviceIds"] == []
        assert confirmed["membershipAction"] == "preserved"
        assert owner._forwarding_supervisor.tailnets[space_id]["members"][member.node_id]["state"] == "tombstone"
        for target, mode in ((space_id, "rw"), (acl_id, "ro")):
            assert {row.user: row.mode for row in fs.members(target)}[user] == mode
        assert METHOD_REGISTRY.invoke(member, "org.list", {})["orgs"][0]["role"] == "member"
    finally:
        server.shutdown()
