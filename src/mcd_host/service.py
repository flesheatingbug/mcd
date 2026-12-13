"""Turn hosting this computer on or off: the mcd-host system service.

The installer adds a polkit rule so admins (sudo/wheel) can start and stop just this
unit without a password; otherwise pkexec asks for one."""
import os
import shutil
import subprocess
import sys

UNIT = 'mcd-host.service'


def _sc(*args):
    r = subprocess.run(['systemctl', *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def status():
    if not shutil.which('systemctl'):
        return {'installed': False, 'active': False, 'enabled': False, 'note': 'systemd is not available'}
    rc, out = _sc('show', UNIT, '--property=LoadState,ActiveState,UnitFileState')
    props = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
    installed = props.get('LoadState') == 'loaded'
    return {'installed': installed, 'active': props.get('ActiveState') == 'active',
            'enabled': props.get('UnitFileState') == 'enabled', 'state': props.get('ActiveState', '')}


def set_hosting(on):
    """Enable+start or disable+stop the service. Returns (ok, message)."""
    st = status()
    if not st['installed']:
        return False, 'Hosting is not installed on this computer. Run the installer (sudo ./install.sh).'
    args = ['enable' if on else 'disable', '--now', UNIT]
    rc, out = _sc('--no-ask-password', *args) if os.geteuid() != 0 else _sc(*args)
    if rc != 0 and os.geteuid() != 0 and shutil.which('pkexec'):
        r = subprocess.run(['pkexec', 'systemctl', *args], capture_output=True, text=True)
        rc, out = r.returncode, (r.stdout + r.stderr).strip()
    if rc != 0:
        return False, out or 'systemctl failed'
    return True, 'Hosting is %s.' % ('on' if on else 'off')


def cli(argv):
    cmd = argv[0] if argv else 'status'
    if cmd in ('on', 'off'):
        ok, msg = set_hosting(cmd == 'on')
        print(msg)
        return 0 if ok else 1
    if cmd == 'status':
        st = status()
        if not st['installed']:
            print('Hosting is not installed on this computer.')
            return 1
        print('Hosting is %s%s.' % ('on' if st['active'] else 'off',
                                    '' if st['active'] == st['enabled'] else ' (starts at boot: %s)' % ('yes' if st['enabled'] else 'no')))
        if st['active']:
            from . import control
            try:
                s = control.call('status')
                print('Listening on %s, %d paired device(s).' % (s['listen'], s['clients']))
                print('Certificate fingerprint: %s' % s['fingerprint'])
            except Exception as e:
                print('(could not ask the agent: %s)' % e)
        return 0
    print('usage: mcd hosting {on,off,status}', file=sys.stderr)
    return 2
