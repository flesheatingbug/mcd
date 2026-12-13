"""Local control socket: lets the desktop app (and `mcd host pair` without sudo) talk to the
running agent on the same computer. Unix socket, one JSON line each way. The caller is
identified by the kernel (SO_PEERCRED): root, the agent's own user, or an admin (sudo/wheel)."""
import json
import logging
import os
import pwd
import socket
import struct
import threading

from . import accounts
from .util import ApiError

log = logging.getLogger('mcd-host')
ROOT_SOCK = '/run/mcd-host/control.sock'


def user_sock():
    base = os.environ.get('XDG_RUNTIME_DIR') or os.path.expanduser('~/.local/share/mcd-host')
    return os.path.join(base, 'mcd-host.sock')


def sock_path():
    return ROOT_SOCK if os.geteuid() == 0 else user_sock()


def _peer(conn):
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
                'host': os.uname().nodename, 'agent_user': accounts.self_name(),
                'default_account': accounts.default_account(), 'clients': len(st.list_clients())}
    if op == 'pair':
        acc = req.get('accounts') or ','.join(dict.fromkeys([user, 'root']))
        minutes = max(1, min(int(req.get('minutes') or 10), 60))
        code = st.new_pair_code(minutes, acc)
        return {'code': code, 'minutes': minutes, 'accounts': acc, 'fingerprint': ctx.fingerprint,
                'listen': ctx.listen, 'host': os.uname().nodename}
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
            uid, name = _peer(conn)
            f = conn.makefile('rwb')
            line = f.readline(65536)
            try:
                if not _allowed(uid, name):
                    raise ApiError(403, '%s is not allowed to manage hosting (needs sudo/wheel).' % name)
                out = _op(ctx, name, json.loads(line or b'{}'))
            except ApiError as e:
                out = {'error': e.message, 'status': e.status}
            except (ValueError, TypeError) as e:
                out = {'error': 'Bad request: %s' % e, 'status': 400}
            f.write(json.dumps(out).encode() + b'\n')
            f.flush()
        except OSError:
            pass


def start(ctx):
    path = sock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    os.chmod(path, 0o666)  # anyone may connect; _allowed() decides by the kernel-reported uid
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


def call(op, timeout=10, **kw):
    """Client side: ask the agent running on this computer. Raises ApiError."""
    last = None
    for path in (ROOT_SOCK, user_sock()):
        if not os.path.exists(path):
            continue
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(path)
        except OSError as e:
            last = e
            continue
        with s:
            f = s.makefile('rwb')
            f.write(json.dumps(dict(kw, op=op)).encode() + b'\n')
            f.flush()
            out = json.loads(f.readline() or b'{}')
        if 'error' in out:
            raise ApiError(out.get('status', 500), out['error'])
        return out
    raise ApiError(503, 'Hosting is not running on this computer.' + (' (%s)' % last if last else ''))
