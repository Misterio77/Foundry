import json
from unittest.mock import Mock

import click
from click.testing import CliRunner
import pytest

import bwctl


ALICE = '00000000-0000-0000-0000-000000000001'
BOB = '00000000-0000-0000-0000-000000000002'
OTHER = '00000000-0000-0000-0000-000000000003'
ITEMS = [(ALICE, 'Example.com', 'Alice'), (BOB, 'Example.com', 'Bob'), (OTHER, 'Other', 'Alice')]


@pytest.fixture
def vault(monkeypatch):
    vault = bwctl.Vault()
    vault.deadline = float('inf')
    vault.index = ITEMS.copy()
    vault.backend = Mock(process=None, unlocked=True)
    vault.backend.read.return_value = {'data': 'fixture'}
    monkeypatch.setattr(vault, 'notify', Mock())
    return vault


@pytest.mark.parametrize('selector,expected', [
    (['example.COM', 'Alice'], ALICE),
    ([BOB, 'Bob'], BOB),
    ([BOB], BOB),
    (['Other'], OTHER),
])
def test_get_selects_item(monkeypatch, vault, selector, expected):
    monkeypatch.setattr(bwctl, 'rpc', lambda *request: vault.handle(request, 0))
    result = CliRunner().invoke(bwctl.cli, ['get', 'password', *selector])
    assert result.exit_code == 0, result.output
    assert result.output == 'fixture\n'
    vault.backend.read.assert_called_once_with('get', 'password', '--', expected)


@pytest.mark.parametrize('selector,message', [
    (['Example.com'], 'Ambiguous item name'),
    (['Example.com', 'alice'], 'No item matches'),
    (['Example.com', 'Ali'], 'No item matches'),
    (['Other', 'Bob'], 'No item matches'),
    ([ALICE, 'Bob'], 'No item matches'),
    (['Duplicate', 'Bob'], 'Ambiguous item name and username'),
])
def test_get_does_not_read_on_ambiguous_or_wrong_username(vault, selector, message):
    vault.index.extend([('duplicate-1', 'Duplicate', 'Bob'), ('duplicate-2', 'Duplicate', 'Bob')])
    with pytest.raises(bwctl.BackendError, match=message):
        vault.handle(['get', 'password', *selector], 0)
    vault.backend.read.assert_not_called()


def test_native_edit_invalidates_cached_names(vault):
    vault.handle(['bw', '/', '', '--pretty', 'edit', 'item', ALICE], 0)
    assert vault.index is None


def test_worker_loss_discards_cached_names(vault):
    def lost(*args):
        vault.backend.unlocked = False
        raise bwctl.BackendError('worker lost')

    vault.backend.read.side_effect = lost
    with pytest.raises(bwctl.BackendError, match='worker lost'):
        vault.handle(['get', 'password', ALICE], 0)
    assert vault.index is None and vault.deadline is None


@pytest.mark.parametrize('terms,expected', [
    ([], ITEMS),
    (['ALICE'], [ITEMS[0], ITEMS[2]]),
    (['ALICE', 'example'], [ITEMS[0]]),
    (['example', 'Alice', 'Bob'], []),
])
def test_list_requires_every_term(monkeypatch, terms, expected):
    monkeypatch.setattr(bwctl, 'rpc', Mock(return_value=json.dumps(ITEMS).encode()))
    result = CliRunner().invoke(bwctl.cli, ['list', *terms])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == ['\t'.join(row) for row in expected]


@pytest.mark.parametrize('words,cursor,expected', [
    ('bwctl get password ex', 3, ['Example Work', 'Example.com']),
    ('bwctl get password example.com a', 4, ['Alice']),
    ('bwctl get password example.com', 4, ['Alice', 'Bob']),
    (f'bwctl get password {BOB}', 4, ['Bob']),
    ('bwctl get password Example\\ Work', 4, ['Work, Alice']),
    ('bwctl get password missing', 4, []),
    ('bwctl list', 2, ['Alice', 'Bob', 'Example Work', 'Example.com', 'Other', 'Work, Alice']),
    ('bwctl list example', 3, ['Alice', 'Bob', 'Example Work', 'Example.com', 'Work, Alice']),
    ('bwctl list example.com a', 3, ['Alice']),
    ('bwctl list ALICE example.c', 3, ['Example.com']),
])
def test_shell_completion(monkeypatch, words, cursor, expected):
    rows = ITEMS + [('work', 'Example Work', 'Work, Alice'), ('invalid', 'Example\nWork', '\t')]
    rpc = Mock(return_value=json.dumps(rows).encode())
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, prog_name='bwctl', env={
        '_BWCTL_COMPLETE': 'bash_complete', 'COMP_WORDS': words, 'COMP_CWORD': str(cursor),
    })
    assert result.exit_code == 0, result.output
    assert result.output.rstrip('\n').splitlines() == [f'plain,{value}' for value in expected]
    rpc.assert_called_once_with('index')


def test_shell_completion_keeps_quiet_when_locked(monkeypatch):
    monkeypatch.setattr(bwctl, 'rpc', Mock(side_effect=click.ClickException('Vault locked.')))
    result = CliRunner().invoke(bwctl.cli, prog_name='bwctl', env={
        '_BWCTL_COMPLETE': 'fish_complete', 'COMP_WORDS': 'bwctl list', 'COMP_CWORD': '',
    })
    assert result.exit_code == 0, result.output
    assert not result.output.strip()
