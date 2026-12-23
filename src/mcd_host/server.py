"""HTTPS server: JSON API, file streaming and the terminal upgrade."""
import hashlib
import json
import logging
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, docker, files, jobs
from .osapi import WINDOWS, accounts, packages, procs, services, sysinfo, term, worker
from .store import Store
from .util import ApiError, hostname

log = logging.getLogger('mcd-host')
ROUTES = []


def route(method, pattern, auth=True):
    def deco(fn):
        ROUTES.append((method, re.compile('^' + pattern + '$'), auth, fn))
        return fn
    return deco


# ---------------------------------------------------------------- pairing and info
_pair_fails = []


@route('GET', '/api/hello', auth=False)
def hello(ctx, req):
    i = sysinfo.os_release()
    return {'app': 'mcd-host', 'version': __version__, 'hostname': hostname(),
            'os': i.get('PRETTY_NAME', 'Linux'), 'os_id': i.get('ID', 'linux')}


@route('POST', '/api/pair', auth=False)
def pair(ctx, req):
    now = time.time()
    _pair_fails[:] = [t for t in _pair_fails if now - t < 60]
    if len(_pair_fails) >= 5:
        raise ApiError(429, 'Too many wrong codes. Wait a minute and make a new code on the host.')
    body = req.json()
    code = str(body.get('code', '')).strip().replace(' ', '')
    name = str(body.get('name', 'client')).strip()[:80] or 'client'
    granted = ctx.store.use_pair_code(code)
    if granted is None:
        _pair_fails.append(now)
        raise ApiError(403, 'That pairing code is wrong or has expired. Run "mcd host pair" on the host for a new one.')
    cid, token = ctx.store.add_client(name, granted)
    log.info('paired client %d (%s) from %s, accounts %s', cid, name, req.addr, granted)
    return {'token': token, 'client_id': cid, 'accounts': granted}


def clean_accounts(v):
    if isinstance(v, list):
        v = ','.join(v)
    v = ','.join(a.strip() for a in str(v or '').split(',') if a.strip())
    if not v:
        raise ApiError(400, 'Choose at least one account.')
    return v


def need_manager(req):
    if not accounts.is_manager(req.client):
        raise ApiError(403, 'Only a device that may act as root can manage devices and pairing codes.')


@route('POST', '/api/pair/code')
def pair_code(ctx, req):
    """A device that may act as root (for example an mcd relay) can make one-time codes for other devices."""
    need_manager(req)
    b = req.json()
    minutes = max(1, min(60, int(b.get('minutes', 10))))
    acc = clean_accounts(b.get('accounts') or accounts.default_account())
    code = ctx.store.new_pair_code(minutes, acc)
    log.info('pairing code (%s) made by client %d (%s)', acc, req.client['id'], req.client['name'])
    return {'code': code, 'minutes': minutes, 'accounts': acc}


@route('GET', '/api/info')
def info(ctx, req):
    i = sysinfo.info()
    i['account'] = account_info(req)
    i['home'] = accounts.home(req.account)
    from . import update
    u = update.status()
    i['agent']['update'] = {'latest': u['latest'], 'available': u['available'], 'auto': u['auto']}
    return i


def account_info(req):
    return {'current': req.account, 'default': accounts.default_account(), 'allowed': accounts.allowed_list(req.client),
            'admin': accounts.is_admin(req.account), 'manager': accounts.is_manager(req.client)}


@route('GET', '/api/accounts')
def accounts_list(ctx, req):
    allowed = set(accounts.allowed_list(req.client))
    out = []
    for p in accounts.login_accounts():
        v = accounts.account_view(p)
        v['allowed'] = accounts.account_name(p) in allowed
        out.append(v)
    return dict(account_info(req), accounts=out)


@route('GET', '/api/clients')
def clients(ctx, req):
    rows = ctx.store.list_clients()
    if not accounts.is_manager(req.client):
        rows = [r for r in rows if r['id'] == req.client['id']]
    return {'clients': rows, 'you': req.client['id'], 'manager': accounts.is_manager(req.client)}


