"""HTTPS server: JSON API, file streaming and the terminal upgrade."""
import hashlib
import json
import logging
import os
import re
import ssl
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, docker, files, jobs, packages, procs, services, sysinfo, term
from .store import Store
from .util import ApiError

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
    return {'app': 'mcd-host', 'version': __version__, 'hostname': os.uname().nodename,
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
    if not ctx.store.use_pair_code(code):
        _pair_fails.append(now)
        raise ApiError(403, 'That pairing code is wrong or has expired. Run "mcd-host pair" on the host for a new one.')
    cid, token = ctx.store.add_client(name)
    log.info('paired client %d (%s) from %s', cid, name, req.addr)
    return {'token': token, 'client_id': cid}


@route('POST', '/api/pair/code')
def pair_code(ctx, req):
    """A paired client (for example an mcd relay) can make a one-time code so another device can pair."""
    minutes = max(1, min(60, int(req.json().get('minutes', 10))))
    code = ctx.store.new_pair_code(minutes)
    log.info('pairing code made by client %d (%s)', req.client['id'], req.client['name'])
    return {'code': code, 'minutes': minutes}


@route('GET', '/api/info')
def info(ctx, req):
    return sysinfo.info()


@route('GET', '/api/clients')
def clients(ctx, req):
    return {'clients': ctx.store.list_clients(), 'you': req.client['id']}


@route('POST', '/api/clients/revoke')
def revoke(ctx, req):
    return {'ok': ctx.store.revoke(int(req.json().get('id', 0)))}


# ---------------------------------------------------------------- files
@route('GET', '/api/fs/places')
def fs_places(ctx, req):
    return {'places': files.places()}


@route('GET', '/api/fs/list')
def fs_list(ctx, req):
    return files.listdir(req.q('path'))


@route('GET', '/api/fs/stat')
def fs_stat(ctx, req):
    return files.stat_path(req.q('path'))


@route('POST', '/api/fs/mkdir')
def fs_mkdir(ctx, req):
    return files.mkdir(req.json().get('path'))


@route('POST', '/api/fs/rename')
def fs_rename(ctx, req):
    b = req.json()
    return files.rename(b.get('src'), b.get('dst'))


@route('POST', '/api/fs/copy')
def fs_copy(ctx, req):
    b = req.json()
    return files.copy(b.get('src'), b.get('dst'))


@route('POST', '/api/fs/trash')
def fs_trash(ctx, req):
    return files.trash(req.json().get('path'))


@route('POST', '/api/fs/delete')
def fs_delete(ctx, req):
    return files.delete(req.json().get('path'))


# ---------------------------------------------------------------- docker
@route('GET', '/api/docker/containers')
def dk_containers(ctx, req):
    return {'containers': docker.containers()}


@route('GET', '/api/docker/images')
def dk_images(ctx, req):
    return {'images': docker.images()}


@route('GET', '/api/docker/inspect')
def dk_inspect(ctx, req):
    return docker.inspect(req.q('id'))


@route('GET', '/api/docker/logs')
def dk_logs(ctx, req):
    return docker.logs(req.q('id'), int(req.q('tail', '300')))


@route('POST', '/api/docker/action')
def dk_action(ctx, req):
    b = req.json()
    return docker.action(str(b.get('id', '')), str(b.get('action', '')))


@route('POST', '/api/docker/image/remove')
def dk_rmi(ctx, req):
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
    return services.journal(req.q('name'), int(req.q('lines', '300')))


@route('POST', '/api/services/action')
def sv_action(ctx, req):
    b = req.json()
    return services.action(str(b.get('name', '')), str(b.get('action', '')))


# ---------------------------------------------------------------- processes
@route('GET', '/api/processes')
def pr_list(ctx, req):
    return {'processes': procs.processes(), 'memory': sysinfo.memory(), 'cpu': sysinfo.cpu()}


@route('POST', '/api/processes/signal')
def pr_kill(ctx, req):
    b = req.json()
    return procs.kill(b.get('pid', 0), str(b.get('signal', 'term')))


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


# ---------------------------------------------------------------- plumbing
class Req:
    def __init__(self, h, path, query):
        self.h = h
        self.path = path
        self.query = query
        self.addr = h.client_address[0]
        self.client = None
        self._json = None

    def q(self, k, default=None):
        v = self.query.get(k)
        return v[0] if v else default

    def body(self, limit=4 << 20):
        n = int(self.h.headers.get('Content-Length') or 0)
        if n > limit:
            raise ApiError(413, 'Request too large.')
        return self.h.rfile.read(n) if n else b''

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
                return self._send(200, files.write_stream(req.q('path'), self.rfile, n))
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
            self._send(e.status, {'error': e.message})
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            self.close_connection = True
        except Exception as e:  # keep the agent alive, report the problem
            log.exception('error in %s %s', method, u.path)
            try:
                self._send(500, {'error': 'Host error: %s' % e})
            except OSError:
                self.close_connection = True

    def _download(self, req):
        f, size = files.open_read(req.q('path'))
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
        term.session(self.connection, cols, rows, req.q('cwd'))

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
    allow_reuse_address = True
    request_queue_size = 64
    sslctx = None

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
        old = os.umask(0o077)
        try:
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                            '-nodes', '-days', '3650', '-subj', '/CN=%s mcd-host' % os.uname().nodename,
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
    srv = Server((host, port), Handler)
    srv.ctx = ctx
    sslctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sslctx.minimum_version = ssl.TLSVersion.TLSv1_2
    sslctx.load_cert_chain(cert, key)
    srv.sslctx = sslctx
    log.info('mcd-host %s listening on https://%s:%d', __version__, host or '*', port)
    log.info('certificate fingerprint %s', fingerprint(cert))
    threading.Thread(target=procs.processes, daemon=True).start()  # prime CPU sampling
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
