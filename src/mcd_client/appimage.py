"""The Linux AppImage (MirrorCloneDesktop-x86_64.AppImage): add it to the app menu, install hosting from it.

Self-updating is in winupdate.py (the same updater as the Windows app, with the 'appimage' build from
latest.json). The AppImage's AppRun sets MCD_APPDIR (where the image is mounted) and MCD_CLIENT_EXEC
(the .AppImage file itself), see appimage/AppRun.
"""
import getpass
import os
import shutil
import subprocess
import tempfile

APPIMAGE = os.environ.get('APPIMAGE', '')            # the .AppImage file (set by the AppImage runtime)
APPDIR = os.environ.get('MCD_APPDIR', '')            # where it is mounted while it runs
HOME_APPS = os.path.expanduser('~/Applications')
TARGET = os.path.join(HOME_APPS, 'MirrorCloneDesktop.AppImage')
DATA = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
DESKTOP_FILE = os.path.join(DATA, 'applications', 'mcd-client.desktop')
ICON_FILE = os.path.join(DATA, 'icons', 'hicolor', 'scalable', 'apps', 'mcd-client.svg')


def active():
    return bool(APPIMAGE and APPDIR)


def bundle_dir():
    """The installer and program files inside the AppImage (used to install hosting), or None."""
    d = os.path.join(APPDIR, 'opt', 'mcd') if APPDIR else ''
    return d if d and os.path.exists(os.path.join(d, 'install.sh')) else None


# ---------------------------------------------------------------- app menu ("install")
def integrated():
    """True when the app menu entry points at this AppImage."""
    try:
        with open(DESKTOP_FILE) as f:
            return ('Exec="%s"' % APPIMAGE) in f.read()
    except OSError:
        return False


def integrate(move=True):
    """Put the AppImage in ~/Applications (unless it already lives somewhere the person chose), add it to the
    app menu with its icon, and point autostart at it. Returns the AppImage path now in use."""
    global APPIMAGE
    path = APPIMAGE
    if move and os.path.realpath(os.path.dirname(path)) != os.path.realpath(HOME_APPS):
        os.makedirs(HOME_APPS, exist_ok=True)
        shutil.copy2(path, TARGET + '.part')
        os.chmod(TARGET + '.part', 0o755)
        os.replace(TARGET + '.part', TARGET)
        path = TARGET
        if os.path.realpath(APPIMAGE).startswith(os.path.realpath(os.path.expanduser('~/Downloads'))):
            try:
                os.unlink(APPIMAGE)   # the copy in Downloads is no longer needed
            except OSError:
                pass
        APPIMAGE = path
        os.environ['APPIMAGE'] = os.environ['MCD_CLIENT_EXEC'] = path
    os.makedirs(os.path.dirname(ICON_FILE), exist_ok=True)
    shutil.copyfile(os.path.join(os.path.dirname(__file__), 'mcd-client.svg'), ICON_FILE)
    os.makedirs(os.path.dirname(DESKTOP_FILE), exist_ok=True)
    with open(DESKTOP_FILE, 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=Mirror Clone Desktop\nGenericName=Host desktop\n'
                'Comment=Open your servers as a native desktop, and host this computer (no screen streaming)\n'
                'Exec="%s" %%U\nIcon=mcd-client\nCategories=Network;System;\nKeywords=server;desktop;docker;remote;host;\n'
                'StartupWMClass=mcd-client\nTryExec=%s\nActions=Background;\n\n'
                '[Desktop Action Background]\nName=Start in the system tray\nExec="%s" --background\n' % (path, path, path))
    for cmd in (['update-desktop-database', os.path.dirname(DESKTOP_FILE)], ['gtk-update-icon-cache', '-q', os.path.join(DATA, 'icons', 'hicolor')]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True)
    from . import osdeps
    if osdeps.autostart_enabled():
        osdeps.set_autostart(True)   # rewrite it with the new path
    return path


def remove_integration():
    for p in (DESKTOP_FILE, ICON_FILE):
        try:
            os.unlink(p)
        except OSError:
            pass


# ---------------------------------------------------------------- hosting
def install_hosting():
    """Install the mcd-host system service from the files inside the AppImage (asks for the password with pkexec).

    The AppImage is mounted for this user only, so root cannot read it: copy the installer out first."""
    src = bundle_dir()
    if not src:
        raise RuntimeError('This app has no installer inside it.')
    if not shutil.which('pkexec'):
        raise RuntimeError('pkexec is missing. Install polkit, or run the installer from a terminal:\n'
                           'sudo ./install.sh --headless')
    work = tempfile.mkdtemp(prefix='mcd-install-')
    try:
        dst = os.path.join(work, 'mcd')
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__'))
        os.chmod(work, 0o755)
        r = subprocess.run(['pkexec', 'sh', os.path.join(dst, 'install.sh'), '--headless', '--auto-update', 'yes',
                            '--user', getpass.getuser()], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError((r.stdout + r.stderr).strip()[-1500:] or 'Not authorised.')
        return r.stdout
    finally:
        shutil.rmtree(work, ignore_errors=True)
