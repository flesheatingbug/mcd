"""Updates for the packaged apps that update themselves: the Windows app and the Linux AppImage
(from GitHub releases, see docs/UPDATES.md). A Linux install made with install.sh updates through
updates.py instead (root installs it).

Checks latest.json at start and every 6 hours. With automatic updates on (the default) the newer build is
downloaded and its SHA-256 checked in the background, then the app asks before restarting to install it.
Windows: installing quits the app and runs the Inno Setup installer silently; the installer starts the app again.
AppImage: the new .AppImage replaces the old file (same name and folder) and the app starts again in the tray.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from . import __version__, osdeps, tasks

REPO = os.environ.get('MCD_UPDATE_REPO', 'flesheatingbug/mcd')
MANIFEST_URL = os.environ.get('MCD_UPDATE_URL') or 'https://github.com/%s/releases/latest/download/latest.json' % REPO
CHECK_EVERY_MS = 6 * 3600 * 1000
DOWNLOAD_DIR = os.path.join(tempfile.gettempdir(), 'MirrorCloneDesktop-update')
APPIMAGE = sys.platform.startswith('linux') and bool(os.environ.get('APPIMAGE') and os.environ.get('MCD_APPDIR'))
PLATFORM = 'windows' if osdeps.WINDOWS else 'appimage'


def supported():
    """Only the packaged apps update themselves (Windows installer, Linux AppImage); a source checkout updates with git."""
    if APPIMAGE:
        return True
    return osdeps.WINDOWS and (osdeps.FROZEN or bool(os.environ.get('MCD_UPDATE_URL')))


def parse_version(v):
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)', str(v or ''))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': 'mcd-updater/' + __version__})
    return urllib.request.urlopen(req, timeout=timeout)


def fetch():
    """{'version', 'notes', 'file', 'url', 'sha256', 'size'} of the newest build for this app, or None if there is none."""
    try:
        with _get(MANIFEST_URL) as r:
            m = json.loads(r.read(1 << 20))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError('no release is published on GitHub yet')
        raise
    p = (m.get('platforms') or {}).get(PLATFORM)
    if not p or not p.get('url') or not p.get('sha256'):
        return None   # that release has no build for this app: not an update here
    return dict(p, version=m['version'], notes=m.get('notes', ''))


def _appimage_new():
    """Where the next AppImage is downloaded: next to the running one, so replacing it is a rename."""
    cur = os.environ['APPIMAGE']
    d = os.path.dirname(cur)
    if not os.access(d, os.W_OK) or not os.access(cur, os.W_OK):
        raise RuntimeError('Cannot replace %s (no permission). Use Settings → This app → Add to app menu, which moves '
                           'the app to ~/Applications, or download the new AppImage from GitHub.' % cur)
    return os.path.join(d, '.%s.new' % os.path.basename(cur))


def download(info):
    """Downloads the new build and checks its SHA-256. Returns the local path."""
    if APPIMAGE:
        dest = _appimage_new()
    else:
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        name = osdeps.safe_filename(os.path.basename(info.get('file') or 'MirrorCloneDesktop-Setup.exe'))
        dest = os.path.join(DOWNLOAD_DIR, name)
    want = info['sha256'].lower()
    if os.path.exists(dest) and _sha256(dest) == want:
        return dest
    tmp = dest + '.part'
    h = hashlib.sha256()
    with _get(info['url'], timeout=60) as r, open(tmp, 'wb') as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            h.update(b)
            f.write(b)
    if h.hexdigest() != want:
        os.unlink(tmp)
        raise RuntimeError('The downloaded update did not match its checksum, so it was thrown away.')
    os.replace(tmp, dest)
    if APPIMAGE:
        os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return dest


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 16), b''):
            h.update(b)
    return h.hexdigest()


def run_installer(path):
    """Starts the installer on its own (it waits for this app to close, then restarts it in the tray)."""
    if APPIMAGE:
        cur = os.environ['APPIMAGE']
        os.replace(path, cur)   # this process keeps running from the old, already mounted image
        subprocess.Popen(['sh', '-c', 'sleep 2; exec "$0" --background', cur], start_new_session=True, close_fds=True)
        return
    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([path, '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'], creationflags=flags, close_fds=True)


instance = None   # the app's Updater, once started (Windows app only)


class Updater(QObject):
    """One per app. State: 'idle', 'checking', 'current', 'available', 'downloading', 'ready', 'error'."""
    changed = Signal()

    def __init__(self, cfg, quit_app, parent=None):
        super().__init__(parent)
        self.cfg, self.quit_app = cfg, quit_app
        self.state, self.info, self.path, self.error = 'idle', None, None, ''
        self.timer = QTimer(self, interval=CHECK_EVERY_MS, timeout=self.check)

    @property
    def auto(self):
        return bool(self.cfg.settings.get('auto_update', True))

    def set_auto(self, on):
        self.cfg.settings['auto_update'] = bool(on)
        self.cfg.save()
        if on and self.state == 'available':
            self.fetch_installer()

    def start(self):
        self.timer.start()
        QTimer.singleShot(15000, self.check)   # let the app settle first

    def _set(self, state, error=''):
        self.state, self.error = state, error
        self.changed.emit()

    def check(self):
        if self.state in ('checking', 'downloading', 'ready'):
            return
        self._set('checking')
        tasks.run(fetch, self._got, self)

    def _got(self, info, err):
        if err:
            return self._set('error', str(getattr(err, 'message', err)))   # quiet; try again later
        if not info or parse_version(info['version']) <= parse_version(__version__):
            return self._set('current')
        self.info = info
        self._set('available')
        if self.auto:
            self.fetch_installer()

    def fetch_installer(self):
        if not self.info or self.state in ('downloading', 'ready'):
            return
        self._set('downloading')

        def done(path, err):
            if err:
                return self._set('error', str(getattr(err, 'message', err)))
            self.path = path
            self._set('ready')
        tasks.run(lambda: download(self.info), done, self)

    def install(self, quit_app):
        """Runs the installer and quits; downloads first if needed."""
        if self.state == 'ready' and self.path:
            run_installer(self.path)
            quit_app()
            return
        if self.state == 'available':
            self.fetch_installer()

            def go():
                if self.state == 'ready':
                    self.changed.disconnect(go)
                    self.install(quit_app)
                elif self.state == 'error':
                    self.changed.disconnect(go)
            self.changed.connect(go)


def ask_restart(updater, quit_app, parent=None):
    v = updater.info['version'] if updater.info else ''
    r = QMessageBox.question(parent, 'Update Mirror Clone Desktop',
                             'Version %s is ready to install. The app closes, updates and starts again in the tray '
                             '(%s).\n\nRestart and update now?' % (v, 'a few seconds' if APPIMAGE else 'about half a minute'),
                             QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
    if r == QMessageBox.Yes:
        updater.install(quit_app)


class UpdatesRow(QWidget):
    """The 'Updates' row in Settings → This app (same place as on Linux)."""

    def __init__(self, updater, parent=None):
        super().__init__(parent)
        self.u, self.quit_app = updater, updater.quit_app
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.b_check = QPushButton('Check now')
        self.b_check.clicked.connect(self.u.check)
        self.b_install = QPushButton('Install')
        self.b_install.clicked.connect(lambda: ask_restart(self.u, self.quit_app, self))
        h.addWidget(self.label, 1)
        h.addWidget(self.b_check)
        h.addWidget(self.b_install)
        self.auto = QCheckBox('Install updates automatically (asks before restarting)')
        self.auto.setChecked(self.u.auto)
        self.auto.toggled.connect(self.u.set_auto)
        self.u.changed.connect(self.show_state)
        self.show_state()
        if self.u.state in ('idle', 'error', 'current'):
            self.u.check()

    def show_state(self):
        v, s = __version__, self.u.state
        new = self.u.info['version'] if self.u.info else ''
        text = {
            'idle': 'Version %s' % v,
            'checking': 'Version %s · checking…' % v,
            'current': 'Version %s · up to date' % v,
            'available': 'Version %s · <b>%s is available</b>' % (v, new),
            'downloading': 'Version %s · downloading %s…' % (v, new),
            'ready': 'Version %s · <b>%s is ready</b>: restart to install it' % (v, new),
            'error': 'Version %s · could not check (%s)' % (v, self.u.error),
        }[s]
        self.label.setText(text)
        self.b_install.setVisible(s in ('available', 'ready'))
        self.b_install.setText('Restart and update' if s == 'ready' else 'Install %s' % new)
        self.b_check.setEnabled(s not in ('checking', 'downloading'))
