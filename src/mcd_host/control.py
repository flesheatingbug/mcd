"""Local control socket: lets the desktop app (and `mcd host pair` without sudo) talk to the
running agent on the same computer. One JSON line each way.

Linux: a Unix socket. The caller is identified by the kernel (SO_PEERCRED): root, the agent's own user, or an
admin (sudo/wheel). Windows: a port on 127.0.0.1 plus a key in control.json, in the account's own folder, so only
programs of that account (and administrators) can use it."""
import hmac
import json
import logging
import os
import secrets
import socket
import struct
import threading

from .osapi import WINDOWS, accounts
from .util import ApiError, hostname

log = logging.getLogger('mcd-host')
ROOT_SOCK = '/run/mcd-host/control.sock'


def user_sock():
    base = os.environ.get('XDG_RUNTIME_DIR') or os.path.expanduser('~/.local/share/mcd-host')
    return os.path.join(base, 'mcd-host.sock')


def sock_path():
    return ROOT_SOCK if os.geteuid() == 0 else user_sock()


def _peer(conn):
    import pwd
    pid, uid, gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
    try:
        return uid, pwd.getpwuid(uid).pw_name
    except KeyError:
        return uid, str(uid)


def _allowed(uid, name):
    return uid == 0 or uid == os.geteuid() or accounts.is_admin(name)


def _op(ctx, user, req):
    op = req.get('op')
    st = ctx.store
    if op == 'status':
        return {'version': ctx.version, 'listen': ctx.listen, 'fingerprint': ctx.fingerprint,
                'host': hostname(), 'agent_user': accounts.self_name(),
                'default_account': accounts.default_account(), 'clients': len(st.list_clients())}
    if op == 'pair':
        acc = req.get('accounts') or accounts.default_grant(user)
        minutes = max(1, min(int(req.get('minutes') or 10), 60))
        code = st.new_pair_code(minutes, acc)
        return {'code': code, 'minutes': minutes, 'accounts': acc, 'fingerprint': ctx.fingerprint,
                'listen': ctx.listen, 'host': hostname()}
    if op == 'shutdown' and WINDOWS:   # on Linux systemd stops the service
        ctx.stop()
        return {'ok': True, 'pid': os.getpid()}
    if op == 'clients':
        return {'clients': st.list_clients()}
    if op == 'revoke':
        return {'ok': bool(st.revoke(int(req.get('id'))))}
    if op == 'allow':
        acc = ','.join(x.strip() for x in str(req.get('accounts', '')).split(',') if x.strip())
        if not acc:
            raise ApiError(400, 'Name at least one account.')
        return {'ok': bool(st.set_accounts(int(req.get('id')), acc))}
    if op == 'update_check':
        from . import update
        return update.check()
    if op == 'update_status':
        from . import update
        return update.status()
    if op == 'update_apply':
        from . import update
        return update.apply()
    if op == 'update_auto':
        from . import update
        return update.set_auto(bool(req.get('on')))
    raise ApiError(404, 'Unknown control operation.')


def _serve_one(ctx, conn):
    with conn:
        try:
            conn.settimeout(30)
            f = conn.makefile('rwb')
            line = f.readline(65536)
            try:
                req = json.loads(line or b'{}')
                if WINDOWS:
                    name = accounts.self_name()
                    if not hmac.compare_digest(str(req.pop('key', '')).encode(), ctx.control_key.encode()):
                        raise ApiError(403, 'Not allowed to manage hosting.')
                else:
                    uid, name = _peer(conn)
                    if not _allowed(uid, name):
                        raise ApiError(403, '%s is not allowed to manage hosting (needs sudo/wheel).' % name)
                out = _op(ctx, name, req)
            except ApiError as e:
                out = {'error': e.message, 'status': e.status}
            except (ValueError, TypeError, AttributeError) as e:
                out = {'error': 'Bad request: %s' % e, 'status': 400}
            f.write(json.dumps(out).encode() + b'\n')
            f.flush()
        except OSError:
            pass


def _listen_windows(ctx):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    s.bind(('127.0.0.1', 0))
    ctx.control_key = secrets.token_urlsafe(32)
    path = os.path.join(ctx.state_dir, 'control.json')
    with open(path + '.tmp', 'w') as f:
        json.dump({'port': s.getsockname()[1], 'key': ctx.control_key, 'pid': os.getpid()}, f)
    os.replace(path + '.tmp', path)
    return s, path


def _listen_unix():
    path = sock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    os.chmod(path, 0o666)  # anyone may connect; _allowed() decides by the kernel-reported uid
    return s, path


def start(ctx):
    s, path = _listen_windows(ctx) if WINDOWS else _listen_unix()
    s.listen(8)

    def loop():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=_serve_one, args=(ctx, c), daemon=True).start()
    threading.Thread(target=loop, daemon=True, name='control').start()
    log.info('control socket %s', path)
    return path


def _addresses(state_dir):
    """Where the agent may be listening: (family, address, key)."""
    if not WINDOWS:
        return [(socket.AF_UNIX, p, None) for p in (ROOT_SOCK, user_sock()) if os.path.exists(p)]
    from .win import service
    try:
        with open(os.path.join(state_dir or service.state_dir(), 'control.json')) as f:
            d = json.load(f)
        return [(socket.AF_INET, ('127.0.0.1', int(d['port'])), d['key'])]
    except (OSError, ValueError, KeyError):
        return []


def call(op, timeout=10, state_dir=None, **kw):
    """Client side: ask the agent running on this computer. Raises ApiError."""
    last = None
    for family, address, key in _addresses(state_dir):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(address)
        except OSError as e:
            last = e
            continue
        if key:
            kw['key'] = key
        with s:
            f = s.makefile('rwb')
            f.write(json.dumps(dict(kw, op=op)).encode() + b'\n')
            f.flush()
            out = json.loads(f.readline() or b'{}')
        if 'error' in out:
            raise ApiError(out.get('status', 500), out['error'])
        return out
    raise ApiError(503, 'Hosting is not running on this computer.' + (' (%s)' % last if last else ''))
