"""Processes, with CPU % measured between two calls."""
import threading
import time

import psutil

from ..util import ApiError

_lock = threading.Lock()
_last = {'t': 0.0, 'per': {}}
_static = {}   # (pid, start time) -> name, user, command line: slow to read and they never change


def _describe(p, key):
    if key not in _static:
        name = p.name()
        try:
            user = p.username().split('\\')[-1]
        except (psutil.Error, OSError):
            user = 'SYSTEM'   # protected system processes do not say
        try:
            cmd = ' '.join(p.cmdline())
        except (psutil.Error, OSError):
            cmd = ''
        _static[key] = (name, user, cmd or name)
    return _static[key]


def processes():
    with _lock:
        now, rows, per = time.monotonic(), [], {}
        dt, prev = now - _last['t'], _last['per']
        for p in psutil.process_iter():
            if p.pid == 0:
                continue   # the idle process: its "CPU time" is the time nothing ran
            try:
                with p.oneshot():
                    key = (p.pid, p.create_time())
                    name, user, cmd = _describe(p, key)
                    t = p.cpu_times()
                    used = t.user + t.system
                    rows.append({'pid': p.pid, 'name': name, 'state': 'R', 'ppid': p.ppid(), 'user': user,
                                 'rss': p.memory_info().rss, 'threads': p.num_threads(), 'cmd': cmd,
                                 'cpu': round(100.0 * max(0.0, used - prev[key]) / dt, 1) if key in prev and dt > 0 else 0.0})
                    per[key] = used
            except (psutil.Error, OSError):
                continue
        _last.update(t=now, per=per)
        for k in [k for k in _static if k not in per]:
            del _static[k]
        return rows


def kill(pid, sig='term', account=None):
    try:
        p = psutil.Process(int(pid))
        if sig in ('term', 'kill'):
            p.terminate()   # Windows has one way to end a process from outside
        elif sig == 'stop':
            p.suspend()
        elif sig == 'cont':
            p.resume()
        else:
            raise ApiError(400, 'Windows cannot do that to a process.')
    except psutil.NoSuchProcess:
        raise ApiError(404, 'That process has already ended.')
    except (psutil.AccessDenied, PermissionError):
        raise ApiError(403, 'Not allowed: it is a system process, belongs to another account, or needs administrator rights.')
    return {'ok': True}