@route('POST', '/api/clients/revoke')
def revoke(ctx, req):
    cid = int(req.json().get('id', 0))
    if cid != req.client['id']:
        need_manager(req)
    return {'ok': ctx.store.revoke(cid)}


@route('POST', '/api/clients/accounts')
def client_accounts(ctx, req):
    need_manager(req)
    b = req.json()
    cid = int(b.get('id', 0))
    acc = clean_accounts(b.get('accounts'))
    if cid == req.client['id'] and not ('*' in acc.split(',') or 'root' in acc.split(',')):
        raise ApiError(400, 'You would lock yourself out of managing devices. Change this from another device or with mcd host allow on the host.')
    ctx.store.set_accounts(cid, acc)
    log.info('client %d may now act as %s (changed by %s)', cid, acc, req.client['name'])
    return {'ok': True}


# ---------------------------------------------------------------- files (as the chosen account)
def fs(req, op, *args):
    if req.account == accounts.self_name():
        return {'list': files.listdir, 'stat': files.stat_path, 'mkdir': files.mkdir, 'rename': files.rename,
                'copy': files.copy, 'trash': files.trash, 'delete': files.delete, 'places': files.places}[op](*args)
    return worker.for_account(req.account).call(op, *args)


@route('GET', '/api/fs/places')
def fs_places(ctx, req):
    return {'places': fs(req, 'places')}


@route('GET', '/api/fs/list')
def fs_list(ctx, req):
    return fs(req, 'list', req.q('path'))


@route('GET', '/api/fs/stat')
def fs_stat(ctx, req):
    return fs(req, 'stat', req.q('path'))


@route('POST', '/api/fs/mkdir')
def fs_mkdir(ctx, req):
    return fs(req, 'mkdir', req.json().get('path'))


@route('POST', '/api/fs/rename')
def fs_rename(ctx, req):
    b = req.json()
    return fs(req, 'rename', b.get('src'), b.get('dst'))


@route('POST', '/api/fs/copy')
def fs_copy(ctx, req):
    b = req.json()
    return fs(req, 'copy', b.get('src'), b.get('dst'))


@route('POST', '/api/fs/trash')
def fs_trash(ctx, req):
    return fs(req, 'trash', req.json().get('path'))


@route('POST', '/api/fs/delete')
def fs_delete(ctx, req):
    return fs(req, 'delete', req.json().get('path'))


# ---------------------------------------------------------------- docker (root, sudo or docker group)
def need_docker(req):
    if not accounts.can_docker(req.account):
        raise ApiError(403, '%s is not allowed to use Docker (needs root, sudo or the docker group). Switch account in the top bar.' % req.account)


@route('GET', '/api/docker/containers')
def dk_containers(ctx, req):
    need_docker(req)
    return {'containers': docker.containers()}


@route('GET', '/api/docker/images')
def dk_images(ctx, req):
    need_docker(req)
    return {'images': docker.images()}


@route('GET', '/api/docker/inspect')
def dk_inspect(ctx, req):
    need_docker(req)
    return docker.inspect(req.q('id'))


@route('GET', '/api/docker/logs')
def dk_logs(ctx, req):
    need_docker(req)
    return docker.logs(req.q('id'), int(req.q('tail', '300')))


@route('POST', '/api/docker/action')
def dk_action(ctx, req):
    need_docker(req)
    b = req.json()
    return docker.action(str(b.get('id', '')), str(b.get('action', '')))


@route('POST', '/api/docker/image/remove')
def dk_rmi(ctx, req):
    need_docker(req)
    return docker.remove_image(str(req.json().get('id', '')))


# ---------------------------------------------------------------- services
@route('GET', '/api/services')
def sv_list(ctx, req):
    return {'services': services.services()}


@route('GET', '/api/services/status')
def sv_status(ctx, req):
    return services.status(req.q('name'))


