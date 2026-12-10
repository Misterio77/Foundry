from unittest.mock import Mock, call

import click
import pytest

import bwctl
import bwmenu


@pytest.fixture
def enrolled(monkeypatch, tmp_path):
    record = tmp_path / 'hardware.json'
    record.touch()
    monkeypatch.setattr(bwctl, 'HARDWARE', record)
    monkeypatch.setattr(bwmenu, 'active_window', lambda: {'address': 'fixture'})
    return record


@pytest.mark.parametrize('method,password,accepted', [
    (None, None, False), ('Use master password', None, False),
    ('Use master password', 'wrong', False), ('Use master password', 'right', True),
])
def test_picker_only_resumes_after_password_unlock(enrolled, monkeypatch, method, password, accepted):
    def agent(op, *args):
        if op == 'unlock' and args != ('ticket', 'right'):
            raise click.ClickException('Rejected')
        return {'status': b'locked', 'unlock-begin': b'ticket', 'get': b'fixture'}.get(op)
    rpc = Mock(side_effect=agent)
    choose, prompt = Mock(return_value=method), Mock(return_value=password)
    monkeypatch.setattr(bwmenu, 'choose', choose)
    monkeypatch.setattr(bwmenu, 'prompt_secret', prompt)
    copy = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(bwmenu.subprocess, 'run', copy)
    if password == 'wrong':
        with pytest.raises(click.ClickException, match='Rejected'):
            bwmenu.select(rpc, (), 'username', 'id')
    else:
        bwmenu.select(rpc, (), 'username', 'id')
    choose.assert_called_once_with('Unlock Bitwarden', ('Use security key', 'Use master password'))
    assert prompt.call_count == int(method is not None)
    assert (call('get', 'username', 'id') in rpc.call_args_list) == accepted
    assert copy.call_count == int(accepted)


def test_security_key_cancel_does_not_fall_through(enrolled, monkeypatch):
    rpc, hardware = Mock(return_value=b'locked'), Mock(return_value=False)
    monkeypatch.setattr(bwmenu, 'choose', lambda *_: 'Use security key')
    monkeypatch.setattr(bwmenu, 'graphical_hardware_unlock', hardware)
    assert not bwmenu.graphical_unlock(rpc)
    hardware.assert_called_once_with(rpc, 'locked', enrolled)
    assert rpc.call_args_list == [call('status'), call('unlock-begin')]
