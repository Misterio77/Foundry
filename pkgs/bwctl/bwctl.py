"""Bitwarden CLI and desktop shortcuts for one Linux session."""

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
import sys
import time
from uuid import UUID

import click
from click.shell_completion import BashComplete, CompletionItem, FishComplete, add_completion_class

from bwbackend import Backend, BackendError, MAX_FRAME, PROFILE, command, environment

HARDWARE = PROFILE / 'hardware-v1.json'
FIELDS = ('password', 'username', 'totp', 'uri', 'notes')
IDLE = 15 * 60


def socket_path():
    return Path(os.environ['XDG_RUNTIME_DIR']) / 'bw-agent/socket'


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
        self.backend = Backend()
        self.deadline = None
        self.unlock_ticket = None
        self.index = None

    def lock(self):
        self.unlock_ticket = self.deadline = self.index = None
        if self.backend.unlocked:
            self.backend.lock()
        else:
            self.backend.close()

    def expire(self):
        proc = self.backend.process
        if (self.deadline is not None and time.monotonic() >= self.deadline) or (proc and proc.poll() is not None):
            self.lock()

    def unlock(self, token, op, secret, password):
        self.consume_ticket(token)
        try:
            self.backend.unlock(op, secret, password)
        except BaseException:
            self.backend.lock()  # Even a failed SDK operation may have persisted a key.
            raise
        if op in ('enroll', 'forget'):
            self.lock()
        else:
            self.deadline = time.monotonic() + IDLE
        return b''

    def consume_ticket(self, token):
        if self.backend.unlocked or not self.unlock_ticket or not secrets.compare_digest(token, self.unlock_ticket):
            raise BackendError('Unlock request expired or canceled; start again.')
        self.unlock_ticket = None

    def catalog(self):
        if self.index is None:
            items = self.backend.read('list', 'items')['data']
            self.index = [(i['id'], i['name'], (i.get('login') or {}).get('username') or '') for i in items]
        return self.index

    def resolve(self, item, username=None):
        item_id = normalized_uuid(item)
        if item_id and username is None:
            return item_id
        return unique_item(self.catalog(), item, username) or item

    def handle(self, request, pid):
        self.expire()
        try:
            return self.dispatch(request, pid)
        finally:
            if not self.backend.unlocked:
                self.index = None
                if not self.unlock_ticket:
                    self.deadline = None

    def dispatch(self, request, pid):
        match request:
            case ['status']:
                return b'unlocked' if self.backend.unlocked else b'locked'
            case ['lock']:
                self.lock()
                return b''
            case ['unlock-begin']:
                if self.backend.unlocked:
                    raise BackendError('The vault is already unlocked.')
                self.backend.check_login()
                self.deadline = time.monotonic() + 300
                self.unlock_ticket = secrets.token_hex(32)
                return self.unlock_ticket.encode()
            case ['hardware', str(token), ('unlock' | 'enroll' | 'forget') as op, str(secret), str(password)]:
                return self.unlock(token, op, secret, password)
            case ['unlock', str(token), str(password)] if password and '\n' not in password:
                return self.unlock(token, 'password', '', password)
        if not self.backend.unlocked:
            raise BackendError('Vault locked. Run bwctl unlock.')
        match request:
            case ['bw', str(cwd), str(input_data), *args]:
                verb = command(args)
                self.notify('bw', verb, pid)
                if verb not in ('get', 'list', 'encode', 'generate', 'status', 'help'):
                    self.index = None
                value = self.backend.run(args, cwd, input_data)
            case ['index']:
                self.notify('browse item names', '', pid)
                value = json.dumps(self.catalog()).encode()
            case ['sync']:
                self.index = None
                self.backend.read('sync')
                value = b''
            case ['get', str(field), str(item), *users] if field in FIELDS and item and len(users) <= 1:
                self.notify('read ' + field, item, pid)
                data = self.backend.read('get', field, '--', self.resolve(item, *users))
                value = data['data'].encode()
            case ['fill', str(item)] if item:
                self.notify('fill login', item, pid)
                data = self.backend.read('get', 'item', '--', self.resolve(item))
                login = data.get('login') or {}
                value = json.dumps([login.get('username'), login.get('password'), bool(login.get('totp'))]).encode()
            case _:
                raise BackendError('Unsupported request.')
        self.deadline = time.monotonic() + IDLE
        return value

    @staticmethod
    def notify(action, item, pid):
        body = (html.escape(printable(item)[:120]) + ' · ' if item else '') + caller(pid)
        subprocess.run(['notify-send', '--app-name=bw-agent', '--expire-time=2500',
                        f'Bitwarden: {action}', body], check=True, timeout=3, capture_output=True)


