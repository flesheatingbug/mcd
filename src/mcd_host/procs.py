"""Processes from /proc, with CPU % measured between two calls."""
import os
import pwd
import signal
import threading
import time

from .util import ApiError, read

_lock = threading.Lock()
_last = {'t': 0.0, 'total': 0, 'per': {}}
CLK = os.sysconf('SC_CLK_TCK')
PAGE = os.sysconf('SC_PAGE_SIZE')


def _cpu_total():
    parts = read('/proc/stat').split('\n', 1)[0].split()[1:]
    return sum(int(x) for x in parts)


def _users():
    cache = {}

    def name(uid):
        if uid not in cache:
            try:
                cache[uid] = pwd.getpwuid(uid).pw_name
            except KeyError:
                cache[uid] = str(uid)
        return cache[uid]
    return name


def processes():
    uname = _users()
    total = _cpu_total()
    ncpu = os.cpu_count() or 1
    rows, per = [], {}
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        st = read('/proc/%s/stat' % pid)
        if not st:
            continue
        try:
            comm = st[st.index('(') + 1:st.rindex(')')]
            f = st[st.rindex(')') + 2:].split()
            ticks = int(f[11]) + int(f[12])
            rss = int(f[21]) * PAGE
            uid = os.stat('/proc/%s' % pid).st_uid
        except (ValueError, IndexError, OSError):
            continue
        per[pid] = ticks
        cmd = read('/proc/%s/cmdline' % pid).replace('\0', ' ').strip()
        rows.append({'pid': int(pid), 'name': comm, 'state': f[0], 'ppid': int(f[1]), 'user': uname(uid),
                     'rss': rss, 'threads': int(f[17]), 'cmd': cmd or '[%s]' % comm, '_t': ticks})
    with _lock:
        dt = total - _last['total']
        prev = _last['per']
        _last.update(total=total, per=per, t=time.time())
    for r in rows:
        t = r.pop('_t')
        r['cpu'] = round(100.0 * ncpu * (t - prev[str(r['pid'])]) / dt, 1) if dt > 0 and str(r['pid']) in prev else 0.0
    return rows


SIGNALS = {'term': signal.SIGTERM, 'kill': signal.SIGKILL, 'stop': signal.SIGSTOP, 'cont': signal.SIGCONT, 'hup': signal.SIGHUP}


def kill(pid, sig='term', account='root'):
    if account != 'root':
        try:
            owner = os.stat('/proc/%d' % pid).st_uid
        except OSError:
            raise ApiError(404, 'That process has already ended.')
        if owner != pwd.getpwnam(account).pw_uid:
            raise ApiError(403, 'That process belongs to another account. Switch to root to end it.')
    if sig not in SIGNALS:
        raise ApiError(400, 'Unknown signal.')
    try:
        os.kill(int(pid), SIGNALS[sig])
    except ProcessLookupError:
        raise ApiError(404, 'That process has already ended.')
    except PermissionError:
        raise ApiError(403, 'Not allowed to signal that process (it belongs to another user).')
    return {'ok': True}
