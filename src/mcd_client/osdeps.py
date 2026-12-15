"""The few things that differ between the computers the client runs on (Linux, Windows).

Everything else in the client is plain Qt and Python and runs the same everywhere.
"""
import os
import re
import socket
import sys

WINDOWS = sys.platform == 'win32'
FROZEN = bool(getattr(sys, 'frozen', False))   # running from the packaged .exe (PyInstaller)
# hosting this computer needs the POSIX host agent (systemd service, unix socket); not on Windows yet
CAN_HOST = not WINDOWS


def config_dir():
    if WINDOWS:
        return os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~\\AppData\\Roaming'), 'Mirror Clone Desktop')
    return os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'mcd')


def cache_dir():
    if WINDOWS:
        return os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local'),
                            'Mirror Clone Desktop', 'cache')
    return os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'mcd')


def hostname():
    try:
        return os.uname().nodename
    except AttributeError:          # Windows has no os.uname
        return os.environ.get('COMPUTERNAME') or socket.gethostname()


def user_key():
    """Something unique to the signed-in user, for the single-instance socket name."""
    if hasattr(os, 'getuid'):
        return str(os.getuid())
    return re.sub(r'[^A-Za-z0-9_.-]', '_', os.environ.get('USERNAME') or 'user')


def downloads_dir():
    d = os.path.join(os.path.expanduser('~'), 'Downloads')
    return d if os.path.isdir(d) else os.path.expanduser('~')


_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % i for i in range(1, 10)} | {'LPT%d' % i for i in range(1, 10)}


def safe_filename(name):
    """A host file name made safe to save on this computer (Windows forbids <>:"/\\|?* and some names)."""
    if not WINDOWS:
        return name.replace('/', '_') or '_'
    n = _BAD.sub('_', name).rstrip(' .') or '_'
    if n.split('.')[0].upper() in _RESERVED:
        n = '_' + n
    return n


def launch_command():
    """How to start this client again (for autostart)."""
    exe = os.environ.get('MCD_CLIENT_EXEC')
    if exe:
        return '"%s"' % exe if WINDOWS or ' ' in exe else exe
    if FROZEN:
        return '"%s"' % sys.executable
    py = sys.executable
    if WINDOWS:   # pythonw has no console window
        w = os.path.join(os.path.dirname(py), 'pythonw.exe')
        py = w if os.path.exists(w) else py
        return '"%s" -m mcd_client' % py
    return '%s -m mcd_client' % py


# ---- start at login ---------------------------------------------------------------------------------------------

_RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
_RUN_NAME = 'Mirror Clone Desktop'
_AUTOSTART_FILE = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'),
                               'autostart', 'mcd-client.desktop')


def autostart_enabled():
    if WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.QueryValueEx(k, _RUN_NAME)
            return True
        except OSError:
            return False
    return os.path.exists(_AUTOSTART_FILE)


def set_autostart(on):
    cmd = launch_command() + ' --background'
    if WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, _RUN_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, _RUN_NAME)
                except OSError:
                    pass
        return
    if on:
        os.makedirs(os.path.dirname(_AUTOSTART_FILE), exist_ok=True)
        with open(_AUTOSTART_FILE, 'w') as f:
            f.write('[Desktop Entry]\nType=Application\nName=Mirror Clone Desktop\nExec=%s\n'
                    'Icon=computer\nX-GNOME-Autostart-enabled=true\nX-KDE-autostart-after=panel\n' % cmd)
    elif os.path.exists(_AUTOSTART_FILE):
        os.unlink(_AUTOSTART_FILE)


def setup_app(app):
    """Per-OS touches once the QApplication exists."""
    if WINDOWS:
        try:   # own taskbar button and icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Flesheatingbug.MirrorCloneDesktop')
        except Exception:
            pass
        # Fusion looks the same as on Linux, so the drawn host desktop looks identical on every client
        app.setStyle('Fusion')