def serve():
    import asyncio

    vault = Vault()
    gate = asyncio.Lock()

    async def dispatch(reader, writer):
        try:
            sock = writer.get_extra_info('socket')
            pid, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                return
            try:
                raw = await asyncio.wait_for(reader.readuntil(b'\n'), timeout=5)
                request = json.loads(raw)
                # Screen lock must not wait behind a stalled export or sync.
                proc = vault.backend.process
                if request == ['lock'] and gate.locked() and proc is not None:
                    proc.kill()
                async with gate:
                    value = await asyncio.to_thread(vault.handle, request, pid)
                reply = value if isinstance(value, dict) else {'value': base64.b64encode(value).decode()}
            except BackendError as error:
                reply = {'error': str(error)}
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError,
                    subprocess.SubprocessError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                reply = {'error': 'Vault operation failed.'}
            writer.write(json.dumps(reply).encode())
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    async def listen():
        path = socket_path()
        path.unlink(missing_ok=True)
        stop = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
        async with await asyncio.start_unix_server(dispatch, path=path, limit=MAX_FRAME):
            path.chmod(0o600)
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    async with gate:
                        await asyncio.to_thread(vault.expire)

    try:
        asyncio.run(listen())
    finally:
        vault.lock()


def rpc(*request):
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(45)
            conn.connect(str(socket_path()))
            frame = json.dumps(request).encode() + b'\n'
            if len(frame) > MAX_FRAME:
                raise click.ClickException('Request exceeds 64 MiB.')
            conn.sendall(frame)
            with conn.makefile('rb') as reader:
                reply = json.load(reader)
    except (OSError, KeyError, json.JSONDecodeError):
        raise click.ClickException('Bitwarden agent unavailable. Check the graphical session and bw-agent.service.') from None
    if 'error' in reply:
        raise click.ClickException(reply['error'])
    if 'exit' in reply:
        return reply
    return base64.b64decode(reply['value'])


@click.group(help=__doc__)
def cli():
    os.umask(0o077)


class NativeCommand(click.Command):
    def parse_args(self, ctx, args):
        # Even Click's UNPROCESSED mode consumes the literal `--` separator.
        ctx.params['args'] = args
        return []


def run_bw(args, data=b''):
    return rpc('bw', os.getcwd(), base64.b64encode(data).decode(), *args)


@cli.command('bw', cls=NativeCommand)
def native(args):
    """Run bw in the agent session, including commands that modify or export the vault."""
    try:
        verb = command(args)
    except BackendError as error:
        raise click.ClickException(str(error)) from None
    if verb in ('encode', 'generate', 'help', 'completion', 'sdk-version', '--help', '-h', '--version', '-v'):
        try:
            unlocked = rpc('status') == b'unlocked'
        except click.ClickException:
            unlocked = False
        if not unlocked:
            os.execvpe('bw', ['bw', *args], environment())
    # Read before acquiring the dispatcher so downstream pipeline stages never block it.
    data = b''
    if verb in ('create', 'edit', 'encode', 'move', 'share', 'send') and not sys.stdin.isatty():
        data = sys.stdin.buffer.read(MAX_FRAME)
    result = run_bw(args, data)
    sys.stdout.buffer.write(base64.b64decode(result['stdout']))
    sys.stderr.buffer.write(base64.b64decode(result['stderr']))
    sys.exit(result['exit'])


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


def unique_item(rows, item, username):
    matches = [uid for uid, _, _ in matching_items(rows, item, normalized_uuid(item), username)]
    if len(matches) > 1:
        if username is None:
            raise BackendError('Ambiguous item name. Use the UUID from bwctl list.')
        raise BackendError('Ambiguous item name and username. Use the UUID from bwctl list.')
    if not matches and username is not None:
        raise BackendError('No item matches that name or UUID and username.')
    return matches[0] if matches else None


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


@cli.command()
@click.argument('name', required=False)
@click.argument('username', required=False)
@click.option('--type', 'kind', type=click.Choice(['login', 'note', 'card', 'identity']),
              default='login', show_default=True)
def create(name, username, kind):
    """Open a new item in $EDITOR. Save changes to create it and print its UUID."""
    from bwedit import new_item, write_item
    if username is not None and kind != 'login':
        raise click.UsageError('USERNAME is only available for logins.')
    write_item(new_item(kind, name, username))


@cli.command()
@click.argument('item', shell_complete=complete_item)
@click.argument('username', required=False, shell_complete=complete_username)
def edit(item, username):
    """Edit an exact item name or UUID in $EDITOR, optionally matching a username."""
    from bwedit import fetch_item, write_item
    uid = normalized_uuid(item)
    if not uid or username is not None:
        try:
            uid = unique_item(json.loads(rpc('index')), item, username)
        except BackendError as error:
            raise click.ClickException(str(error)) from None
        if not uid:
            raise click.ClickException('No exact item match. Use the UUID from bwctl list.')
    write_item(fetch_item(uid))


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
