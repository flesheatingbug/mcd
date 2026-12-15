"""`mcd menu`: a menu in the terminal for a computer without a screen (also what plain `mcd` opens
on a headless install). It does what the apps do: pair a device with a QR code, list and remove
devices, add this computer to a relay, turn hosting on and off, and install updates."""
import getpass
import json
import os
import select
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

from . import __version__, control, links, qr, service, update
from .util import ApiError

COLOR = sys.stdout.isatty() and not os.environ.get('NO_COLOR')


def bold(s):
    return '\x1b[1m%s\x1b[0m' % s if COLOR else s


def dim(s):
    return '\x1b[2m%s\x1b[0m' % s if COLOR else s


def green(s):
    return '\x1b[32m%s\x1b[0m' % s if COLOR else s


def red(s):
    return '\x1b[31m%s\x1b[0m' % s if COLOR else s


def ask(prompt, default=''):
    try:
        v = input('%s%s: ' % (prompt, ' [%s]' % default if default else '')).strip()
    except EOFError:
        raise KeyboardInterrupt
    return v or default


def pause():
    ask(dim('Press Enter to go back'))


def mcd_cmd():
    return os.environ.get('MCD_CLIENT_EXEC') or shutil.which('mcd') or '/usr/local/bin/mcd'


def agent_status():
    st = service.status()
    if st.get('active'):
        try:
            st['info'] = control.call('status', timeout=3)
        except ApiError as e:
            st['info_error'] = e.message
    return st


def print_qr(link):
    try:
        print(qr.terminal(link, color=COLOR))
    except ValueError:
        print(dim('(the link is too long for a QR code; copy it instead)'))
    print(dim('Link (paste it in the desktop app: Add Host → Paste an mcd:// link):'))
    print(link)


# ---------------------------------------------------------------- menu items
def pair_device(st):
    if not st.get('active'):
        print(red('Hosting is off, so no device can pair or connect. Turn it on first (menu item 4).'))
        return pause()
    minutes = 10
    r = control.call('pair', minutes=minutes)
    addr = links.host_address(r['listen'])
    link = links.host_link(addr, r['fingerprint'], r['code'], r['host'])
    before = {c['id'] for c in control.call('clients')['clients']}
    print()
    print(bold('Pair a device with %s' % r['host']))
    print('Scan this with the Android app (Scan QR code):')
    print_qr(link)
    print()
    print('Or type it in:  address %s   code %s %s   (one use, %d minutes)' % (bold(addr), r['code'][:3], r['code'][3:], minutes))
    print('The device must show this certificate fingerprint:')
    print('  ' + r['fingerprint'])
    print('It may act as: %s' % r['accounts'].replace('*', 'any account'))
    print()
    print(dim('Waiting for the device… press Enter to go back.'))
    end = time.time() + minutes * 60
    while time.time() < end:
        ready, _, _ = select.select([sys.stdin], [], [], 2)
        if ready:
            sys.stdin.readline()
            return
        try:
            new = [c for c in control.call('clients')['clients'] if c['id'] not in before]
        except ApiError:
            continue
        if new:
            print(green('Paired: %s' % ', '.join(c['name'] for c in new)))
            return pause()
    print('The code expired.')
    pause()


def devices(st):
    if not st.get('active'):
        print(red('Hosting is off. Turn it on to see and change paired devices.'))
        return pause()
    while True:
        rows = control.call('clients')['clients']
        print()
        print(bold('Devices that can open this computer'))
        if not rows:
            print('  None yet. Pair one with menu item 1.')
        for c in rows:
            seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c.get('last_seen') else 'never'
            print('  %3d  %-28s as %-18s last seen %s' % (c['id'], c['name'][:28], (c.get('accounts') or '*').replace('*', 'any'), seen))
        print()
        print('  r <id>  remove a device      a <id>  change the accounts it may act as      Enter  back')
        v = ask('Choice').split()
        if not v:
            return
        try:
            cid = int(v[1]) if len(v) > 1 else int(ask('Device id'))
        except ValueError:
            print(red('Give the number in the first column.'))
            continue
        if v[0] == 'r':
            if ask('Remove device %d? It can no longer open this computer. (y/N)' % cid).lower() == 'y':
                print('Removed.' if control.call('revoke', id=cid)['ok'] else 'No device with that id.')
        elif v[0] == 'a':
            acc = ask('Accounts, comma separated (e.g. %s,root; * = any account)' % os.environ.get('MCD_USER', 'tomas'))
            if acc:
                print('Done.' if control.call('allow', id=cid, accounts=acc)['ok'] else 'No device with that id.')


