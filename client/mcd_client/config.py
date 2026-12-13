"""Saved hosts, client settings and the offline snapshot cache (all under the user's XDG folders)."""
import json
import os
import secrets
import tempfile

CONFIG_DIR = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'mcd')
CACHE_DIR = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'mcd')

DEFAULTS = {
    'resolution': 'window',      # 'window' (follow the window), 'fullscreen', or 'WxH'
    'scale': 1.0,                # UI scale of the drawn desktop, applied at start
    'background': True,          # keep running in the tray when windows close
    'start_hidden': False,       # start in the tray (used by autostart)
    'sync_seconds': 30,          # how often the host snapshot is refreshed while connected
    'theme': 'auto',             # 'auto' picks the look from the host OS
    'client_name': '',
    'lock': None,                # {'salt': hex, 'hash': hex}: password needed to open the client
    'lock_minutes': 0,           # also lock after this many idle minutes (0 = only when it starts)
}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Config:
    def __init__(self):
        self.path = os.path.join(CONFIG_DIR, 'config.json')
        d = _read(self.path, {})
        self.settings = dict(DEFAULTS, **d.get('settings', {}))
        self.hosts = d.get('hosts', [])
        self.relays = d.get('relays', [])   # [{'url', 'token', 'username'}] relays this client is signed in to
        if not self.settings['client_name']:
            self.settings['client_name'] = os.uname().nodename

    def save(self):
        _write(self.path, {'settings': self.settings, 'hosts': self.hosts, 'relays': self.relays})

    def host(self, hid):
        return next((h for h in self.hosts if h['id'] == hid), None)

    def add_host(self, name, endpoint, os_id):
        h = dict(endpoint, id=secrets.token_hex(6), name=name, os_id=os_id)
        self.hosts.append(h)
        self.save()
        return h

    def remove_host(self, hid):
        self.hosts = [h for h in self.hosts if h['id'] != hid]
        self.save()
        try:
            os.unlink(os.path.join(CACHE_DIR, hid + '.json'))
        except OSError:
            pass


class Snapshot:
    """Last known answers from a host, so its desktop opens instantly and can be browsed offline."""

    def __init__(self, hid):
        self.path = os.path.join(CACHE_DIR, hid + '.json')
        self.data = _read(self.path, {})
        self.dirty = False

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value
        self.dirty = True

    def flush(self):
        if self.dirty:
            # keep it small: at most 200 folder listings
            dirs = [k for k in self.data if k.startswith('/api/fs/list?')]
            for k in dirs[:-200]:
                del self.data[k]
            _write(self.path, self.data)
            self.dirty = False
