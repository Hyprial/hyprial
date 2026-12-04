import json

import pytest

from .conftest import invoke


def test_list_renders_gateway_references(daemon):
    daemon.answers['user.provider.list'] = {'providers': [{'provider': 'vendor', 'enabled': True,
        'keys': [{'keyId': 'key1', 'enabled': False}], 'accounts': [{'accountId': 'user1', 'enabled': True}]}]}
    result = invoke(['user', 'provider', 'list', '--provider', 'vendor'])
    assert result.exit_code == 0
    assert daemon.calls == [('user.provider.list', {'provider': 'vendor'})]
    assert 'keyId=key1 (disabled)' in result.stdout and 'accountId=user1' in result.stdout


@pytest.mark.parametrize(('flag', 'field'), [('--key-id', 'keyId'), ('--account-id', 'accountId')])
def test_logout_targets_exactly_one_entry(daemon, flag, field):
    target = {'provider': 'vendor', field: 'entry1'}
    daemon.answers['user.provider.logout'] = {**target, 'state': 'removed'}
    command = ['user', 'provider', 'logout', 'vendor', flag, 'entry1', '--json']
    assert json.loads(invoke(command).stdout)['code'] == 'CONFIRMATION_REQUIRED'
    assert not daemon.calls
    result = invoke([*command, '--yes'])
    assert json.loads(result.stdout) == {'ok': True, **target, 'state': 'removed'}
    assert daemon.calls == [('user.provider.logout', target)]
