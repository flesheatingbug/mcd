"""Connections to a host agent: direct TLS, or through an mcd relay tunnel (end-to-end TLS to the host either way).

The host's certificate is self-signed, so it is pinned by its SHA-256 fingerprint on first pairing.
"""
import hashlib
import http.client
import io
import json
import socket
import ssl
import struct
import threading
import urllib.parse


class HostError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def fp_of(der):
    h = hashlib.sha256(der).hexdigest().upper()
    return ':'.join(h[i:i + 2] for i in range(0, len(h), 2))


def _host_ctx():
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE  # verified by pinned fingerprint below
    c.minimum_version = ssl.TLSVersion.TLSv1_2
    return c


class TLSOverStream:
    """TLS (to the host) running inside another stream (the relay tunnel), using ssl MemoryBIO."""

    def __init__(self, outer, ctx):
        self.outer = outer
        self.inb, self.outb = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.obj = ctx.wrap_bio(self.inb, self.outb, server_side=False)
        self.wlock = threading.Lock()
        self._io(self.obj.do_handshake)

    def _flush(self):
        data = self.outb.read()
        if data:
            self.outer.sendall(data)

    def _io(self, fn, *args):
        while True:
            try:
                r = fn(*args)
                with self.wlock:
                    self._flush()
                return r
            except ssl.SSLWantReadError:
                with self.wlock:
                    self._flush()
                data = self.outer.recv(65536)
                if not data:
                    self.inb.write_eof()
                    if fn == self.obj.read:
                        return b''
                    raise ConnectionError('The tunnel closed.')
                self.inb.write(data)
            except ssl.SSLZeroReturnError:
                return b''

    def getpeercert(self, binary_form=False):
        return self.obj.getpeercert(binary_form)

    def recv(self, n=65536):
        return self._io(self.obj.read, n)

    def sendall(self, data):
        view = memoryview(data)
        while view:
            n = self._io(self.obj.write, view[:16384])
            view = view[n:]

    send = sendall

    def makefile(self, mode='rb', buffering=None, **kw):
        return io.BufferedReader(_Raw(self), 65536)

    def settimeout(self, t):
        self.outer.settimeout(t)

    def setsockopt(self, *a):
        pass

    def shutdown(self, how):
        try:
            self.outer.shutdown(how)
        except OSError:
            pass

    def close(self):
        try:
            self.outer.close()
        except OSError:
            pass


class _Raw(io.RawIOBase):
    def __init__(self, s):
        self.s = s

    def readable(self):
        return True

    def readinto(self, b):
        data = self.s.recv(len(b))
        b[:len(data)] = data
        return len(data)


