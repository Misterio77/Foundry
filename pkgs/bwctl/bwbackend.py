"""An HTTP client with exactly one transport: an inherited, connected socket."""

import http.client
import json
import socket
import subprocess


class BackendError(Exception):
    pass


class BackendLost(Exception):
    pass


class PrivateHTTP(http.client.HTTPConnection):
    def connect(self):
        # Never reconnect to a localhost listener if the inherited stream breaks.
        raise BackendLost('Private Bitwarden connection closed.')


class Backend:
    def __init__(self, env):
        parent, child = socket.socketpair()
        self.http = PrivateHTTP('localhost', 8087)
        self.http.sock = parent
        parent.settimeout(30)
        try:
            with child:
                fd = child.fileno()
                self.process = subprocess.Popen(
                    ['bwctl-private-worker', 'serve', '--hostname', f'fd+connected://{fd}'], env=env,
                    pass_fds=(fd,), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except BaseException:
            parent.close()
            raise

    def request(self, method, path, payload=None):
        try:
            self.http.request(method, path, body=json.dumps(payload) if payload is not None else None,
                              headers={'Content-Type': 'application/json'})
            response = self.http.getresponse()
            result = json.loads(response.read())
            if not isinstance(result, dict) or 'success' not in result:
                raise BackendLost('Unexpected response from Bitwarden.')
        except (OSError, ValueError, http.client.HTTPException):
            raise BackendLost('Private Bitwarden connection failed.') from None
        if response.status != 200 or not result['success']:
            # Error bodies may contain item data or credentials. Never forward them.
            message = str(result.get('message') or '').lower()
            if 'not logged in' in message:
                raise BackendError('Agent profile is not logged in. Run bwctl login first.')
            if 'multiple' in message or 'more than one' in message:
                raise BackendError('Ambiguous name. Select an item by UUID with bwctl list or menu.')
            if path.startswith('/hardware/'):
                raise BackendError('Hardware operation rejected. Check enrollment or use bwctl unlock --password.')
            if path == '/unlock':
                raise BackendError('Bitwarden could not unlock the agent profile. Check the master password.')
            raise BackendError('Bitwarden could not complete the request. Check the item, field and account permissions.')
        return result.get('data')

    def close(self):
        self.http.close()
        self.process.terminate()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
