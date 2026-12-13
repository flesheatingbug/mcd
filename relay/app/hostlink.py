"""The relay's own connection to host agents on its network (pinned TLS, same as the client)."""
import hashlib
import http.client
import json
import socket
import ssl


class HostError(Exception):
    pass


def _fp(der):
    h = hashlib.sha256(der).hexdigest().upper()
    return ':'.join(h[i:i + 2] for i in range(0, len(h), 2))


def split(address):
    a = address.strip()
    host, _, port = a.rpartition(':')
    if not host or not port.isdigit():
        return a.strip('[]'), 7420
    return host.strip('[]'), int(port)


class _Conn(http.client.HTTPConnection):
    def __init__(self, address, fingerprint, timeout):
        h, p = split(address)
        super().__init__(h, p, timeout=timeout)
        self.fingerprint = fingerprint
        self.seen = None

    def connect(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # checked against the pinned fingerprint
        try:
            raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as e:
            raise HostError('Cannot reach %s:%d (%s)' % (self.host, self.port, e.strerror or e))
        s = ctx.wrap_socket(raw)
        self.seen = _fp(s.getpeercert(True))
        if self.fingerprint and self.seen != self.fingerprint:
            s.close()
            raise HostError('The host\'s certificate changed. Remove and add the host again if it was reinstalled.')
        self.sock = s


def call(address, fingerprint, token, method, path, body=None, timeout=15):
    c = _Conn(address, fingerprint, timeout)
    try:
        h = {'Authorization': 'Bearer ' + token} if token else {}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h['Content-Type'] = 'application/json'
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
    except (OSError, http.client.HTTPException) as e:
        raise HostError(str(e) if isinstance(e, HostError) else 'Connection to the host failed: %s' % e)
    finally:
        c.close()
    try:
        j = json.loads(raw or b'null')
    except ValueError:
        j = None
    if r.status >= 400:
        raise HostError((j or {}).get('error') or 'Host answered HTTP %d' % r.status)
    return j, c.seen


def probe(address):
    j, seen = call(address, None, None, 'GET', '/api/hello')
    return seen, j


def pair(address, fingerprint, code, name):
    j, _ = call(address, fingerprint, None, 'POST', '/api/pair', {'code': code, 'name': name})
    return j['token']