class Endpoint:
    """Where a host is and how to reach it. Pure data, saved in the hosts file."""

    def __init__(self, d):
        self.address = d.get('address', '')          # host:port of the agent (as the relay or this client sees it)
        self.fingerprint = d.get('fingerprint', '')
        self.token = d.get('token', '')
        self.relay = d.get('relay') or None          # {'url': 'https://relay.example', 'key': '...'} or None
        self.run_as = d.get('account', '')           # host account to act as ('' = the device's default)

    def auth_headers(self):
        h = {'Authorization': 'Bearer ' + self.token}
        if self.run_as:
            h['X-Run-As'] = self.run_as
        return h

    def hostport(self):
        a = self.address.strip()
        if '://' in a:
            a = urllib.parse.urlsplit(a).netloc
        host, _, port = a.rpartition(':')
        if not host or not port.isdigit():
            return a.strip('[]'), 7420
        return host.strip('[]'), int(port)

    def _raw(self, timeout):
        host, port = self.hostport()
        if not self.relay:
            return socket.create_connection((host, port), timeout=timeout)
        u = urllib.parse.urlsplit(self.relay['url'])
        rport = u.port or (443 if u.scheme == 'https' else 80)
        s = socket.create_connection((u.hostname, rport), timeout=timeout)
        if u.scheme == 'https':
            s = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
        req = ('GET %s/api/tunnel HTTP/1.1\r\nHost: %s\r\nAuthorization: Bearer %s\r\nConnection: Upgrade\r\n'
               'Upgrade: mcd-tunnel\r\nX-Target: %s:%d\r\n\r\n') % (u.path.rstrip('/'), u.netloc, self.relay.get('key', ''), host, port)
        s.sendall(req.encode())
        head = b''
        while b'\r\n\r\n' not in head:
            c = s.recv(1)
            if not c:
                raise HostError(502, 'The relay closed the connection.')
            head += c
            if len(head) > 16384:
                raise HostError(502, 'Bad answer from the relay.')
        status = head.split(b' ', 2)[1:2]
        if status != [b'101']:
            msg = head.split(b'\r\n', 1)[0].decode(errors='replace')
            body = b''
            try:
                s.settimeout(3)
                body = s.recv(4096)
            except OSError:
                pass
            try:
                msg = json.loads(body.split(b'\r\n\r\n')[-1] or body).get('error', msg)
            except (ValueError, AttributeError):
                pass
            s.close()
            raise HostError(502, 'Relay: %s' % msg)
        return s

    def connect(self, timeout=15, pin=True):
        """A TLS stream to the host agent. Returns (sock, fingerprint seen)."""
        try:
            raw = self._raw(timeout)
        except HostError:
            raise
        except OSError as e:
            raise HostError(0, 'Cannot reach %s: %s' % (self.relay['url'] if self.relay else self.address, e.strerror or e))
        try:
            if self.relay:
                s = TLSOverStream(raw, _host_ctx())
            else:
                s = _host_ctx().wrap_socket(raw)
        except (ssl.SSLError, OSError) as e:
            raw.close()
            raise HostError(0, 'Secure connection failed: %s' % e)
        seen = fp_of(s.getpeercert(True))
        if pin and self.fingerprint and seen != self.fingerprint:
            s.close()
            raise HostError(495, 'The host\'s certificate changed (expected %s…, got %s…). '
                                 'If you reinstalled the host, remove and pair it again.' % (self.fingerprint[:17], seen[:17]))
        return s, seen


class _Conn(http.client.HTTPConnection):
    def __init__(self, ep, timeout):
        super().__init__('mcd-host', timeout=timeout)
        self.ep = ep
        self.seen_fp = None

    def connect(self):
        self.sock, self.seen_fp = self.ep.connect(self.timeout)


