"""UC01 freezes the three installed states reused by the UC09 cutover exercise."""

from tests.daemon.conversations.user_target.user_target_support import boot_with_user_agent
from tests.support.golden.app import golden_daemon as golden_daemon

from .installed_cases import delivered_installation, guest_installation, unknown_installation


def test_delivered_installation(golden_daemon, monkeypatch) -> None:
    delivered_installation(boot_with_user_agent(golden_daemon, monkeypatch))


def test_unknown_push_reopens_original_receipt(golden_daemon, monkeypatch) -> None:
    unknown_installation(boot_with_user_agent(golden_daemon, monkeypatch), monkeypatch)


def test_guest_has_no_trusted_home_binding(tmp_path) -> None:
    guest_installation(tmp_path / "guest-home")
