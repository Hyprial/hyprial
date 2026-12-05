"""Client for a launch-owned member report endpoint."""

from pathlib import Path

from mobe.core.edge.api.mcp.proxy import StatelessDaemonProxy
from mobe.core.edge.api.mcp.unix import UnixDaemonConnectionFactory


class MemberReportClient(StatelessDaemonProxy):
    def __init__(self, member: str, endpoint: Path, *, token: str):
        if not member or not endpoint.is_absolute():
            raise ValueError(
                "Member reports require a member and an absolute relay endpoint"
            )
        if not token:
            raise ValueError("Member report credential is unavailable")
        self._token = token
        super().__init__(UnixDaemonConnectionFactory(endpoint))
        self.member = member

    async def report(self, adapter, method, params, *, mutation):
        return await self.call(
            actor=adapter.actor,
            session_ref=adapter.session_ref,
            method=method,
            mutation=mutation,
            params={
                **params,
                "reportToken": self._token,
                "member": self.member,
                "producerEpoch": adapter.producer_epoch,
            },
        )
