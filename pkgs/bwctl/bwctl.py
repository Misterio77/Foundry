"""Single-item Bitwarden reads for one Linux desktop session."""

import base64
import getpass
import html
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import subprocess
import time
from urllib.parse import quote
from uuid import UUID

import click
from click.shell_completion import BashComplete, CompletionItem, FishComplete, add_completion_class

from bwbackend import Backend, BackendError, BackendLost

PROFILE = Path.home() / '.local/share/bw-agent'
HARDWARE = PROFILE / 'hardware-v1.json'
FIELDS = ('password', 'username', 'totp', 'uri', 'notes')
IDLE = 15 * 60


def socket_path():
    return Path(os.environ['XDG_RUNTIME_DIR']) / 'bw-agent/socket'


def environment():
    env = os.environ.copy()
    env.pop('BW_SESSION', None)
    env['BITWARDENCLI_APPDATA_DIR'] = str(PROFILE)
    return env


def printable(value):
    return ''.join(c if c.isprintable() else ' ' for c in value)


def caller(pid):
    try:
        parent = int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1])
        return f'{pid} via {html.escape(printable(Path(f"/proc/{parent}/comm").read_text().strip()))}'
    except (OSError, IndexError, ValueError):
        return str(pid)


class Vault:
    def __init__(self):
        self.backend = None
        self.unlocked = False
        self.deadline = 0
        self.unlock_ticket = None
        self.index = None

    def drop(self):
        self.unlock_ticket = None
        self.unlocked = False
        self.index = None
        if self.backend is not None:
            self.backend.close()
            self.backend = None

    def lock(self):
        try:
            if self.unlocked:
                self.backend.request('POST', '/lock')
        except (BackendError, BackendLost):
            # Invalidate persisted unlock material even if the worker died.
            self.drop()
            subprocess.run(['bw', 'lock'], env=environment(), stdin=subprocess.DEVNULL,
                           capture_output=True, check=True, timeout=15)
        finally:
            self.drop()

    def expire(self):
        if self.backend and time.monotonic() >= self.deadline:
            self.lock()

    def prepare(self):
        if self.backend is None:
            self.backend = Backend(environment())
            self.deadline = time.monotonic() + 60
        try:
            state = self.backend.request('GET', '/status')['template']['status']
        except BackendLost:
            # bw serve exits before accepting requests when this profile isn't logged in.
            self.drop()
            result = subprocess.run(['bw', 'status'], env=environment(), stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=15)
            if result.returncode == 0 and json.loads(result.stdout).get('status') == 'unauthenticated':
                raise BackendError('The agent has its own profile. Run bwctl login, then bwctl unlock.') from None
            raise
        if state == 'unauthenticated':
            self.drop()
            raise BackendError('The agent has its own profile. Run bwctl login, then bwctl unlock.')

    def consume_ticket(self, token):
        if self.unlocked or not self.unlock_ticket or not secrets.compare_digest(token, self.unlock_ticket):
            raise BackendError('Unlock request expired or canceled; start again.')
        self.unlock_ticket = None

    def catalog(self):
        if self.index is None:
            items = self.backend.request('GET', '/list/object/items')['data']
            self.index = [(i['id'], i['name'], (i.get('login') or {}).get('username') or '') for i in items]
        return self.index

    def resolve(self, item, username=None):
        item_id = normalized_uuid(item)
        if item_id and username is None:
            return item_id
        matches = [uid for uid, _, _ in matching_items(self.catalog(), item, item_id, username)]
        if len(matches) > 1:
            if username is None:
                raise BackendError('Ambiguous item name. Use the UUID from bwctl list.')
            raise BackendError('Ambiguous item name and username. Use the UUID from bwctl list.')
        if not matches and username is not None:
            raise BackendError('No item matches that name or UUID and username.')
        return quote(matches[0] if matches else item, safe='')

    def handle(self, request, pid):
        self.expire()
        try:
            match request:
                case ['status']:
                    if self.backend and self.backend.process.poll() is not None:
                        self.lock()
                    return b'unlocked' if self.unlocked else b'locked'
                case ['lock']:
                    self.lock()
                    return b''
                case ['unlock-begin']:
                    if self.unlocked:
                        raise BackendError('The vault is already unlocked.')
                    self.prepare()
                    self.deadline = time.monotonic() + 300
                    self.unlock_ticket = secrets.token_hex(32)
                    return self.unlock_ticket.encode()
                case ['hardware', str(token), ('unlock' | 'enroll' | 'forget') as op, str(secret), str(password)]:
                    self.consume_ticket(token)
                    try:
                        self.unlocked = True  # Ensure partial SDK unlocks are locked on failure.
                        self.backend.request('POST', '/hardware/' + op, {'secret': secret, 'password': password})
                        if op != 'unlock':
                            self.lock()
                        else:
                            self.deadline = time.monotonic() + IDLE
                    except BaseException:
                        self.lock()
                        raise
                    return b''
                case ['unlock', str(token), str(password)] if password and '\n' not in password:
                    self.consume_ticket(token)
                    try:
                        self.unlocked = True  # A lost response doesn't prove the SDK stayed locked.
                        self.backend.request('POST', '/unlock', {'password': password})
                    except BaseException:
                        self.lock()
                        raise
                    self.deadline = time.monotonic() + IDLE
                    return b''
            if not self.unlocked:
                raise BackendError('Vault locked. Run bwctl unlock.')
            match request:
                case ['index']:
                    self.notify('browse item names', '', pid)
                    value = json.dumps(self.catalog()).encode()
                case ['sync']:
                    self.index = None
                    self.backend.request('POST', '/sync')
                    value = b''
                case ['get', str(field), str(item), *usernames] if field in FIELDS and item:
                    match usernames:
                        case []:
                            username = None
                        case [str(username)]:
                            pass
                        case _:
                            raise BackendError('Unsupported request.')
                    self.notify('read ' + field, item, pid)
                    data = self.backend.request('GET', f'/object/{field}/{self.resolve(item, username)}')
                    value = data['data'].encode()
                case ['fill', str(item)] if item:
                    self.notify('fill login', item, pid)
                    data = self.backend.request('GET', '/object/item/' + self.resolve(item))
                    login = data.get('login') or {}
                    value = json.dumps([login.get('username'), login.get('password'), bool(login.get('totp'))]).encode()
                case _:
                    raise BackendError('Unsupported request.')
            self.deadline = time.monotonic() + IDLE
            return value
        except BackendLost:
            self.lock()
            raise BackendError('Private Bitwarden backend lost. Run bwctl unlock.') from None

    @staticmethod
    def notify(action, item, pid):
        body = (html.escape(printable(item)[:120]) + ' · ' if item else '') + caller(pid)
        subprocess.run(['notify-send', '--app-name=bw-agent', '--expire-time=2500',
                        f'Bitwarden: {action}', body], check=True, timeout=3, capture_output=True)


