import pytest

from tests.daemon.harnesses.interactive.member_channel.inbox_support import open_member_inbox


@pytest.fixture
def member_inbox(tmp_path):
    with open_member_inbox(tmp_path) as inbox:
        yield inbox
