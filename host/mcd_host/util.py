import os
import shutil
import subprocess


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def run(cmd, timeout=30, input=None, env=None):
    """Run a command, return (code, stdout, stderr) as text."""
    e = dict(os.environ, LC_ALL='C.UTF-8', SYSTEMD_COLORS='0', **(env or {}))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input, env=e)
    except FileNotFoundError:
        return 127, '', '%s is not installed' % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, '', 'timed out'
    return p.returncode, p.stdout, p.stderr


def have(cmd):
    return shutil.which(cmd) is not None


def privileged(cmd):
    """Prefix with `sudo -n` when not root (the installer adds narrow sudo rules)."""
    if os.geteuid() == 0:
        return cmd
    return ['sudo', '-n'] + cmd


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default