def norm_relay(text):
    """Same rule as the apps: keep a scheme; without one, plain http for a LAN address or port 7421, else https."""
    import ipaddress
    u = text.strip().rstrip('/')
    if '://' in u:
        return u
    host = u.split('/', 1)[0]
    name, _, port = host.rpartition(':') if host.count(':') == 1 else (host, '', '')
    try:
        private = ipaddress.ip_address(name.strip('[]')).is_private
    except ValueError:
        private = name.endswith('.local') or name.endswith('.lan') or '.' not in name
    return ('http://' if private or port == '7421' else 'https://') + u


class Relay:
    def __init__(self, url):
        self.url = url
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.csrf = ''

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={'Content-Type': 'application/json', 'User-Agent': 'mcd/' + __version__,
                                              'X-CSRF-Token': self.csrf})
        try:
            with self.op.open(req, timeout=60) as r:
                j = json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read() or b'{}')
            except ValueError:
                j = {}
            err = ApiError(e.code, j.get('error') or 'The relay said %d.' % e.code)
            err.need_totp = bool(j.get('needTotp'))
            raise err
        except urllib.error.URLError as e:
            raise ApiError(502, 'Cannot reach %s (%s).' % (self.url, e.reason))
        self.csrf = j.get('csrf') or self.csrf
        return j


def add_to_relay(st):
    if not st.get('active'):
        print(red('Hosting is off. Turn it on first; the relay connects to this computer.'))
        return pause()
    print()
    print(bold('Add this computer to an mcd relay'))
    print('The relay must be on the same network as this computer. You need an administrator account on it.')
    rel = Relay(norm_relay(ask('Relay address (e.g. 192.168.1.5:7421)')))
    user = ask('User name')
    pw = getpass.getpass('Password: ')
    body = {'username': user, 'password': pw}
    try:
        try:
            rel.call('POST', '/api/gui/login', body)
        except ApiError as e:
            if not getattr(e, 'need_totp', False):
                raise
            body['totp'] = ask('Authenticator code')
            rel.call('POST', '/api/gui/login', body)
        info = st['info']
        r = control.call('pair', minutes=5, accounts='*')
        name = ask('Name on the relay', info.get('host') or socket.gethostname())
        addr = ask('Address the relay uses to reach this computer', links.host_address(info['listen']))
        h = rel.call('POST', '/api/gui/hosts', {'address': addr, 'code': r['code'], 'fingerprint': r['fingerprint'], 'name': name})
        print(green('Added %s to %s.' % (h.get('name', name), rel.url)))
        print('Devices signed in to the relay can now open it (an administrator chooses who on the relay\'s Users page).')
    except ApiError as e:
        print(red(e.message))
    pause()


def toggle_hosting(st):
    on = not st.get('active')
    if not st.get('installed'):
        print(red('Hosting is not installed. Run the installer: sudo ./install.sh --headless'))
        return pause()
    ok, msg = service.set_hosting(on)
    print(green(msg) if ok else red(msg))
    time.sleep(1.5 if ok and on else 0)


