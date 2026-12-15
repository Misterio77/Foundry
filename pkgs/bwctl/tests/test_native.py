import base64
import os
import subprocess
import sys
import time

import pytest
from click.testing import CliRunner

import bwbackend
import bwctl
from bwbackend import BackendError, command


@pytest.mark.parametrize('args', [
    ['--raw', 'unlock'], ['login'], ['logout'], ['lock'], ['config', 'server'],
    ['--pretty', '--quiet', 'serve'], ['--session=override', 'get'], ['get', '--session', 'override'],
])
def test_reserved_commands(args):
    with pytest.raises(BackendError):
        command(args)


def test_click_preserves_native_argv(monkeypatch):
    args = ['--pretty', 'get', 'item', '--', '-with spaces']
    seen = []
    reply = {'stdout': '', 'stderr': '', 'exit': 17}
    monkeypatch.setattr(bwctl, 'rpc', lambda *request: seen.append(request) or reply)
    result = CliRunner().invoke(bwctl.cli, ['bw', *args])
    assert seen == [('bw', os.getcwd(), '', *args)]
    assert result.exit_code == 17


def test_pinned_dispatcher_isolates_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(bwbackend, 'PROFILE', tmp_path)
    backend = bwbackend.Backend()
    backend.start()
    try:
        assert backend.read('status')['template']['status'] == 'unauthenticated'
        assert backend.run(['get', '--help'])['exit'] == 0
        assert backend.run(['get', '--invalid'])['exit'] == 1
        assert backend.run(['get', 'password', 'missing'])['exit'] == 1
        assert backend.run(['--quiet', 'status'])['stdout'] == ''
        for text in (b'first', b'second'):
            encoded = base64.b64encode(text)
            result = backend.run(['encode'], input_data=encoded.decode())
            assert result['exit'] == 0
            assert base64.b64decode(result['stdout']).strip() == encoded
    finally:
        backend.close()


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('PATH', str(tmp_path))
    monkeypatch.setenv('BW_SESSION', 'unrelated')
    bwctl.socket_path().parent.mkdir()
    for name, program in {
        'notify-send': 'pass',
        'bw': 'import sys; assert sys.argv[1:] == ["lock"]',
        'bwctl-private-worker': '''
import base64, json, os, socket, sys, time
assert 'BW_SESSION' not in os.environ
sock = socket.socket(fileno=int(sys.argv[1]))
unlocked = False
for raw in sock.makefile('rb'):
    req = json.loads(raw)
    args = req.get('args')
    if args == ['--response', 'status']:
        status = b'{"data":{"template":{"status":"locked"}}}'
        result = dict(exit=0, stdout=base64.b64encode(status).decode())
    elif req.get('op') == 'password':
        unlocked = req['master'] == 'fixture'
        result = dict(success=unlocked)
    elif req.get('op') == 'lock':
        result = dict(success=True)
    else:
        assert unlocked and req['cwd'] == os.environ['HOME']
        if args[0] == 'sync':
            open(os.path.join(req['cwd'], 'ready'), 'w').close()
            time.sleep(30)
        if args[0] == 'edit':
            result = dict(exit=7, stdout=req['input'], stderr=base64.b64encode(b'fixture error').decode())
        else:
            result = dict(exit=0, stdout=base64.b64encode(bytes(range(256)) * 1024).decode(), stderr='')
    sock.sendall(json.dumps(result).encode() + b'\\n')
''',
    }.items():
        path = tmp_path / name
        path.write_text(f'#!{sys.executable}\n{program}\n')
        path.chmod(0o700)
    with subprocess.Popen([sys.executable, '-c', 'import bwctl; bwctl.serve()']) as server:
        try:
            deadline = time.monotonic() + 5
            while not bwctl.socket_path().exists():
                assert server.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            token = bwctl.rpc('unlock-begin').decode()
            assert bwctl.rpc('unlock', token, 'fixture') == b''
            yield tmp_path
        finally:
            server.terminate()
            server.wait(timeout=5)


def client(cwd, *args, **kwargs):
    return subprocess.Popen([sys.executable, '-c', 'import bwctl; bwctl.main()', 'bw', *args],
                            cwd=cwd, env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)), **kwargs)


def test_reader_first_pipeline(agent):
    with client(agent, 'edit', 'item', 'id', stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE) as reader:
        with client(agent, 'get', 'item', 'id', stdout=reader.stdin) as writer:
            reader.stdin.close()
            reader.stdin = None
            output, error = reader.communicate(timeout=5)
            assert writer.wait(timeout=5) == 0
        assert output == bytes(range(256)) * 1024
        assert error == b'fixture error'
        assert reader.returncode == 7


def test_lock_interrupts_busy_worker(agent):
    with client(agent, 'sync') as proc:
        deadline = time.monotonic() + 5
        while not (agent / 'ready').exists():
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        bwctl.rpc('lock')
        assert proc.wait(timeout=5) == 1
        assert bwctl.rpc('status') == b'locked'