def dispatch(conn, vault):
    conn.settimeout(2)
    pid, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        return
    try:
        with conn.makefile('rb') as reader:
            raw = reader.readline(8193)
        if len(raw) > 8192 or not raw.endswith(b'\n'):
            raise BackendError('Invalid request frame.')
        value = vault.handle(json.loads(raw), pid)
        reply = {'value': base64.b64encode(value).decode()}
    except BackendError as error:
        reply = {'error': str(error)}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError, subprocess.SubprocessError):
        reply = {'error': 'Vault operation failed.'}
    conn.sendall(json.dumps(reply).encode())


def serve():
    vault = Vault()
    def stop(*_):
        raise SystemExit
    signal.signal(signal.SIGTERM, stop)
    try:
        with socket.socket(socket.AF_UNIX) as server:
            path = socket_path()
            path.unlink(missing_ok=True)
            server.bind(str(path))
            path.chmod(0o600)
            server.listen(8)
            while True:
                vault.expire()
                server.settimeout(max(0.05, vault.deadline - time.monotonic()) if vault.backend else None)
                try:
                    conn, _ = server.accept()
                except TimeoutError:
                    continue
                with conn:
                    try:
                        dispatch(conn, vault)
                    except OSError:
                        pass
    finally:
        vault.drop()  # The service's ExecStopPost also locks the on-disk profile.


def rpc(*request):
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(45)
            conn.connect(str(socket_path()))
            conn.sendall(json.dumps(request).encode() + b'\n')
            with conn.makefile('rb') as reader:
                reply = json.load(reader)
    except (OSError, KeyError, json.JSONDecodeError):
        raise click.ClickException('Bitwarden agent unavailable. Check the graphical session and bw-agent.service.') from None
    if 'error' in reply:
        raise click.ClickException(reply['error'])
    return base64.b64decode(reply['value'])


@click.group(help=__doc__)
def cli():
    os.umask(0o077)


@cli.command()
def login():
    """Authenticate the separate agent profile using your personal API key."""
    PROFILE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.execvpe('bw', ['bw', 'login', '--apikey'], environment())


@cli.command()
@click.option('--gui', is_flag=True, help='Use graphical pinentry.')
@click.option('--password', is_flag=True, help='Use the master password even if hardware unlock is enrolled.')
def unlock(gui, password):
    """Unlock the agent profile interactively."""
    if gui:
        from bwmenu import graphical_unlock
        if not graphical_unlock(rpc, force_password=password):
            raise click.Abort()
    elif rpc('status') != b'unlocked':
        if not click.get_text_stream('stdin').isatty():
            raise click.ClickException('Unlock requires an interactive terminal.')
        ticket = rpc('unlock-begin').decode()
        if HARDWARE.exists() and not password:
            from bwhardware import unlock as hardware_unlock
            click.echo('Touch your security key when it blinks.', err=True)
            hardware_unlock(rpc, ticket, HARDWARE, lambda: getpass.getpass('FIDO2 PIN: '))
        else:
            rpc('unlock', ticket, getpass.getpass('Bitwarden master password: '))


@cli.group()
def hardware():
    """Manage hardware unlock for this agent profile."""


