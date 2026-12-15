"""One private Bitwarden dispatcher per desktop unlock."""

import base64
import json
import os
from pathlib import Path
import socket
import subprocess

PROFILE = Path.home() / '.local/share/bw-agent'
GLOBAL_FLAGS = {'--pretty', '--raw', '--response', '--cleanexit', '--quiet', '--nointeraction'}
RESERVED = {'login', 'logout', 'unlock', 'lock', 'serve', 'config'}
MAX_FRAME = 64 * 1024 * 1024


class BackendError(Exception):
    pass


def environment():
    env = os.environ.copy()
    env.pop('BW_SESSION', None)
    env['BITWARDENCLI_APPDATA_DIR'] = str(PROFILE)
    return env


def command(args):
    if not all(isinstance(arg, str) for arg in args):
        raise BackendError('Invalid bw arguments.')
    if any(arg.split('=', 1)[0] == '--session' for arg in args):
        raise BackendError('The agent manages the session.')
    verb = next((arg for arg in args if arg not in GLOBAL_FLAGS), 'help')
    if verb in RESERVED or (verb.startswith('-') and verb not in {'--help', '-h', '--version', '-v'}):
        raise BackendError('Profile and session commands are reserved. Use bwctl login, unlock or lock.')
    return verb


class Backend:
    def __init__(self):
        self.process = None
        self.unlocked = False

    def start(self):
        parent, child = socket.socketpair()
        try:
            with child:
                fd = child.fileno()
                self.process = subprocess.Popen(
                    ['bwctl-private-worker', str(fd)], pass_fds=(fd,),
                    env=dict(environment(), BW_NOINTERACTION='true'), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except BaseException:
            parent.close()
            raise
        parent.settimeout(30)
        self.socket = parent
        self.reader = parent.makefile('rb')

    def check_login(self):
        if self.process is None:
            self.start()
        try:
            state = self.read('status')['template']['status']
        except BaseException:
            self.close()
            raise
        if state == 'unauthenticated':
            self.close()
            raise BackendError('The agent has its own profile. Run bwctl login, then bwctl unlock.')

    def exchange(self, **request):
        self.socket.sendall(json.dumps(request).encode() + b'\n')
        line = self.reader.readline(MAX_FRAME + 1)
        if not line.endswith(b'\n'):
            raise ValueError('Worker closed or response too large.')
        return json.loads(line)

    def unlock(self, op, secret, master):
        if not self.exchange(op=op, secret=secret, master=master)['success']:
            raise BackendError('Unlock failed. Check enrollment or use bwctl unlock --password.')
        self.unlocked = True

    def close(self):
        self.unlocked = False
        if self.process is not None:
            self.reader.close()
            self.socket.close()
            self.process.kill()
            self.process.wait()
            self.process = None

    def lock(self, *, lost=False):
        try:
            if not lost and self.exchange(op='lock')['success']:
                return
        except (OSError, ValueError, KeyError):
            pass
        finally:
            self.close()
        # Never reuse a desynchronized stream, even to invalidate the persisted session.
        subprocess.run(['bw', 'lock'], env=environment(), stdin=subprocess.DEVNULL,
                       capture_output=True, check=True, timeout=15)

    def run(self, args, cwd=None, input_data=''):
        try:
            result = self.exchange(args=args, cwd=cwd, input=input_data)
            if 'exit' not in result:
                raise ValueError('Incomplete worker response.')
            return result
        except (OSError, ValueError):
            if self.unlocked:
                self.lock(lost=True)
            raise BackendError('Bitwarden worker lost. Run bwctl unlock.') from None

    def read(self, *args):
        result = self.run(['--response', *args])
        if result['exit']:
            # Native errors may include credentials; never send them to desktop notifications.
            raise BackendError('Bitwarden could not complete the request. Check the item and account permissions.')
        return json.loads(base64.b64decode(result['stdout']))['data']
