"""mcd relay: lets a client reach host agents on this relay's network from anywhere (like mbrowser's home network tunnel).

The relay only pipes bytes. Clients speak TLS end to end with the host agent (pinned certificate), so the relay
cannot read or change what goes through it.

GET /api/tunnel  with  Authorization: Bearer <key>, Upgrade: mcd-tunnel, X-Target: host:port
  -> 101, then the connection is a raw pipe to host:port (private network addresses only).
"""
import hmac
import ipaddress
import json
import logging
import os
import secrets
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger('mcd-relay')
CONFIG = os.environ.get('CONFIG_DIR', '/config')
VERSION = '0.1.0'


def load_keys():
    keys = [k.strip() for k in os.environ.get('RELAY_KEYS', '').split(',') if k.strip()]
    if keys:
        return keys
    path = os.path.join(CONFIG, 'relay.key')
    try:
        with open(path) as f:
            keys = [k.strip() for k in f.read().split() if k.strip()]
    except OSError:
        keys = []
    if not keys:
        keys = [secrets.token_urlsafe(24)]
        os.makedirs(CONFIG, exist_ok=True)
        with open(path, 'w') as f:
            f.write(keys[0] + '\n')
        os.chmod(path, 0o600)
        log.info('made a relay key in %s', path)
    return keys


def parse_allow(v):
    out = []
    for part in (v or '').split(','):
        part = part.strip()
        if part:
            out.append(ipaddress.ip_network(part, strict=False))
    return out


KEYS = []
ALLOW = parse_allow(os.environ.get('TUNNEL_ALLOW', ''))
TRUST_PROXY = os.environ.get('TRUST_PROXY', 'true').lower() in ('1', 'true', 'yes')
_fails = {}
_lock = threading.Lock()
STATS = {'started': time.time(), 'tunnels_open': 0, 'tunnels_total': 0}


def target(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError('The relay cannot find "%s" on its network.' % host)
    for fam, _t, _p, _c, sa in infos:
        ip = ipaddress.ip_address(sa[0].split('%')[0])
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or not ip.is_private:
            raise PermissionError('The relay only reaches private network addresses (%s is not one).' % ip)
        if ALLOW and not any(ip in n for n in ALLOW):
            raise PermissionError('%s is not in this relay\'s TUNNEL_ALLOW list.' % ip)
        return fam, sa
    raise ValueError('The relay cannot find "%s" on its network.' % host)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'mcd-relay/' + VERSION
    sys_version = ''
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def addr(self):
        if TRUST_PROXY and self.headers.get('X-Forwarded-For'):
            return self.headers['X-Forwarded-For'].split(',')[0].strip()
        return self.client_address[0]

    def send(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        ip = self.addr()
        now = time.time()
        with _lock:
            fails = [t for t in _fails.get(ip, []) if now - t < 300]
            _fails[ip] = fails
            if len(fails) >= 10:
                return None, 'Too many wrong keys from your address. Try again in a few minutes.'
        key = self.headers.get('Authorization', '')[7:].strip() if self.headers.get('Authorization', '').startswith('Bearer ') else ''
        if key and any(hmac.compare_digest(key, k) for k in KEYS):
            return True, None
        with _lock:
            _fails.setdefault(ip, []).append(now)
        return None, 'Wrong relay key.'

    def do_GET(self):
        path = self.path.split('?', 1)[0].rstrip('/')
        if path in ('', '/api/status'):
            return self.send(200, {'app': 'mcd-relay', 'version': VERSION, 'tunnel': True})
        if path != '/api/tunnel':
            return self.send(404, {'error': 'Not found.'})
        ok, err = self.authed()
        if not ok:
            log.warning('refused tunnel from %s: %s', self.addr(), err)
            return self.send(401, {'error': err})
        if self.headers.get('Upgrade', '').lower() != 'mcd-tunnel':
            return self.send(400, {'error': 'Not a tunnel request.'})
        host, _, port = self.headers.get('X-Target', '').rpartition(':')
        host = host.strip('[]')
        if not host or not port.isdigit() or not 0 < int(port) < 65536:
            return self.send(400, {'error': 'X-Target must look like host:port.'})
        try:
            fam, sa = target(host, int(port))
        except PermissionError as e:
            return self.send(403, {'error': str(e)})
        except ValueError as e:
            return self.send(502, {'error': str(e)})
        up = socket.socket(fam, socket.SOCK_STREAM)
        up.settimeout(8)
        try:
            up.connect(sa)
        except OSError:
            up.close()
            return self.send(502, {'error': 'The relay could not reach %s:%s. Is mcd-host running there?' % (host, port)})
        up.settimeout(None)
        self.send_response(101)
        self.send_header('Upgrade', 'mcd-tunnel')
        self.send_header('Connection', 'Upgrade')
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        cli = self.connection
        cli.settimeout(None)
        log.info('tunnel %s -> %s:%s', self.addr(), host, port)
        with _lock:
            STATS['tunnels_open'] += 1
            STATS['tunnels_total'] += 1
        try:
            idle = 0
            while True:
                r, _, _ = select.select([cli, up], [], [], 30)
                if not r:
                    idle += 30
                    if idle >= 1800:
                        break
                    continue
                idle = 0
                for s in r:
                    data = s.recv(65536)
                    if not data:
                        return
                    (up if s is cli else cli).sendall(data)
        except OSError:
            pass
        finally:
            up.close()
            with _lock:
                STATS['tunnels_open'] -= 1


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    KEYS[:] = load_keys()
    port = int(os.environ.get('PORT', '7421'))
    srv = Server(('0.0.0.0', port), Handler)
    log.info('mcd-relay %s on port %d; %d key(s); targets: %s', VERSION, port, len(KEYS),
             ', '.join(map(str, ALLOW)) or 'any private address')
    srv.serve_forever()


if __name__ == '__main__':
    main()
