"""Editor-based vault item commands."""

import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

import click

from bwctl import normalized_uuid, run_bw

KINDS = {'login': (1, 'login'), 'note': (2, 'secureNote'), 'card': (3, 'card'), 'identity': (4, 'identity')}
METADATA = {'id', 'object', 'key', 'organizationId', 'collectionIds', 'attachments', 'passwordHistory',
            'creationDate', 'revisionDate', 'deletedDate', 'archivedDate'}


def request(*args, item=None):
    # bw expects base64 JSON on stdin, independently of the agent's transport encoding.
    data = b'' if item is None else base64.b64encode(json.dumps(item, allow_nan=False).encode())
    result = run_bw(['--response', *args], data)
    if not result['exit']:
        try:
            response = json.loads(base64.b64decode(result['stdout']))
            if response['success'] and isinstance(response['data'], dict):
                return response['data']
        except (ValueError, KeyError, TypeError):
            pass
    # Neither stream is safe to echo: even errors can contain item contents.
    raise click.ClickException(f'Bitwarden {args[0]} failed. Check the vault before retrying.')


def new_item(kind, name, username):
    type_id, field = KINDS[kind]
    template = request('get', 'template', f'item.{field.lower()}')['template']
    # Upstream templates include example credentials, card numbers and personal data.
    content = {k: '' if isinstance(v, str) else v for k, v in template.items()}
    if kind == 'login':
        content['username'] = username or ''
    return {'name': name or '', 'type': type_id, field: content, 'notes': '', 'fields': [],
            'favorite': False, 'reprompt': 0}


def fetch_item(uid):
    item = request('get', 'item', '--', uid)
    if item.get('id') != uid:
        raise click.ClickException('Bitwarden returned a different item. Nothing changed.')
    return item


def unique_keys(pairs):
    # Silently taking the last occurrence can discard a password or a whole login.
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate JSON keys.')
    return obj


def validate(original, draft):
    if not isinstance(draft, dict) or not isinstance(draft.get('name'), str) or not draft['name'].strip():
        raise ValueError('An item needs a non-empty name.')
    if type(draft.get('type')) is not int or draft['type'] != original['type'] or METADATA.intersection(draft):
        raise ValueError('Do not change the item type or add managed metadata.')
    for field in ('login', 'card', 'identity', 'secureNote', 'sshKey', 'bankAccount', 'driversLicense', 'passport'):
        if original.get(field) is not None and not isinstance(draft.get(field), dict):
            raise ValueError(f'Keep the {field} object.')
    if isinstance(draft.get('login'), dict) and 'fido2Credentials' in draft['login']:
        raise ValueError('Passkeys are managed separately.')


def edit_json(original):
    try:
        editor = shlex.split(os.environ.get('VISUAL') or os.environ.get('EDITOR') or 'vi')
    except ValueError:
        raise click.ClickException('Invalid quoting in VISUAL or EDITOR.') from None
    with tempfile.TemporaryDirectory(prefix='bwctl-', dir=os.environ['XDG_RUNTIME_DIR']) as directory:
        path = Path(directory) / 'item.json'
        path.write_text(json.dumps(original, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        env = dict(os.environ, TMPDIR=directory, XDG_CACHE_HOME=directory, XDG_STATE_HOME=directory)
        env.pop('BW_SESSION', None)
        while True:
            try:
                result = subprocess.run([*editor, str(path)], cwd=directory, env=env, stdout=2)
                if result.returncode:
                    raise click.ClickException('Editor exited unsuccessfully. Nothing changed.')
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError):
                raise click.ClickException('Could not edit the item. Nothing changed.') from None
            if not text.strip():
                return None
            try:
                draft = json.loads(text, object_pairs_hook=unique_keys)
                json.dumps(draft, allow_nan=False)
                if draft == original:
                    return None
                validate(original, draft)
                return draft
            except json.JSONDecodeError as error:
                message = f'Invalid JSON at line {error.lineno}, column {error.colno}.'
            except ValueError as error:
                message = str(error)
            if not click.confirm(f'{message} Reopen editor?', default=True):
                return None


def write_item(item):
    uid = item.get('id')
    metadata = {k: v for k, v in item.items() if k in METADATA}
    editable = {k: v for k, v in item.items() if k not in METADATA}
    if editable.get('login') is not None:
        editable['login'] = {k: v for k, v in item['login'].items() if k != 'fido2Credentials'}
    draft = edit_json(editable)
    if draft is None:
        click.echo('Nothing changed.', err=True)
        return
    if 'fido2Credentials' in (item.get('login') or {}):
        draft['login']['fido2Credentials'] = item['login']['fido2Credentials']
    if uid and fetch_item(uid).get('revisionDate') != item.get('revisionDate'):
        raise click.ClickException('Item changed while editing. Reopen it before saving.')
    args = ('edit', 'item', uid) if uid else ('create', 'item')
    saved = request(*args, item={**metadata, **draft})
    saved_id = normalized_uuid(saved.get('id') or '')
    if not saved_id or (uid and saved_id != uid):
        raise click.ClickException('Unexpected response. Check the vault before retrying.')
    click.echo(saved_id)
