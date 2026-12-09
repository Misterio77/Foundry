"""Protect Bitwarden's local SDK unlock secret with non-resident FIDO2 credentials."""

from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import secrets
import tempfile

import click
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fido2.client import ClientError, DefaultClientDataCollector, Fido2Client, UserInteraction
from fido2.ctap import CtapError
from fido2.hid import CtapHidDevice
from fido2.server import Fido2Server
from fido2.utils import websafe_decode, websafe_encode
from fido2.webauthn import AttestedCredentialData, PublicKeyCredentialRpEntity, PublicKeyCredentialUserEntity

RP = 'bwctl.invalid'
ORIGIN = 'https://' + RP


def server():
    srv = Fido2Server(PublicKeyCredentialRpEntity(id=RP, name='bwctl local vault'),
                      verify_origin=lambda origin: origin == ORIGIN)
    srv.timeout = 90000
    return srv


class Interaction(UserInteraction):
    def __init__(self, prompt):
        self.prompt = prompt

    def request_pin(self, permissions, rp_id):
        if rp_id not in (None, RP):
            raise click.ClickException('Unexpected security-key relying party.')
        return self.prompt()


@contextmanager
def device(prompt):
    try:
        with ExitStack() as stack:
            devices = []
            for dev in CtapHidDevice.list_devices():
                stack.callback(dev.close)
                devices.append(dev)
            if len(devices) != 1:
                raise click.ClickException('Connect exactly one FIDO2 key. Use --password to unlock without it.')
            yield Fido2Client(devices[0], DefaultClientDataCollector(ORIGIN),
                              user_interaction=Interaction(prompt))
    except (ClientError, CtapError, OSError) as err:
        cause = err.cause if isinstance(err, ClientError) and isinstance(err.cause, CtapError) else err
        reason = getattr(getattr(cause, 'code', None), 'name', type(cause).__name__)
        raise click.ClickException(f'Security-key operation failed ({reason}). No retry attempted.') from None


def register(client, existing):
    srv = server()
    user = PublicKeyCredentialUserEntity(id=secrets.token_bytes(32), name='bwctl')
    opts, state = srv.register_begin(user, existing, resident_key_requirement='discouraged',
                                     user_verification='required', extensions={'prf': {}})
    response = client.make_credential(opts.public_key)
    auth = srv.register_complete(state, response)
    if not response.client_extension_results.prf or not response.client_extension_results.prf.enabled:
        raise click.ClickException('This authenticator does not support the required PRF extension.')
    return auth.credential_data


def wrapping_key(client, credentials, salt):
    srv = server()
    opts, state = srv.authenticate_begin(credentials, user_verification='required',
                                         extensions={'prf': {'eval': {'first': websafe_encode(salt)}}})
    response = client.get_assertion(opts.public_key).get_response(0)
    credential = srv.authenticate_complete(state, credentials, response)
    prf = response.client_extension_results.prf
    if not prf or not prf.results or len(prf.results.first) != 32:
        raise click.ClickException('No security-key PRF result.')
    return credential, AESGCM(prf.results.first)


def make_record(count, prompt):
    secret, salt = secrets.token_bytes(32), secrets.token_bytes(32)
    credentials, entries = [], []
    for i in range(count):
        click.confirm(f'Connect only key {i + 1} of {count}. Ready to enroll?', abort=True)
        click.echo('Touch for registration, then touch again to wrap the unlock secret.', err=True)
        with device(prompt) as client:
            credential = register(client, credentials)
            _, key = wrapping_key(client, [credential], salt)
        credentials.append(credential)
        nonce = secrets.token_bytes(12)
        entries.append([websafe_encode(credential), websafe_encode(nonce + key.encrypt(nonce, secret, credential))])
    return {'version': 1, 'salt': websafe_encode(salt), 'keys': entries}, secret.hex()


def recover(record, client):
    if record['version'] != 1:
        raise ValueError('unsupported version')
    entries = {websafe_decode(c): websafe_decode(w) for c, w in record['keys']}
    credentials = [AttestedCredentialData(raw) for raw in entries]
    cred, key = wrapping_key(client, credentials, websafe_decode(record['salt']))
    box = entries[bytes(cred)]
    secret = key.decrypt(box[:12], box[12:], cred)
    if len(secret) != 32:
        raise ValueError('invalid envelope')
    return secret.hex()


def unlock(rpc, path, prompt):
    ticket = rpc('hardware-begin').decode()
    try:
        with device(prompt) as client:
            secret = recover(json.loads(path.read_bytes()), client)
    except (OSError, ValueError, KeyError, IndexError, TypeError, InvalidTag):
        raise click.ClickException('Invalid hardware enrollment or assertion. Use bwctl unlock --password.') from None
    rpc('hardware', ticket, 'unlock', secret, '')


def enroll(rpc, path, count, pin, password):
    ticket = rpc('hardware-begin').decode()
    record, secret = make_record(count, pin)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as tmp:
        stage = Path(tmp.name)
        json.dump(record, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        rpc('hardware', ticket, 'enroll', secret, password())
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)