@route('GET', '/api/services/journal')
def sv_journal(ctx, req):
    if not accounts.can_read_logs(req.account):
        raise ApiError(403, '%s cannot read the system journal (needs root, sudo, adm or systemd-journal).' % req.account)
    return services.journal(req.q('name'), int(req.q('lines', '300')))


@route('POST', '/api/services/action')
def sv_action(ctx, req):
    accounts.need_admin(req.account, 'start or stop services')
    b = req.json()
    return services.action(str(b.get('name', '')), str(b.get('action', '')))


# ---------------------------------------------------------------- processes
@route('GET', '/api/processes')
def pr_list(ctx, req):
    return {'processes': procs.processes(), 'memory': sysinfo.memory(), 'cpu': sysinfo.cpu()}


@route('POST', '/api/processes/signal')
def pr_kill(ctx, req):
    b = req.json()
    return procs.kill(int(b.get('pid', 0)), str(b.get('signal', 'term')), req.account)


# ---------------------------------------------------------------- packages and jobs
@route('GET', '/api/packages/installed')
def pk_installed(ctx, req):
    return packages.installed()


@route('GET', '/api/packages/upgradable')
def pk_upgradable(ctx, req):
    return packages.upgradable()


@route('GET', '/api/packages/search')
def pk_search(ctx, req):
    return packages.search(req.q('q'))


@route('POST', '/api/packages/action')
def pk_action(ctx, req):
    accounts.need_admin(req.account, 'install or remove software')
    b = req.json()
    return packages.act(str(b.get('action', '')), b.get('packages') or [])


@route('GET', '/api/jobs')
def jb_list(ctx, req):
    return {'jobs': jobs.listing()}


@route('GET', '/api/jobs/(\\d+)')
def jb_get(ctx, req, jid):
    j = jobs.get(jid, req.q('since', '0'))
    if not j:
        raise ApiError(404, 'No such job.')
    return j


# ---------------------------------------------------------------- users and groups
def need_root_agent():
    if WINDOWS:
        raise ApiError(400, 'Managing Windows accounts from another device is not supported. Use Settings on the PC.')
    if not accounts.can_manage_accounts():
        raise ApiError(403, 'The agent does not run as root, so it cannot manage accounts. Reinstall it with install.sh.')


@route('GET', '/api/users')
def us_list(ctx, req):
    return {'accounts': [accounts.account_view(p) for p in accounts.login_accounts()], 'you': req.account,
            'admin': accounts.is_admin(req.account)}


@route('POST', '/api/users/add')
def us_add(ctx, req):
    accounts.need_admin(req.account, 'add accounts')
    need_root_agent()
    b = req.json()
    return accounts.add_account(str(b.get('name', '')), str(b.get('full_name', '')), str(b.get('password', '')), bool(b.get('admin')))


@route('POST', '/api/users/password')
def us_password(ctx, req):
    b = req.json()
    name = str(b.get('name', ''))
    if name != req.account:
        accounts.need_admin(req.account, 'change other accounts\' passwords')
    need_root_agent()
    accounts.set_password(name, str(b.get('password', '')))
    log.info('password of %s changed by %s acting as %s', name, req.client['name'], req.account)
    return {'ok': True}


@route('POST', '/api/users/set')
def us_set(ctx, req):
    accounts.need_admin(req.account, 'change accounts')
    need_root_agent()
    b = req.json()
    name = str(b.get('name', ''))
    if 'admin' in b:
        accounts.set_admin(name, bool(b['admin']))
    if 'docker' in b:
        accounts.set_docker(name, bool(b['docker']))
    if 'locked' in b:
        if name in ('root', accounts.default_account()) and b['locked']:
            raise ApiError(400, 'Refusing to lock %s.' % name)
        accounts.set_locked(name, bool(b['locked']))
    log.info('account %s changed (%s) by %s acting as %s', name, b, req.client['name'], req.account)
    return {'ok': True}


@route('POST', '/api/users/delete')
def us_delete(ctx, req):
    accounts.need_admin(req.account, 'delete accounts')
    need_root_agent()
    b = req.json()
    accounts.delete_account(str(b.get('name', '')), bool(b.get('remove_home')))
    return {'ok': True}


