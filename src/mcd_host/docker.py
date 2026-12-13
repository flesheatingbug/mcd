"""Docker Engine API over /var/run/docker.sock (the agent user needs to be in the docker group)."""
import http.client
import json
import socket
import struct
import urllib.parse

from .util import ApiError

SOCK = '/var/run/docker.sock'


class _UnixConn(http.client.HTTPConnection):
    def __init__(self, timeout=30):
        super().__init__('localhost', timeout=timeout)

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        try:
            s.connect(SOCK)
        except PermissionError:
            raise ApiError(403, 'The agent cannot use Docker: add its user to the docker group and restart it.')
        except OSError:
            raise ApiError(503, 'Docker is not running on this host.')
        self.sock = s


def _call(method, path, body=None, raw=False, timeout=30):
    c = _UnixConn(timeout)
    try:
        hdr = {'Content-Type': 'application/json'} if body is not None else {}
        c.request(method, '/v1.41' + path, body=json.dumps(body) if body is not None else None, headers=hdr)
        r = c.getresponse()
        data = r.read()
    finally:
        c.close()
    if r.status >= 400:
        try:
            msg = json.loads(data).get('message', '')
        except ValueError:
            msg = data.decode(errors='replace')
        raise ApiError(r.status if r.status < 500 else 502, 'Docker: ' + msg)
    if raw:
        return data, r.getheader('Content-Type', '')
    return json.loads(data) if data else None


def containers():
    out = []
    for c in _call('GET', '/containers/json?all=1'):
        labels = c.get('Labels') or {}
        out.append({
            'id': c['Id'][:12], 'name': (c.get('Names') or ['/?'])[0].lstrip('/'), 'image': c.get('Image'),
            'state': c.get('State'), 'status': c.get('Status'), 'created': c.get('Created'),
            'ports': sorted({'%s%s/%s' % ('%s->' % p['PublicPort'] if p.get('PublicPort') else '', p.get('PrivatePort'), p.get('Type'))
                             for p in c.get('Ports') or []}),
            'project': labels.get('com.docker.compose.project'), 'service': labels.get('com.docker.compose.service'),
        })
    return out


def images():
    return [{'id': i['Id'].split(':')[-1][:12], 'tags': i.get('RepoTags') or ['<none>'], 'size': i.get('Size'),
             'created': i.get('Created'), 'containers': i.get('Containers', -1)} for i in _call('GET', '/images/json')]


def inspect(cid):
    return _call('GET', '/containers/%s/json' % urllib.parse.quote(cid))


ACTIONS = {'start': ('POST', '/containers/%s/start'), 'stop': ('POST', '/containers/%s/stop'),
           'restart': ('POST', '/containers/%s/restart'), 'pause': ('POST', '/containers/%s/pause'),
           'unpause': ('POST', '/containers/%s/unpause'), 'remove': ('DELETE', '/containers/%s?force=1')}


def action(cid, act):
    if act not in ACTIONS:
        raise ApiError(400, 'Unknown container action.')
    m, p = ACTIONS[act]
    _call(m, p % urllib.parse.quote(cid), timeout=60)
    return {'ok': True}


def remove_image(iid):
    _call('DELETE', '/images/%s' % urllib.parse.quote(iid), timeout=60)
    return {'ok': True}


def logs(cid, tail=300):
    data, ctype = _call('GET', '/containers/%s/logs?stdout=1&stderr=1&timestamps=1&tail=%d' % (urllib.parse.quote(cid), int(tail)), raw=True)
    if 'multiplexed' in ctype or (data[:1] in (b'\x00', b'\x01', b'\x02') and data[1:4] == b'\x00\x00\x00'):
        out, i = [], 0
        while i + 8 <= len(data):
            n = struct.unpack('>I', data[i + 4:i + 8])[0]
            out.append(data[i + 8:i + 8 + n])
            i += 8 + n
        data = b''.join(out)
    return {'text': data.decode('utf-8', errors='replace')}
