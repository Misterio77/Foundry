import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
from urllib.parse import unquote_to_bytes, urlsplit

import click


def prompt_secret(label):
    if not (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')):
        raise click.ClickException('No graphical display. Use bwctl unlock in a terminal.')
    commands = (b'SETTITLE Bitwarden\nSETDESC Unlock the local Bitwarden agent.\n'
                + b'SETPROMPT ' + label + b':\nGETPIN\nBYE\n')
    result = subprocess.run(['pinentry-gnome3'], input=commands, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    data = bytearray()
    for line in result.stdout.split(b'\n'):
        if line.startswith(b'ERR '):
            code = line.split()[1:2]
            if code and code[0].isdigit() and int(code[0]) & 0xffff in (99, 198):
                return None  # Assuan canceled or fully canceled.
            raise click.ClickException('Graphical password prompt failed.')
        if line.startswith(b'D '):
            data.extend(unquote_to_bytes(line[2:]))
    if result.returncode or not data:
        return None
    return data.decode('utf-8')


def graphical_unlock(rpc, force_password=False):
    from bwctl import HARDWARE
    if rpc('status') == b'unlocked':
        return True
    if HARDWARE.exists() and not force_password:
        method = choose('Unlock Bitwarden', ('Use security key', 'Use master password'))
        if not method:
            return False
        if method == 'Use security key':
            return graphical_hardware_unlock(rpc, HARDWARE)
    rpc('prepare')
    password = prompt_secret(b'Master password')
    if not password:
        return False
    rpc('unlock', password)
    return True


def graphical_hardware_unlock(rpc, path):
    from bwhardware import unlock
    subprocess.run(['notify-send', '--app-name=bwctl', 'Bitwarden', 'Touch your security key when it blinks.'], check=False)
    def pin():
        value = prompt_secret(b'FIDO2 PIN')
        if not value:
            raise click.Abort()
        return value
    try:
        unlock(rpc, path, pin)
    except click.Abort:
        return False
    return True


def choose(prompt, choices, query=''):
    result = subprocess.run(['wofi', '--dmenu', '--conf', '/dev/null', '--cache-file', '/dev/null',
                             '--insensitive', '--no-custom-entry', '--prompt', prompt, '--search', query],
                            input='\n'.join(choices) + '\n', text=True, stdout=subprocess.PIPE)
    if result.returncode:
        return None
    selected = result.stdout.rstrip('\n')
    return selected if selected in choices else None


def active_window():
    try:
        return json.loads(subprocess.check_output(['hyprctl', 'activewindow', '-j'],
                                                 stderr=subprocess.DEVNULL))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return {}


def origin(url):
    u = urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname:
        return None
    return [u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80)]


def qute_helper():
    """Invoked by qutebrowser as a userscript, never with the URL in argv."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        sock.connect(sys.argv[1])
        with sock.makefile('rwb', buffering=0) as stream:
            try:
                site = origin(os.environ.get('QUTE_URL', ''))
            except ValueError:
                site = None
            stream.write(json.dumps(site).encode() + b'\n')
            if stream.readline(16) == b'insert\n':
                with open(os.environ['QUTE_FIFO'], 'w') as commands:
                    commands.write('mode-enter insert\n')
                stream.write(b'ok\n')


def qute_context(expected=None, enter_insert=False):
    # Ask the browser for the selected tab instead of yanking into the user's clipboard.
    helper = Path(sys.argv[0]).resolve().with_name('bwctl-qute-context')
    try:
        with tempfile.TemporaryDirectory(dir=os.environ['XDG_RUNTIME_DIR']) as directory, socket.socket(socket.AF_UNIX) as listener:
            address = str(Path(directory) / 'q')
            listener.bind(address)
            listener.listen(1)
            listener.settimeout(4)
            command = ':spawn --userscript ' + shlex.join([str(helper), address])
            subprocess.run(['qutebrowser', command], check=True, timeout=4,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            conn, _ = listener.accept()
            with conn, conn.makefile('rwb', buffering=0) as stream:
                conn.settimeout(4)
                current = json.loads(stream.readline(2048))
                if expected is not None and current != expected:
                    raise click.ClickException('The browser origin changed; refusing to fill.')
                if current and (enter_insert or expected is not None):
                    stream.write(b'insert\n')
                    if stream.readline(16) != b'ok\n':
                        raise click.ClickException('Could not enter qutebrowser insert mode.')
                return current
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        raise click.ClickException('Could not read the active qutebrowser tab.') from None


def select(rpc, fields, action, item=None):
    window = active_window()
    target = window.get('address')
    app = window.get('class', '').lower()
    qute = app in ('qutebrowser', 'org.qutebrowser.qutebrowser')
    site = qute_context(enter_insert=action != 'fill') if qute else None
    if not graphical_unlock(rpc):
        return
    if target and target != active_window().get('address'):
        raise click.ClickException('Focus changed before selection; canceled.')
    if item is None:
        rows = json.loads(rpc('index'))
        clean = lambda s: ''.join(c if c.isprintable() else ' ' for c in s)
        choices = {f'{clean(name)}  ·  {clean(user)}  [{n}]': uid
                   for n, (uid, name, user) in enumerate(rows, 1)}
        if not choices:
            raise click.ClickException('No items in the agent vault.')
        query = site[1].removeprefix('www.') if site else {'discord': 'discord.com', 'steam': 'steampowered.com'}.get(app, '')
        selected = choose('Bitwarden item', choices, query)
        if not selected:
            return
        item = choices[selected]
    action = action or choose('Copy field or fill', (*fields, 'fill'))
    if not action:
        return
    if action == 'fill':
        def check_focus():
            if not target or target != active_window().get('address'):
                raise click.ClickException('Focus changed or no Hyprland window; refusing to type.')
        check_focus()
        if qute and not site:
            raise click.ClickException('No HTTP(S) tab to fill.')
        if sys.stdin.isatty() and app in ('alacritty', 'kitty', 'foot', 'footclient', 'org.wezfurlong.wezterm', 'com.mitchellh.ghostty'):
            raise click.ClickException('Focus the login window and use the desktop fill binding, not a terminal.')
        username, password, has_totp = json.loads(rpc('fill', item))
        values = (username, password)
        if any(not isinstance(v, str) or not v or any(ord(c) < 32 or ord(c) == 127 for c in v) for v in values):
            raise click.ClickException('Cannot type an empty field or control characters.')
        if site:
            qute_context(expected=site)
        for args, data in [(['-'], values[0].encode()), (['-k', 'Tab'], b''), (['-'], values[1].encode())]:
            check_focus()
            if subprocess.run(['wtype', *args], input=data).returncode:
                raise click.ClickException('Could not type into the selected window.')
        if not has_totp:
            return
        try:
            value = rpc('get', 'totp', item)
        except click.ClickException:
            return  # Login was typed; the account may not support TOTP generation.
        action = 'totp'
    else:
        value = rpc('get', action, item)
    if not value:
        raise click.ClickException('Selected field is empty.')
    options = ['--sensitive'] if action in ('password', 'totp', 'notes') else []
    if subprocess.run(['wl-copy', *options], input=value).returncode:
        raise click.ClickException('Could not copy the field to the Wayland clipboard.')