# ---------------------------------------------------------------- plumbing
class Req:
    def __init__(self, h, path, query):
        self.h = h
        self.path = path
        self.query = query
        self.addr = h.client_address[0]
        self.client = None
        self._json = None
        self.consumed = False   # body fully read (or there was none)
        self.streaming = False  # body is being streamed (upload)
        self.started = False    # some of a streamed body was read

    def q(self, k, default=None):
        v = self.query.get(k)
        return v[0] if v else default

    def body(self, limit=4 << 20):
        n = int(self.h.headers.get('Content-Length') or 0)
        if n > limit:
            raise ApiError(413, 'Request too large.')
        data = self.h.rfile.read(n) if n else b''
        self.consumed = True
        return data

    def json(self):
        if self._json is None:
            try:
                v = json.loads(self.body() or b'{}')
            except ValueError:
                raise ApiError(400, 'Invalid JSON.')
            if not isinstance(v, dict):
                raise ApiError(400, 'A JSON object is expected.')
            self._json = v
        return self._json


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'mcd-host/' + __version__
    sys_version = ''
    timeout = 120

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, payload, ctype='application/json'):
        data = json.dumps(payload).encode() if ctype == 'application/json' else payload
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(data)

    def _auth(self, req):
        auth = self.headers.get('Authorization', '')
        if not auth.startswith('Bearer '):
            raise ApiError(401, 'Not paired with this host.')
        c = self.server.ctx.store.client_for_token(auth[7:].strip(), req.addr)
        if not c:
            raise ApiError(401, 'This client is not paired with this host (or was removed). Pair it again.')
        req.client = c
        req.account = accounts.resolve(c, self.headers.get('X-Run-As', ''))

    def _handle(self, method):
        ctx = self.server.ctx
        u = urllib.parse.urlsplit(self.path)
        req = Req(self, u.path, urllib.parse.parse_qs(u.query))
        try:
            if u.path == '/api/fs/read' and method == 'GET':
                self._auth(req)
                return self._download(req)
            if u.path == '/api/fs/write' and method == 'PUT':
                self._auth(req)
                n = int(self.headers.get('Content-Length') or 0)
                req.streaming = True
                out = self._upload(req, n)
                req.consumed = True
                return self._send(200, out)
            if u.path == '/api/term' and method == 'GET':
                self._auth(req)
                return self._term(req)
            for m, rx, auth, fn in ROUTES:
                mm = rx.match(u.path)
                if mm and m == method:
                    if auth:
                        self._auth(req)
                    return self._send(200, fn(ctx, req, *mm.groups()))
            raise ApiError(404, 'Unknown API call.')
        except ApiError as e:
            self.close_connection = self.close_connection or e.status in (401, 413)
            self._finish_body(req)
            self._send(e.status, {'error': e.message})
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            self.close_connection = True
        except Exception as e:  # keep the agent alive, report the problem
            log.exception('error in %s %s', method, u.path)
            self._finish_body(req)
            try:
                self._send(500, {'error': 'Host error: %s' % e})
            except OSError:
                self.close_connection = True

    def _finish_body(self, req):
        """After an error, make sure no unread body is left in a kept-alive
        stream: read a small one away, otherwise drop the connection."""
        if req.consumed or self.close_connection:
            return
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if n == 0:
            return
        limit = (64 << 20) if not req.started else 0
        if (req.streaming and req.started) or n < 0 or n > max(limit, 4 << 20):
            self.close_connection = True
            return
        try:
            while n > 0:
                chunk = self.rfile.read(min(1 << 20, n))
                if not chunk:
                    break
                n -= len(chunk)
        except OSError:
            self.close_connection = True

    def _upload(self, req, n):
        if req.account == accounts.self_name():
            return files.write_stream(req.q('path'), self.rfile, n, lambda: setattr(req, 'started', True))
        w = worker.for_account(req.account)
        res, fds = w.call('open_write', req.q('path'))
        ok = False
        req.started = True
        try:
            with os.fdopen(fds[0], 'wb') as f:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        raise ApiError(400, 'Upload was cut off.')
                    f.write(chunk)
                    left -= len(chunk)
            ok = True
        finally:
            out = w.call('finish_write', req.q('path'), res['tmp'], ok)
        return out

    def _download(self, req):
        if req.account == accounts.self_name():
            f, size = files.open_read(req.q('path'))
        else:
            res, fds = worker.for_account(req.account).call('open_read', req.q('path'))
            f, size = os.fdopen(fds[0], 'rb'), res['size']
        with f:
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(size))
            self.end_headers()
            left = size
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def _term(self, req):
        if self.headers.get('Upgrade', '').lower() != 'mcd-term':
            raise ApiError(400, 'Not a terminal request.')
        cols, rows = int(req.q('cols', '80')), int(req.q('rows', '24'))
        self.send_response(101)
        self.send_header('Upgrade', 'mcd-term')
        self.send_header('Connection', 'Upgrade')
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        self.connection.settimeout(None)
        log.info('terminal opened by %s (%s)', req.client['name'], req.addr)
        term.session(self.connection, cols, rows, req.q('cwd'), req.account)

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def do_PUT(self):
        self._handle('PUT')