class Host:
    """API client for one host agent. Thread safe (small connection pool)."""

    def __init__(self, ep):
        self.ep = ep
        self._pool = []
        self._lock = threading.Lock()

    def _get(self, timeout):
        with self._lock:
            if self._pool:
                c = self._pool.pop()
                c.timeout = timeout
                if c.sock:
                    c.sock.settimeout(timeout)
                return c
        return _Conn(self.ep, timeout)

    def _put(self, c):
        with self._lock:
            if len(self._pool) < 4:
                self._pool.append(c)
                return
        c.close()

    def close(self):
        with self._lock:
            for c in self._pool:
                c.close()
            self._pool.clear()

    def request(self, method, path, params=None, body=None, raw=False, timeout=30, headers=None, retry=True):
        if params:
            path += '?' + urllib.parse.urlencode(params)
        h = self.ep.auth_headers()
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
            h['Content-Type'] = 'application/json'
        h.update(headers or {})
        c = self._get(timeout)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
        except HostError:
            c.close()
            raise
        except (OSError, http.client.HTTPException) as e:
            c.close()
            if retry and c.sock is None:  # stale pooled connection: try once on a fresh one
                return self.request(method, path, None, body, raw, timeout, headers, retry=False)
            raise HostError(0, 'Connection lost: %s' % e)
        if r.getheader('Connection', '').lower() == 'close':
            c.close()
        else:
            self._put(c)
        if r.status >= 400:
            try:
                msg = json.loads(data).get('error', '')
            except ValueError:
                msg = data.decode(errors='replace')[:300]
            raise HostError(r.status, msg or 'HTTP %d' % r.status)
        return data if raw else json.loads(data or b'null')

    def get(self, _path, **params):
        return self.request('GET', _path, params or None)

    def post(self, _path, body=None):
        return self.request('POST', _path, body=body or {})

    def download(self, path, dest, progress=None):
        c = _Conn(self.ep, 60)
        try:
            c.request('GET', '/api/fs/read?' + urllib.parse.urlencode({'path': path}), headers=self.ep.auth_headers())
            r = c.getresponse()
            if r.status >= 400:
                try:
                    raise HostError(r.status, json.loads(r.read()).get('error', 'download failed'))
                except ValueError:
                    raise HostError(r.status, 'download failed')
            total = int(r.getheader('Content-Length') or 0)
            done = 0
            with open(dest, 'wb') as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except (OSError, http.client.HTTPException) as e:
            raise HostError(0, 'Download failed: %s' % e)
        finally:
            c.close()

    def upload(self, src, path, progress=None):
        import os
        size = os.path.getsize(src)
        c = _Conn(self.ep, 60)
        try:
            c.putrequest('PUT', '/api/fs/write?' + urllib.parse.urlencode({'path': path}))
            for k, v in self.ep.auth_headers().items():
                c.putheader(k, v)
            c.putheader('Content-Length', str(size))
            c.endheaders()
            done = 0
            with open(src, 'rb') as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    c.send(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, size)
            r = c.getresponse()
            data = r.read()
            if r.status >= 400:
                raise HostError(r.status, json.loads(data).get('error', 'upload failed'))
            return json.loads(data)
        except (OSError, http.client.HTTPException) as e:
            raise HostError(0, 'Upload failed: %s' % e)
        finally:
            c.close()

    def put_bytes(self, path, data):
        return self.request('PUT', '/api/fs/write', {'path': path}, body=data, timeout=60)

    def read_bytes(self, path):
        return self.request('GET', '/api/fs/read', {'path': path}, raw=True, timeout=60)

    def open_terminal(self, cols, rows, cwd=None):
        s, _ = self.ep.connect(15)
        q = urllib.parse.urlencode(dict(cols=cols, rows=rows, **({'cwd': cwd} if cwd else {})))
        extra = ''.join('%s: %s\r\n' % kv for kv in self.ep.auth_headers().items())
        s.sendall(('GET /api/term?%s HTTP/1.1\r\nHost: mcd-host\r\n%sConnection: Upgrade\r\n'
                   'Upgrade: mcd-term\r\n\r\n' % (q, extra)).encode())
        head = b''
        while b'\r\n\r\n' not in head:
            c = s.recv(1)
            if not c:
                raise HostError(0, 'The host closed the terminal.')
            head += c
        if b' 101 ' not in head.split(b'\r\n', 1)[0] + b' ':
            s.close()
            raise HostError(400, 'The host refused the terminal: ' + head.split(b'\r\n', 1)[0].decode(errors='replace'))
        s.settimeout(None)
        return TermStream(s, head.split(b'\r\n\r\n', 1)[1])


class TermStream:
    def __init__(self, s, extra=b''):
        self.s = s
        self.buf = extra
        self.wlock = threading.Lock()

    def _send(self, kind, payload):
        with self.wlock:
            self.s.sendall(kind + struct.pack('>I', len(payload)) + payload)

    def write(self, data):
        self._send(b'd', data)

    def resize(self, cols, rows):
        self._send(b'r', ('%d,%d' % (cols, rows)).encode())

    def read(self):
        """Blocking: returns (kind, payload) or None at end."""
        while True:
            if len(self.buf) >= 5:
                n = struct.unpack('>I', self.buf[1:5])[0]
                if len(self.buf) >= 5 + n:
                    k, p = self.buf[:1], self.buf[5:5 + n]
                    self.buf = self.buf[5 + n:]
                    return k, p
            try:
                data = self.s.recv(65536)
            except OSError:
                return None
            if not data:
                return None
            self.buf += data

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def probe(address, relay=None):
    """First contact: returns (certificate fingerprint, hello) so the user can compare it with the host."""
    ep = Endpoint({'address': address, 'relay': relay})
    s, seen = ep.connect(15, pin=False)
    s.close()
    ep.fingerprint = seen
    h = Host(ep)
    try:
        return seen, h.request('GET', '/api/hello')
    finally:
        h.close()


