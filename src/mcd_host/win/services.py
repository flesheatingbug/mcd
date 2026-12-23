"""Windows services: list, start/stop/restart, startup type, and their events from the event log."""
import re

import psutil

from ..util import ApiError, run

# the characters service names use; no wildcards or quotes, because the name goes to PowerShell
NAME = re.compile(r'^[\w .@()\-+{}#$]+$')
_ACTIVE = {'running': ('active', 'running'), 'stopped': ('inactive', 'dead'), 'paused': ('inactive', 'paused'),
           'start_pending': ('activating', 'starting'), 'continue_pending': ('activating', 'starting'),
           'stop_pending': ('deactivating', 'stopping'), 'pause_pending': ('deactivating', 'pausing')}
_START = {'automatic': 'enabled', 'manual': 'manual', 'disabled': 'disabled'}


def _name(n):
    if not n or not NAME.match(n):
        raise ApiError(400, 'Not a valid service name.')
    try:
        return psutil.win_service_get(n)
    except psutil.NoSuchProcess:
        raise ApiError(404, 'There is no service called %s.' % n)


def services():
    res = []
    for s in psutil.win_service_iter():
        try:
            active, sub = _ACTIVE.get(s.status(), ('inactive', s.status()))
        except (psutil.Error, OSError):
            continue
        try:
            start = _START.get(s.start_type(), s.start_type())
        except (psutil.Error, OSError):
            start = ''
        res.append({'name': s.name(), 'description': s.display_name(), 'load': 'loaded', 'active': active, 'sub': sub, 'enabled': start})
    return sorted(res, key=lambda r: r['name'].lower())


ACTIONS = {'start': "Start-Service -Name '%s'", 'stop': "Stop-Service -Force -Name '%s'", 'restart': "Restart-Service -Force -Name '%s'",
           'enable': "Set-Service -StartupType Automatic -Name '%s'", 'disable': "Set-Service -StartupType Disabled -Name '%s'"}


def action(name, act):
    if act not in ACTIONS:
        raise ApiError(400, 'Unknown service action.')
    _name(name)
    ps = "$ErrorActionPreference='Stop'; try { %s } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }" % (ACTIONS[act] % name)
    code, out, err = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', ps], timeout=90)
    if code != 0:
        raise ApiError(502, (err or out).strip() or 'Windows could not %s the service.' % act)
    return {'ok': True}


def status(name):
    _name(name)
    out = [run(['sc.exe', q, name])[1].strip() for q in ('queryex', 'qc')]
    return {'text': '\n\n'.join(out)}


def _events(log, query, lines):
    return run(['wevtutil.exe', 'qe', log, '/q:' + query, '/c:%d' % lines, '/rd:true', '/f:text'])[1].strip()


def journal(name, lines=300):
    """What the service control manager and the service itself wrote to the event log, newest first."""
    s = _name(name)
    lines = max(1, min(int(lines), 2000))
    shown = s.display_name()
    parts = []
    if "'" not in shown:
        parts.append(_events('System', "*[System[Provider[@Name='Service Control Manager']] and EventData[Data='%s']]" % shown, lines))
    for log in ('Application', 'System'):
        parts.append(_events(log, "*[System[Provider[@Name='%s']]]" % name, lines))
    return {'text': '\n\n'.join(p for p in parts if p) or 'No events for %s in the Windows event log.' % shown}


def can_read_journal(account):
    return True