class Ctx:
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.store = Store(os.path.join(state_dir, 'mcd-host.db'))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not WINDOWS   # on Windows that option would let another program take over the port
    request_queue_size = 64
    sslctx = None

    def server_bind(self):
        if WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def finish_request(self, request, client_address):
        # TLS handshake happens here, in the connection's own thread, so a slow client cannot block accept().
        request.settimeout(30)
        try:
            request = self.sslctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        super().finish_request(request, client_address)

    def handle_error(self, request, client_address):
        import sys
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionError, ssl.SSLError, TimeoutError)):
            return  # client went away
        log.exception('connection error from %s', client_address[0])


def ensure_cert(state_dir):
    cert, key = os.path.join(state_dir, 'cert.pem'), os.path.join(state_dir, 'key.pem')
    if not (os.path.exists(cert) and os.path.exists(key)):
        os.makedirs(state_dir, exist_ok=True)
        if WINDOWS:
            from .win import cert as wincert
            wincert.make(cert, key)
            log.info('made a new TLS certificate in %s', state_dir)
            return cert, key
        old = os.umask(0o077)
        try:
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                            '-nodes', '-days', '3650', '-subj', '/CN=%s mcd-host' % hostname(),
                            '-keyout', key, '-out', cert], check=True, capture_output=True)
        finally:
            os.umask(old)
        log.info('made a new TLS certificate in %s', state_dir)
    return cert, key


def fingerprint(cert_path):
    with open(cert_path) as f:
        der = ssl.PEM_cert_to_DER_cert(f.read())
    h = hashlib.sha256(der).hexdigest().upper()
    return ':'.join(h[i:i + 2] for i in range(0, len(h), 2))


def serve(state_dir, host, port):
    cert, key = ensure_cert(state_dir)
    ctx = Ctx(state_dir)
    ctx.version, ctx.listen, ctx.fingerprint = __version__, '%s:%d' % (host or '0.0.0.0', port), fingerprint(cert)
    srv = Server((host, port), Handler)
    srv.ctx = ctx
    sslctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sslctx.minimum_version = ssl.TLSVersion.TLSv1_2
    sslctx.load_cert_chain(cert, key)
    srv.sslctx = sslctx
    log.info('mcd-host %s listening on https://%s:%d', __version__, host or '*', port)
    log.info('certificate fingerprint %s', fingerprint(cert))
    threading.Thread(target=procs.processes, daemon=True).start()  # prime CPU sampling
    from . import control, update
    update.start_background()
    try:
        control.start(ctx)
    except OSError as e:
        log.warning('no control socket: %s', e)
    ctx.stop = lambda: threading.Thread(target=srv.shutdown, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
