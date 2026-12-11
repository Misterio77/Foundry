import json
from unittest.mock import Mock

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
    vault.unlocked = True
    vault.deadline = float('inf')
    vault.index = ITEMS.copy()
    vault.backend = Mock()
    vault.backend.request.return_value = {'data': 'fixture'}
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
    vault.backend.request.assert_called_once_with('GET', f'/object/password/{expected}')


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
    vault.backend.request.assert_not_called()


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