def pair(address, fingerprint, code, name, relay=None):
    """Pair with the host whose certificate has this fingerprint; returns the endpoint dict to save."""
    ep = Endpoint({'address': address, 'relay': relay, 'fingerprint': fingerprint})
    h = Host(ep)
    try:
        r = h.request('POST', '/api/pair', body={'code': code, 'name': name})
    finally:
        h.close()
    return {'address': address, 'fingerprint': fingerprint, 'token': r['token'], 'relay': relay}


# ---------------------------------------------------------------- mcd relay accounts
def _relay_call(url, method, path, body=None, token=None, timeout=20):
    import urllib.error
    import urllib.request
    h = {'Content-Type': 'application/json'}
    if token:
        h['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url.rstrip('/') + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b'{}')
        except ValueError:
            j = {}
        err = HostError(e.code, j.get('error') or 'The relay answered HTTP %d' % e.code)
        err.need_totp = bool(j.get('needTotp'))
        raise err
    except (OSError, ValueError) as e:
        why = getattr(e, 'reason', None) or e
        if 'WRONG_VERSION_NUMBER' in str(why) or 'wrong version number' in str(why):
            raise HostError(0, 'The relay at %s does not speak https on that port. Use http://%s (or the https address of '
                               'your proxy, such as Nginx Proxy Manager).' % (url, url.split('://', 1)[-1]))
        raise HostError(0, 'Cannot reach the relay at %s: %s' % (url, why))


def relay_url(text):
    """A relay address as typed: keep its scheme; without one, plain http for a LAN address or port 7421, else https."""
    import ipaddress
    u = text.strip().rstrip('/')
    if '://' in u:
        return u
    host = u.split('/', 1)[0]
    name, _, port = host.rpartition(':') if host.count(':') == 1 else (host, '', '')
    try:
        private = ipaddress.ip_address(name.strip('[]')).is_private
    except ValueError:
        private = name.endswith('.local') or name.endswith('.lan') or '.' not in name
    return ('http://' if private or port == '7421' else 'https://') + u


def relay_login(url, username, password, device, totp='', recovery=''):
    return _relay_call(url, 'POST', '/api/client/login', {'username': username, 'password': password, 'totp': totp,
                                                          'recovery': recovery, 'device': device})


def relay_pair(url, code, device):
    return _relay_call(url, 'POST', '/api/client/pair', {'code': code, 'device': device})


def relay_link_start(url, device, platform='linux'):
    """Ask the relay for a QR code that a signed-in phone can scan to let this client in (see relay/app/qrlink.py)."""
    return _relay_call(url, 'POST', '/api/client/link/start', {'device': device, 'platform': platform, 'relay': url.rstrip('/')})


def relay_link_poll(url, rid, secret):
    return _relay_call(url, 'POST', '/api/client/link/poll', {'id': rid, 'secret': secret})


def relay_link_view(url, token, rid, check):
    """What a device waiting to join (an mcd://link) says about itself."""
    from urllib.parse import quote
    return _relay_call(url, 'GET', '/api/client/link/%s?k=%s' % (quote(rid), quote(check)), token=token)


def relay_link_answer(url, token, rid, check, approve):
    from urllib.parse import quote
    return _relay_call(url, 'POST', '/api/client/link/%s/approve' % quote(rid), {'k': check, 'approve': bool(approve)}, token=token)


def relay_me(url, token):
    return _relay_call(url, 'GET', '/api/client/me', token=token)


def relay_add_host(url, token, host, device):
    """Ask the relay for a one-time code on that host, then pair with the host itself through the tunnel (end to end)."""
    c = _relay_call(url, 'POST', '/api/client/hosts/%d/paircode' % host['id'], {}, token=token)
    relay = {'url': url.rstrip('/'), 'key': token}
    ep = pair(c['address'], c['fingerprint'], c['code'], device, relay)
    return ep, c
