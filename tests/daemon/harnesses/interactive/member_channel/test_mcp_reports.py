import hashlib
import os
import secrets
from unittest.mock import Mock

import anyio

from mobe.core.app.inbox_watch import Heartbeat, Refresh, Register
from mobe.core.app.terminals.carrier import MemberCarrierBinding, MemberCarrierRelay
from mobe.core.edge.api.mcp.channel.adapter import ClaudeChannelAdapter
from mobe.core.edge.api.mcp.entry import _build_parser
from mobe.kernel import process_birth_identity


def test_mcp_uses_member_handshake_and_refreshes_across_daemon_replacement(tmp_path, member_inbox):
    from mobe.core.edge.api.mcp.channel.member import MemberReportClient

    pid = os.getppid()
    binding = MemberCarrierBinding(
        "helper", "editor", "launch-1", "ref-1", pid, process_birth_identity(pid)
    )
    path = tmp_path / "member.sock"
    args = _build_parser().parse_args(
        [
            "claude-channel",
            "--actor",
            "helper",
            "--session-ref",
            "ref-1",
            "--member",
            "editor",
            "--member-relay",
            str(path),
        ]
    )
    token = secrets.token_hex(32)
    verifier = hashlib.sha256(token.encode()).digest()
    legacy = Mock()
    adapter = ClaudeChannelAdapter(
        legacy,
        Mock(),
        actor=args.actor,
        session_ref=args.session_ref,
        member_reports=MemberReportClient(args.member, args.member_relay, token=token),
        cwd=str(tmp_path),
        command=("claude",),
    )

    async def run():
        with MemberCarrierRelay(
            path, binding, current=lambda: binding, token_digest=verifier, daemon_epoch="first",
            inbox=member_inbox, drain_member_turns=lambda: None,
        ) as relay:
            assert (await adapter._request(Register()))["ready"]
            await adapter.apply_turn_start("open")
            assert relay.reports.ledger.snapshot(binding).open_count == 1
        with MemberCarrierRelay(
            path, binding, current=lambda: binding, token_digest=verifier, daemon_epoch="second",
            inbox=member_inbox, drain_member_turns=lambda: None,
        ) as relay:
            assert (await adapter._request(Heartbeat()))["daemonEpoch"] == "second"
            assert relay.reports.ledger.snapshot(binding).open_count == 1
            assert (await adapter._request(Refresh()))["ready"]
            assert await adapter.apply_turn_end()
            assert relay.reports.ledger.snapshot(binding).open_count == 0
            await adapter.stop()

    anyio.run(run)
    legacy.call.assert_not_called()