@hardware.command()
@click.option('--keys', type=click.IntRange(1, 4), default=1, show_default=True)
def enroll(keys):
    """Replace enrollment with one or more keys. Requires a fresh master password."""
    from bwhardware import enroll as hardware_enroll
    if not click.get_text_stream('stdin').isatty():
        raise click.ClickException('Enrollment requires an interactive terminal.')
    if HARDWARE.exists():
        click.confirm('Replace the existing hardware enrollment?', abort=True)
    rpc('lock')
    hardware_enroll(rpc, HARDWARE, keys, lambda: getpass.getpass('FIDO2 PIN: '),
                    lambda: getpass.getpass('Bitwarden master password: '))
    click.echo('Enrolled. Vault is locked; test bwctl unlock with each key.')


@hardware.command()
def forget():
    """Remove the SDK hardware unlock envelope and local credential records."""
    if not click.get_text_stream('stdin').isatty():
        raise click.ClickException('Removal requires an interactive terminal.')
    rpc('lock')
    ticket = rpc('unlock-begin').decode()
    rpc('hardware', ticket, 'forget', '', getpass.getpass('Bitwarden master password: '))
    HARDWARE.unlink(missing_ok=True)


@cli.command()
def lock():
    """Lock the vault and terminate the private backend."""
    rpc('lock')


@cli.command()
def status():
    """Show whether the agent holds an unlocked vault."""
    click.echo(rpc('status'))


@cli.command()
def sync():
    """Refresh the agent vault and invalidate the picker index."""
    rpc('sync')


def normalized_uuid(item):
    try:
        return str(UUID(item))
    except ValueError:
        return None


def matching_items(rows, item, item_id, username=None):
    item_name = item.casefold()
    for uid, name, user in rows:
        matches = uid == item_id if item_id else name.casefold() == item_name
        if matches and (username is None or user == username):
            yield uid, name, user


def search_items(rows, query):
    terms = tuple(term.casefold() for term in query)
    for row in rows:
        fields = tuple(field.casefold() for field in row)
        if all(any(term in field for field in fields) for term in terms):
            yield row


def completion_index():
    try:
        return json.loads(rpc('index'))
    except click.ClickException:
        return []


def completions(values, incomplete):
    prefix = incomplete.casefold()
    # Shell completion protocols reserve tabs and newlines as delimiters.
    matches = {value for value in values if value.isprintable() and value.casefold().startswith(prefix)}
    return [CompletionItem(value) for value in sorted(matches, key=lambda value: (value.casefold(), value))]


def complete_item(ctx, param, incomplete):
    return completions((name for _, name, _ in completion_index()), incomplete)


def complete_username(ctx, param, incomplete):
    item = ctx.params['item']
    rows = matching_items(completion_index(), item, normalized_uuid(item))
    return completions((user for _, _, user in rows), incomplete)


def complete_query(ctx, param, incomplete):
    query = ctx.params.get('query') or ()
    used = {term.casefold() for term in query}
    rows = search_items(completion_index(), query)
    return completions((value for _, name, user in rows for value in (name, user)
                        if value.casefold() not in used), incomplete)


@cli.command('list')
@click.argument('query', nargs=-1, shell_complete=complete_query)
def list_items(query):
    """List UUID, name and username. Every query term must match a column."""
    for row in search_items(json.loads(rpc('index')), query):
        click.echo('\t'.join(map(printable, row)))


@cli.command()
@click.argument('field', type=click.Choice(FIELDS))
@click.argument('item', shell_complete=complete_item)
@click.argument('username', required=False, shell_complete=complete_username)
def get(field, item, username):
    """Read one field by item name or UUID, optionally matching an exact username."""
    request = ('get', field, item)
    value = rpc(*request) if username is None else rpc(*request, username)
    click.echo(value, nl=not value.endswith(b'\n'))


def desktop(action, item=None):
    from bwmenu import select
    try:
        select(rpc, FIELDS, action, item)
    except click.ClickException as error:
        subprocess.run(['notify-send', '--app-name=bwctl', 'Bitwarden', error.format_message()], check=False)
        raise


@cli.command()
@click.argument('item', required=False)
def fill(item):
    """Fill a focused login by name or UUID; without ITEM, open the picker."""
    desktop('fill', item)


@cli.command()
@click.argument('action', required=False, type=click.Choice((*FIELDS, 'fill')))
def menu(action):
    """Select an item in wofi, then copy a field or fill a login."""
    desktop(action)


cli.command('serve', hidden=True)(serve)


# Preserve literal vault labels and let Readline quote names with spaces.
@add_completion_class
class VaultBashComplete(BashComplete):
    source_template = (BashComplete.source_template
                       .replace('read type value', 'read -r type value')
                       .replace('COMPREPLY+=($value)', 'COMPREPLY+=("$value")')
                       .replace('complete -o nosort', 'complete -o nosort -o filenames'))


@add_completion_class
class VaultFishComplete(FishComplete):
    source_template = (FishComplete.source_template
                       .replace('string split ","', 'string split --max 1 ","')
                       .replace('echo $metadata[2]', 'printf "%%s\\n" $metadata[2]'))


def main():
    cli(prog_name='bwctl')
