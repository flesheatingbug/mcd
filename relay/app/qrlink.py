"""QR code pairing.

Three kinds of mcd:// links, shown as QR codes and scanned by the Android app (or opened from a camera app):

  mcd://pair?r=<relay url>&c=<relay pairing code>
      Join this relay as a device (Devices & codes -> New pairing code).
  mcd://host?r=<relay url>&a=<host:port>&f=<certificate sha-256, hex>&c=<host one-time code>&n=<name>
      Pair one host end to end (Hosts -> Make pairing code). r is empty for a host reached directly on the LAN.
  mcd://link?r=<relay url>&i=<request id>&k=<check code>
      A client that is not signed in asks to join; a device that is signed in (the phone) scans it and approves.

Link requests (the third kind) live in memory for 5 minutes:
  POST /api/client/link/start            {device, platform}      -> {id, secret, check, uri, qr, expires}
  POST /api/client/link/poll             {id, secret}            -> {status: pending|approved|denied[, token, user]}
  GET  /api/client/link/<id>?k=<check>   (device token)          -> {device, platform, ip, created}
  POST /api/client/link/<id>/approve     (device token) {k, approve: true|false}
The waiting client only ever gets a token for the account of the device that approved it.
"""
import hmac
import secrets
import threading
import time
import urllib.parse

from . import qr
from .main import ApiError, route, user_view

LIFETIME = 300
_lock = threading.Lock()
_requests = {}


def link_uri(kind, **params):
    return 'mcd://%s?%s' % (kind, urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}))


def qr_svg(text):
    try:
        return qr.make_svg(text)
    except ValueError:  # too long for the small generator; the link is still shown as text
        return None


def _prune():
    now = time.time()
    for k in [k for k, r in _requests.items() if r['expires'] < now or (r['status'] != 'pending' and r['done'] < now - 60)]:
        del _requests[k]


def _get(rid, check):
    with _lock:
        _prune()
        r = _requests.get(str(rid))
    if not r or not hmac.compare_digest(str(check or ''), r['check']):
        raise ApiError(404, 'This QR code has expired or was already used. Make a new one on the other device.')
    return r


@route('POST', '/api/client/link/start', 'none')
def link_start(ctx, req):
    if ctx.limiter.blocked('link:' + req.ip, 30, 600):
        raise ApiError(429, 'Too many QR codes from this address. Wait a few minutes.')
    ctx.limiter.fail('link:' + req.ip, 600)
    b = req.json()
    url = str(b.get('relay') or req.base_url()).strip().rstrip('/')
    r = {'id': secrets.token_hex(8), 'secret': secrets.token_urlsafe(24), 'check': '%06d' % secrets.randbelow(1000000),
         'device': str(b.get('device') or 'client').strip()[:80] or 'client', 'platform': str(b.get('platform') or '')[:40],
         'ip': req.ip, 'created': time.time(), 'expires': time.time() + LIFETIME, 'status': 'pending', 'done': 0,
         'token': None, 'user': None}
    with _lock:
        _prune()
        if len(_requests) > 500:
            raise ApiError(503, 'The relay is busy. Try again in a minute.')
        _requests[r['id']] = r
    uri = link_uri('link', r=url, i=r['id'], k=r['check'])
    return {'id': r['id'], 'secret': r['secret'], 'check': r['check'], 'uri': uri, 'qr': qr_svg(uri), 'expires': r['expires']}


@route('POST', '/api/client/link/poll', 'none')
def link_poll(ctx, req):
    b = req.json()
    with _lock:
        _prune()
        r = _requests.get(str(b.get('id', '')))
        if not r or not hmac.compare_digest(str(b.get('secret', '')), r['secret']):
            return {'status': 'expired'}
        out = {'status': r['status']}
        if r['status'] == 'approved':
            out.update(token=r['token'], user=r['user'])
            del _requests[r['id']]  # the token is handed out once
    return out


@route('GET', r'/api/client/link/([0-9a-f]{16})', 'device')
def link_view(ctx, req, rid):
    r = _get(rid, (req.query.get('k') or [''])[0])
    if r['status'] != 'pending':
        raise ApiError(409, 'This request was already answered.')
    return {'device': r['device'], 'platform': r['platform'], 'ip': r['ip'], 'created': r['created'], 'expires': r['expires']}


@route('POST', r'/api/client/link/([0-9a-f]{16})/approve', 'device')
def link_approve(ctx, req, rid):
    b = req.json()
    if ctx.limiter.blocked('linkok:' + req.ip, 20, 600):
        raise ApiError(429, 'Too many tries. Wait a few minutes.')
    try:
        r = _get(rid, b.get('k'))
    except ApiError:
        ctx.limiter.fail('linkok:' + req.ip, 600)
        raise
    d = req.device
    with _lock:
        if r['status'] != 'pending':
            raise ApiError(409, 'This request was already answered.')
        r['done'] = time.time()
        if not b.get('approve', True):
            r['status'] = 'denied'
            ctx.store.log('device-link-denied', r['device'], d['username'], req.ip)
            return {'ok': True, 'status': 'denied'}
        u = ctx.store.user(d['user_id'])
        _, token = ctx.store.new_device(u['id'], r['device'], 'QR code from %s' % d['name'])
        r.update(status='approved', token=token, user=user_view(u))
    ctx.store.log('device-added', '%s (QR code, approved by %s)' % (r['device'], d['name']), d['username'], req.ip)
    return {'ok': True, 'status': 'approved', 'device': r['device']}
