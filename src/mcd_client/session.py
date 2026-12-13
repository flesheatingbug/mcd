"""One open host: its API client, connection state, periodic sync and the offline snapshot."""
import time
import urllib.parse

from PySide6.QtCore import QObject, QTimer, Signal

from . import tasks
from .config import Snapshot
from .net import Endpoint, Host, HostError


class HostSession(QObject):
    status = Signal(bool, str)     # online, message
    info = Signal(dict)            # fresh /api/info
    account_changed = Signal(str)  # now acting as this host account

    def __init__(self, cfg, host_cfg):
        super().__init__()
        self.cfg = cfg
        self.hc = host_cfg
        self.api = Host(Endpoint(host_cfg))
        self.snap = Snapshot(host_cfg['id'])
        self.online = None
        self.last_info = self.snap.get(self._key('/api/info')) or {}
        self.clock_offset = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync)
        self.flush_timer = QTimer(self)
        self.flush_timer.timeout.connect(self.snap.flush)
        self.flush_timer.start(15000)

    def _key(self, key):
        acc = self.api.ep.run_as
        return key if not acc else 'as:%s|%s' % (acc, key)

    def account(self):
        """The host account this desktop acts as (from the host; falls back to the saved choice)."""
        return (self.last_info.get('account') or {}).get('current') or self.api.ep.run_as or ''

    def set_account(self, name):
        """Act as another host account from now on (like switching user on the host)."""
        self.hc['account'] = name
        self.cfg.save()
        self.api.close()
        self.api.ep.run_as = name
        self.last_info = dict(self.last_info, account=dict(self.last_info.get('account') or {}, current=name))
        self.account_changed.emit(name)
        self.sync()

    def start(self):
        self.sync()
        self.timer.start(max(5, int(self.cfg.settings.get('sync_seconds', 30))) * 1000)

    def stop(self):
        self.timer.stop()
        self.snap.flush()
        self.api.close()

    def _set_online(self, ok, msg=''):
        if ok != self.online:
            self.online = ok
            self.status.emit(ok, msg)
        elif not ok:
            self.status.emit(ok, msg)

    def sync(self):
        def got(res, err):
            if err is None:
                self.last_info = res
                self.clock_offset = res.get('time', time.time()) - time.time()
                self.info.emit(res)
        self.call('GET', '/api/info', cb=got, cache=True)

    def call(self, method, path, params=None, body=None, cb=None, owner=None, cache=False, timeout=30):
        key = self._key(path + ('?' + urllib.parse.urlencode(sorted(params.items())) if params else ''))

        def work():
            if method == 'GET':
                return self.api.request('GET', path, params, timeout=timeout)
            return self.api.request(method, path, params, body=body if body is not None else {}, timeout=timeout)

        def done(res, err):
            if err is None:
                self._set_online(True)
                if cache:
                    self.snap.put(key, res)
                if cb:
                    cb(res, None)
                return
            offline = isinstance(err, HostError) and err.status == 0
            if offline:
                self._set_online(False, str(err))
                if cache and self.snap.get(key) is not None and cb:
                    return cb(self.snap.get(key), None)
            if cb:
                cb(None, err)
        tasks.run(work, done, owner)

    def get(self, _path, _cb, owner=None, cache=False, **params):
        self.call('GET', _path, params or None, cb=_cb, owner=owner, cache=cache)

    def post(self, _path, body, cb=None, owner=None):
        self.call('POST', _path, body=body, cb=cb, owner=owner, timeout=120)

    def host_time(self):
        return time.time() + self.clock_offset