def updates(st):
    while True:
        print()
        print(bold('Updates'))
        try:
            s = control.call('update_check', timeout=60) if st.get('active') else update.check()
        except ApiError as e:
            s = dict(update.status(), error=e.message)
        print('  This computer has version %s.' % s['installed'])
        if s.get('error'):
            print('  ' + red('Could not check: %s' % s['error']))
        elif s.get('available'):
            print('  ' + green('Version %s is available.' % s['latest']) + '  ' + dim(s.get('notes', '')))
        else:
            print('  Up to date.')
        print('  Install updates automatically: %s' % ('on' if s.get('auto') else 'off'))
        print()
        opts = ['i  install now'] if s.get('available') else []
        print('  ' + '      '.join(opts + ['a  turn automatic updates %s' % ('off' if s.get('auto') else 'on'), 'c  check again', 'Enter  back']))
        v = ask('Choice').lower()
        if not v:
            return
        if v == 'i' and s.get('available'):
            run_root(st, 'update_apply', ['update'])
        elif v == 'a':
            on = not s.get('auto')
            run_root(st, 'update_auto', ['update', '--auto', 'on' if on else 'off'], on=on)


def run_root(st, op, argv, **kw):
    """Do a root-only thing through the running agent, or with sudo when hosting is off."""
    if os.geteuid() == 0:
        if op == 'update_apply':
            print(update.apply()['message'])
        else:
            update.set_auto(kw['on'])
            print('Done.')
        return
    if st.get('active'):
        try:
            r = control.call(op, timeout=180, **kw)
            print(r.get('message', 'Done.'))
            return
        except ApiError as e:
            print(red(e.message))
    print(dim('Asking for your password with sudo…'))
    subprocess.call(['sudo', mcd_cmd(), *argv])


def fingerprint(st):
    print()
    if st.get('info'):
        print('Certificate fingerprint (devices must see this when pairing):')
        print('  ' + st['info']['fingerprint'])
    else:
        print('Hosting is off. Run: sudo mcd host fingerprint')
    pause()


# ---------------------------------------------------------------- main loop
ITEMS = [('1', 'Pair a device (QR code)', pair_device), ('2', 'Paired devices', devices),
         ('3', 'Add this computer to a relay', add_to_relay), ('4', None, toggle_hosting),
         ('5', 'Updates', updates), ('6', 'Certificate fingerprint', fingerprint)]


def header(st):
    print()
    print(bold('Mirror Clone Desktop %s' % __version__) + dim('  ·  %s' % socket.gethostname()))
    if not st.get('installed'):
        print('  Hosting: ' + red('not installed') + dim('  (sudo ./install.sh --headless)'))
    elif st.get('active'):
        info = st.get('info') or {}
        addr = links.host_address(info.get('listen', ''))
        print('  Hosting: ' + green('on') + ' at %s, %s paired device(s)' % (bold(addr), info.get('clients', '?')))
    else:
        print('  Hosting: ' + red('off'))
    u = update.state
    if u.get('latest') and update.newer(u['latest'], update.installed_version()):
        print('  ' + green('Update %s is available' % u['latest']) + ' (menu item 5)')
    print()


def main(argv=None):
    if not sys.stdin.isatty():
        print('mcd menu needs a terminal. Commands: mcd host pair, mcd hosting on|off, mcd update', file=sys.stderr)
        return 2
    try:
        update.check()  # quietly; shows "update available" in the header
    except Exception:  # noqa: BLE001
        pass
    try:
        while True:
            st = agent_status()
            header(st)
            for key, label, _ in ITEMS:
                if key == '4':
                    label = 'Turn hosting %s' % ('off' if st.get('active') else 'on')
                print('  %s  %s' % (bold(key), label))
            print('  %s  Quit' % bold('q'))
            v = ask('\nChoice').lower()
            if v in ('q', 'quit', 'exit'):
                return 0
            fn = next((f for k, _, f in ITEMS if k == v), None)
            if not fn:
                continue
            try:
                fn(st)
            except ApiError as e:
                print(red(e.message))
                pause()
    except KeyboardInterrupt:
        print()
        return 0
