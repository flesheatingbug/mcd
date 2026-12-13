"""systemd services: list, start/stop/restart/enable/disable, and their journal."""
import json
import re

from .util import ApiError, privileged, run

NAME = re.compile(r'^[A-Za-z0-9@._:\-\\]+$')


def _name(n):
    if not n or not NAME.match(n):
        raise ApiError(400, 'Not a valid unit name.')
    return n if '.' in n else n + '.service'


def services():
    code, out, err = run(['systemctl', 'list-units', '--type=service', '--all', '--output=json', '--no-pager'])
    if code != 0:
        raise ApiError(502, 'systemctl: ' + err.strip())
    units = {u['unit']: u for u in json.loads(out or '[]')}
    code, out, _ = run(['systemctl', 'list-unit-files', '--type=service', '--output=json', '--no-pager'])
    files = {f['unit_file']: f['state'] for f in json.loads(out or '[]')} if code == 0 else {}
    res = []
    for name in sorted(set(units) | {f for f in files if '@.' not in f}):
        u = units.get(name, {})
        res.append({'name': name, 'description': u.get('description', ''), 'load': u.get('load', 'not-loaded'),
                    'active': u.get('active', 'inactive'), 'sub': u.get('sub', 'dead'),
                    'enabled': files.get(name, '')})
    return res


ACTIONS = ('start', 'stop', 'restart', 'reload', 'enable', 'disable')


def action(name, act):
    if act not in ACTIONS:
        raise ApiError(400, 'Unknown service action.')
    name = _name(name)
    code, out, err = run(privileged(['systemctl', act, name]), timeout=90)
    if code != 0:
        msg = err.strip() or out.strip()
        if 'password is required' in msg or 'a terminal is required' in msg:
            msg = 'The agent is not allowed to manage services (see the sudo rule in the install guide).'
        raise ApiError(403 if 'not allowed' in msg or 'Access denied' in msg else 502, msg)
    return {'ok': True}


def status(name):
    name = _name(name)
    _, out, _ = run(['systemctl', 'status', '--no-pager', '--lines=0', name])
    return {'text': out}


def journal(name, lines=300):
    name = _name(name)
    code, out, err = run(['journalctl', '-u', name, '-n', str(int(lines)), '--no-pager', '-o', 'short-iso'])
    if code != 0 and not out:
        raise ApiError(502, err.strip() or 'journalctl failed')
    return {'text': out}
