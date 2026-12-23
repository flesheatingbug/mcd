import os
import shutil
import socket
import subprocess
import sys

WINDOWS = sys.platform == 'win32'
# the packaged Windows app has no console: without this every command would flash one up
NO_WINDOW = {'creationflags': 0x08000000} if WINDOWS else {}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def run(cmd, timeout=30, input=None, env=None, encoding=None):
    """Run a command, return (code, stdout, stderr) as text."""
    e = dict(os.environ, LC_ALL='C.UTF-8', SYSTEMD_COLORS='0', **(env or {}))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input, env=e,
                           errors='replace', encoding=encoding or ('oem' if WINDOWS else None), **NO_WINDOW)
    except FileNotFoundError:
        return 127, '', '%s is not installed' % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, '', 'timed out'
    return p.returncode, p.stdout, p.stderr


def hostname():
    return socket.gethostname()


def is_root():
    return not WINDOWS and os.geteuid() == 0


def have(cmd):
    return shutil.which(cmd) is not None


def privileged(cmd):
    """Prefix with `sudo -n` when not root (the installer adds narrow sudo rules)."""
    if is_root():
        return cmd
    return ['sudo', '-n'] + cmd


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default
