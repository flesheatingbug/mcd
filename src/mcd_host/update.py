"""Updates from GitHub releases (see docs/UPDATES.md).

Every release has a manifest, latest.json, at a fixed URL. The host agent (root) checks it,
downloads the Linux tarball, checks its SHA-256 and runs the bundled installer in its own
systemd unit (the installer restarts this service). The app asks the agent over the control
socket, or runs `pkexec mcd update` when hosting is off."""
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request

from . import __version__
from .util import ApiError

log = logging.getLogger('mcd-host')
REPO = os.environ.get('MCD_UPDATE_REPO', 'flesheatingbug/mcd')
MANIFEST_URL = os.environ.get('MCD_UPDATE_URL') or 'https://github.com/%s/releases/latest/download/latest.json' % REPO
DEFAULTS = '/etc/default/mcd-host'
CHECK_EVERY = 6 * 3600

state = {'checked': 0, 'latest': None, 'notes': '', 'error': '', 'installing': False}


def parse_version(v):
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)', str(v or ''))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def newer(a, b=__version__):
    return parse_version(a) > parse_version(b)


def installed_version(root='/opt/mcd'):
    """Version on disk (may be newer than the running code after an update)."""
    try:
        with open(os.path.join(root, 'mcd_host', '__init__.py')) as f:
            m = re.search(r"__version__ = '([^']+)'", f.read())
            return m.group(1) if m else __version__
    except OSError:
        return __version__


def auto_enabled():
    v = os.environ.get('MCD_AUTO_UPDATE')
    try:
        with open(DEFAULTS) as f:
            for line in f:
                if line.startswith('MCD_AUTO_UPDATE='):
                    v = line.split('=', 1)[1].strip()
    except OSError:
        pass
    return (v or 'no').lower() in ('yes', '1', 'true', 'on')


def set_auto(on):
    if os.geteuid() != 0:
        raise ApiError(403, 'Only root can change automatic updates.')
    try:
        with open(DEFAULTS) as f:
            lines = [l for l in f.read().splitlines() if not l.startswith('MCD_AUTO_UPDATE=')]
    except OSError:
        lines = []
    lines.append('MCD_AUTO_UPDATE=%s' % ('yes' if on else 'no'))
    with open(DEFAULTS + '.tmp', 'w') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(DEFAULTS + '.tmp', DEFAULTS)
    return {'auto': bool(on)}


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': 'mcd-updater/' + __version__})
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_manifest():
    with _get(MANIFEST_URL) as r:
        m = json.loads(r.read(1 << 20))
    if not isinstance(m, dict) or 'version' not in m:
        raise ApiError(502, 'The update manifest is not valid.')
    return m


def check():
    """Returns the status dict; never raises for network problems (they go in 'error')."""
    try:
        m = fetch_manifest()
        state.update(checked=time.time(), latest=m['version'], notes=m.get('notes', ''), error='', manifest=m)
    except Exception as e:  # noqa: BLE001
        msg = str(getattr(e, 'message', e))
        if getattr(e, 'code', None) == 404:
            msg = 'no release is published on GitHub yet'
        state.update(checked=time.time(), error=msg)
    return status()


def status():
    cur = installed_version()
    latest = state.get('latest')
    return {'running': __version__, 'installed': cur, 'latest': latest, 'notes': state.get('notes', ''),
            'available': bool(latest and newer(latest, cur)), 'checked': state['checked'], 'error': state['error'],
            'installing': state['installing'], 'auto': auto_enabled(), 'manifest_url': MANIFEST_URL}


def apply(manifest=None):
    """Download, verify and install the Linux release. Root only. Returns at once; the
    installer runs in its own systemd unit because it restarts this service."""
    if os.geteuid() != 0:
        raise ApiError(403, 'Updating needs root (run: sudo mcd update).')
    if state['installing']:
        raise ApiError(409, 'An update is already being installed.')
    m = manifest or state.get('manifest') or fetch_manifest()
    if not newer(m['version'], installed_version()):
        return dict(status(), message='Already up to date (%s).' % installed_version())
    plat = (m.get('platforms') or {}).get('linux') or {}
    if not plat.get('url') or not plat.get('sha256'):
        raise ApiError(502, 'This release has no Linux download.')
    state['installing'] = True
    try:
        work = tempfile.mkdtemp(prefix='mcd-update-', dir='/var/tmp')
        tgz = os.path.join(work, 'mcd.tar.gz')
        h = hashlib.sha256()
        with _get(plat['url'], timeout=120) as r, open(tgz, 'wb') as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != plat['sha256'].lower():
            raise ApiError(502, 'The download does not match its checksum; not installing it.')
        with tarfile.open(tgz) as t:
            for mem in t.getmembers():
                if mem.name.startswith('/') or '..' in mem.name.split('/') or not (mem.isfile() or mem.isdir()):
                    raise ApiError(502, 'The download contains an unexpected path: %s' % mem.name)
            t.extractall(work)
        inst = next((os.path.join(d, 'install.sh') for d, _, fs in os.walk(work) if 'install.sh' in fs and 'src' in os.listdir(d)), None)
        if not inst:
            raise ApiError(502, 'The download has no installer.')
        log.info('installing update %s from %s', m['version'], plat['url'])
        cmd = ['sh', '-c', '"$0" --update > /var/log/mcd-update.log 2>&1; rm -rf "$1"', inst, work]
        if shutil.which('systemd-run'):
            subprocess.run(['systemd-run', '--unit=mcd-update-%d' % int(time.time()), '--collect', '--quiet', *cmd], check=True)
        else:
            subprocess.Popen(cmd, start_new_session=True)
    except Exception:
        state['installing'] = False
        raise
    return dict(status(), message='Installing %s. Hosting restarts in a moment.' % m['version'])


def loop():
    """Background check in the agent, so the app and clients can show 'update available'.
    Installing by itself is the mcd-update.timer's job (it runs even when hosting is off)."""
    time.sleep(60)
    while True:
        check()
        time.sleep(CHECK_EVERY)


def start_background():
    threading.Thread(target=loop, daemon=True, name='updates').start()


def cli(argv):
    import argparse
    ap = argparse.ArgumentParser(prog='mcd update', description='Check for and install Mirror Clone Desktop updates')
    ap.add_argument('--check', action='store_true', help='only check')
    ap.add_argument('--auto', choices=['on', 'off'], help='turn automatic updates on or off')
    ap.add_argument('--if-auto', action='store_true', help='install only if automatic updates are on (used by the timer)')
    a = ap.parse_args(argv)
    if a.if_auto and not auto_enabled():
        return 0
    if os.geteuid() != 0:
        from . import control
        try:
            if a.auto:
                control.call('update_auto', on=a.auto == 'on')
                print('Automatic updates %s.' % a.auto)
                return 0
            st = control.call('update_check')
            print(_describe(st))
            if st['available'] and not a.check:
                print(control.call('update_apply', timeout=180).get('message', ''))
            return 0
        except ApiError as e:
            print('%s\n(or run: sudo mcd update)' % e.message)
            return 1
    if a.auto:
        set_auto(a.auto == 'on')
        print('Automatic updates %s.' % a.auto)
        return 0
    st = check()
    print(_describe(st))
    if st['available'] and not a.check:
        print(apply()['message'])
    return 0 if not st['error'] else 1


def _describe(st):
    if st.get('error'):
        return 'Could not check for updates: %s' % st['error']
    if st.get('available'):
        return 'Update available: %s (installed %s).' % (st['latest'], st['installed'])
    return 'Up to date (%s).' % st['installed']
