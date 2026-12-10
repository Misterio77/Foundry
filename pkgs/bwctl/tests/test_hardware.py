import hashlib
import secrets
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import (AttestedCredentialData, AuthenticationResponse,
                            AuthenticatorAssertionResponse, AuthenticatorData, CollectedClientData)
import pytest

import bwhardware
from bwctl import BackendError, Vault


def credential():
    return AttestedCredentialData.create(bytes(16), secrets.token_bytes(16),
                                         ES256.from_cryptography_key(ec.generate_private_key(ec.SECP256R1()).public_key()))


def test_record_roundtrip_and_authentication():
    a, b = credential(), credential()
    salt, s = secrets.token_bytes(32), secrets.token_bytes(32)
    keys = {bytes(c): AESGCM(secrets.token_bytes(32)) for c in (a, b)}
    record = {'version': 1, 'salt': websafe_encode(salt), 'keys': []}
    for c in (a, b):
        nonce = secrets.token_bytes(12)
        record['keys'].append([websafe_encode(c), websafe_encode(nonce + keys[bytes(c)].encrypt(nonce, s, c))])

    def signed(selected, credentials, challenge_salt):
        assert challenge_salt == salt
        c = next(c for c in credentials if c.credential_id == selected.credential_id)
        return c, keys[bytes(c)]

    with patch.object(bwhardware, 'wrapping_key', signed):
        assert all(bwhardware.recover(record, c) == s.hex() for c in (a, b))
        record['keys'][0][1] = record['keys'][1][1]
        with pytest.raises(InvalidTag):
            bwhardware.recover(record, a)


@pytest.mark.parametrize('flags,message', [(1, 'verified'), (4, 'Present')])
def test_signed_assertion_requires_both_touch_and_verification(flags, message):
    private = ec.generate_private_key(ec.SECP256R1())
    cred = AttestedCredentialData.create(bytes(16), b'fixture', ES256.from_cryptography_key(private.public_key()))
    def reply(opts):
        client = CollectedClientData.create('webauthn.get', opts.challenge, bwhardware.ORIGIN)
        data = AuthenticatorData.create(hashlib.sha256(bwhardware.RP.encode()).digest(), flags, 1)
        signed = AuthenticatorAssertionResponse(client_data=client, authenticator_data=data,
                                                signature=private.sign(data + client.hash, ec.ECDSA(hashes.SHA256())))
        selection = Mock()
        selection.get_response.return_value = AuthenticationResponse(raw_id=cred.credential_id, response=signed)
        return selection
    client = Mock()
    client.get_assertion.side_effect = reply
    with pytest.raises(ValueError, match=message):
        bwhardware.wrapping_key(client, [cred], bytes(32))


@pytest.mark.parametrize('transition', ['lock', 'expiry', 'restart'])
@pytest.mark.parametrize('method', ['hardware', 'password'])
def test_stale_prompt_never_unlocks(transition, method):
    vault = Vault()
    backend = Mock()
    with patch.object(vault, 'prepare', lambda: setattr(vault, 'backend', backend)):
        token = vault.handle(['unlock-begin'], 1).decode()
    if transition == 'lock':
        vault.handle(['lock'], 1)
    elif transition == 'expiry':
        vault.deadline = 0
    else:
        vault = Vault()
    request = ['hardware', token, 'unlock', '00' * 32, ''] if method == 'hardware' else ['unlock', token, 'fixture']
    with pytest.raises(BackendError, match='expired'):
        vault.handle(request, 1)
    backend.request.assert_not_called()
    assert vault.backend is None and not vault.unlocked


def test_sdk_failure_locks_partial_session_and_consumes_ticket():
    vault = Vault()
    backend = Mock()
    backend.request.side_effect = [BackendError('rejected'), None]
    with patch.object(vault, 'prepare', lambda: setattr(vault, 'backend', backend)):
        token = vault.handle(['unlock-begin'], 1).decode()
        request = ['hardware', token, 'enroll', '00' * 32, 'fixture']
        with pytest.raises(BackendError, match='rejected'):
            vault.handle(request, 1)
        backend.request.assert_called_with('POST', '/lock')
        assert vault.backend is None and not vault.unlocked
        with pytest.raises(BackendError, match='expired'):
            vault.handle(request, 1)
