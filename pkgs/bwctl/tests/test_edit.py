import base64
import json
import os
import sys
from unittest.mock import Mock

from click.testing import CliRunner
import pytest

import bwctl
import bwedit

UID = '00000000-0000-0000-0000-000000000001'
ITEM = {'id': UID, 'type': 1, 'name': 'Example', 'revisionDate': 'v1', 'notes': 'fixture',
        'login': {'username': 'Alice', 'password': 'sensitive', 'fido2Credentials': [{'key': 'passkey'}]},
        'passwordHistory': [{'password': 'history'}]}


def response(data):
    body = json.dumps({'success': True, 'data': data}).encode()
    return {'exit': 0, 'stdout': base64.b64encode(body).decode(), 'stderr': ''}


@pytest.fixture
def editor(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.delenv('VISUAL', raising=False)
    monkeypatch.setenv('BW_SESSION', 'unrelated')
    script = tmp_path / 'test editor.py'
    monkeypatch.setenv('EDITOR', f'{sys.executable} "{script}"')

    def configure(code):
        script.write_text('''import json, os, pathlib, sys
path = pathlib.Path(sys.argv[1])
assert path.parent == pathlib.Path.cwd()
assert path.stat().st_mode & 0o077 == path.parent.stat().st_mode & 0o077 == 0
assert 'BW_SESSION' not in os.environ
obj = json.loads(path.read_text())
''' + code)
    yield configure
    assert not list(tmp_path.glob('bwctl-*'))


def test_create_blanks_examples_and_submits_only_on_stdin(monkeypatch, editor):
    editor('''assert obj['name'] == 'Example' and obj['login']['username'] == 'Alice'
assert obj['login']['password'] == obj['login']['totp'] == ''
obj['login']['password'] = 'sensitive'
path.write_text(json.dumps(obj))
''')
    template = {'template': {'username': 'demo', 'password': 'demo', 'totp': 'demo', 'uris': []}}
    rpc = Mock(side_effect=[response(template), response(ITEM)])
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['create', 'Example', 'Alice'])
    assert result.exit_code == 0 and result.output == UID + '\n'
    op, cwd, data, *args = rpc.call_args.args
    assert (op, cwd, args) == ('bw', os.getcwd(), ['--response', 'create', 'item'])
    assert json.loads(base64.b64decode(base64.b64decode(data)))['login']['password'] == 'sensitive'


def test_edit_by_username_preserves_private_metadata(monkeypatch, editor):
    editor('''assert 'passwordHistory' not in obj and 'fido2Credentials' not in obj['login']
obj['notes'] = 'changed'
path.write_text(json.dumps(obj))
''')
    rows = [(UID, 'Example', 'Alice'), ('other', 'Example', 'Bob')]
    rpc = Mock(side_effect=[json.dumps(rows).encode(), response(ITEM), response(ITEM), response(ITEM)])
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['edit', 'example', 'Alice'])
    assert result.exit_code == 0 and result.output == UID + '\n'
    _, _, data, *args = rpc.call_args.args
    assert args == ['--response', 'edit', 'item', UID]
    assert json.loads(base64.b64decode(base64.b64decode(data))) == dict(ITEM, notes='changed')


@pytest.mark.parametrize('name', ['Exam', 'Example'])
def test_edit_requires_one_exact_match(monkeypatch, name):
    rows = [(UID, 'Example', 'Alice'), ('other', 'Example', 'Bob')]
    rpc = Mock(return_value=json.dumps(rows).encode())
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['edit', name])
    assert result.exit_code == 1
    rpc.assert_called_once_with('index')


@pytest.mark.parametrize('code,status', [
    ('path.write_text(json.dumps(obj, sort_keys=True))', 0),
    ('path.write_text("")', 0),
    ('path.write_text("{sensitive"); sys.exit(2)', 1),
    ('path.write_text("{sensitive")', 0),
    ('path.write_text(\'{"name":"a","name":"b"}\')', 0),
    ('path.write_text(json.dumps(dict(obj, reprompt=float("nan"))))', 0),
    ('path.write_text(json.dumps(dict(obj, id="other")))', 0),
])
def test_discard_does_not_submit(monkeypatch, editor, code, status):
    editor(code)
    rpc = Mock(return_value=response(ITEM))
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['edit', UID], input='n\n')
    assert result.exit_code == status and 'sensitive' not in result.output
    assert rpc.call_count == 1


def test_retry_keeps_draft_until_corrected(monkeypatch, editor):
    editor('''if obj['name']:
    obj['name'] = ''
    obj['notes'] = 'pending'
else:
    assert obj['notes'] == 'pending'
    obj['name'] = 'Fixed'
path.write_text(json.dumps(obj))
''')
    rpc = Mock(return_value=response(ITEM))
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['edit', UID], input='y\n')
    assert result.exit_code == 0 and UID in result.output and 'sensitive' not in result.output
    assert json.loads(base64.b64decode(base64.b64decode(rpc.call_args.args[2])))['name'] == 'Fixed'


def test_changed_revision_aborts(monkeypatch):
    monkeypatch.setattr(bwedit, 'edit_json', lambda obj: dict(obj, notes='new'))
    rpc = Mock(side_effect=[response(ITEM), response(dict(ITEM, revisionDate='v2'))])
    monkeypatch.setattr(bwctl, 'rpc', rpc)
    result = CliRunner().invoke(bwctl.cli, ['edit', UID])
    assert result.exit_code == 1 and 'changed while editing' in result.output
    assert rpc.call_count == 2


def test_native_failure_hides_streams(monkeypatch):
    error = base64.b64encode(b'sensitive').decode()
    monkeypatch.setattr(bwctl, 'rpc', Mock(return_value={'exit': 1, 'stdout': error, 'stderr': error}))
    result = CliRunner().invoke(bwctl.cli, ['edit', UID])
    assert result.exit_code == 1 and 'sensitive' not in result.output
