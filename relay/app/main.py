"""mcd relay: web dashboard (users, passwords, two-factor, devices, pairing codes, hosts) and the tunnel to hosts.

The tunnel only pipes bytes: clients speak TLS end to end with the host agent (pinned certificate),
so the relay cannot read or change what goes through it.
"""
import hmac
import ipaddress
import json
import logging
import os
import re
import select
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, hostlink, qr
from . import security as sec
from .store import Store

log = logging.getLogger('mcd-relay')
STATIC = os.path.join(os.path.dirname(__file__), 'static')
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.svg': 'image/svg+xml'}
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
USERNAME = re.compile(r'^[A-Za-z0-9._@-]{2,40}$')


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


class Cfg:
    def __init__(self, env):
        self.config = env.get('CONFIG_DIR', '/config')
        self.port = int(env.get('PORT', '7421'))
        self.trust_proxy = env.get('TRUST_PROXY', 'true').lower() in ('1', 'true', 'yes')
        self.session_days = float(env.get('SESSION_DAYS', '7'))
        self.allow = [ipaddress.ip_network(p.strip(), strict=False) for p in env.get('TUNNEL_ALLOW', '').split(',') if p.strip()]
        self.keys = [k.strip() for k in env.get('RELAY_KEYS', '').split(',') if k.strip()]  # optional raw access keys (admin level)
        self.admin_user = env.get('ADMIN_USER', '')
        self.admin_password = env.get('ADMIN_PASSWORD', '')
        self.update_check = env.get('UPDATE_CHECK', 'true').lower() in ('1', 'true', 'yes')


class Ctx:
    def __init__(self, cfg):
        self.cfg = cfg
        self.store = Store(os.path.join(cfg.config, 'relay.db'))
        self.limiter = sec.RateLimiter()
        self.tunnels = {}  # id -> info for the dashboard
        self.tlock = threading.Lock()
        if cfg.admin_user and cfg.admin_password and self.store.user_count() == 0:
            self.store.create_user(cfg.admin_user, cfg.admin_password, True)
            log.info('created administrator %s from the environment', cfg.admin_user)


ROUTES = []


def route(method, pattern, auth='user'):
    """auth: none | user | admin | device"""
    def deco(fn):
        ROUTES.append((method, re.compile('^' + pattern + '$'), auth, fn))
        return fn
    return deco


def user_view(u):
    return {'id': u['id'], 'username': u['username'], 'isAdmin': bool(u['is_admin']), 'totpEnabled': bool(u['totp_secret'])}


def check_password(pw):
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError(400, 'Passwords need at least 8 characters.')
    return pw


# ---------------------------------------------------------------- sign in (shared by the web and the client app)
def sign_in(ctx, req, b):
    ip = req.ip
    name = str(b.get('username', '')).strip()
    if ctx.limiter.blocked('ip:' + ip, 20, 900) or ctx.limiter.blocked('user:' + name.lower(), 8, 900):
        raise ApiError(429, 'Too many attempts. Wait 15 minutes and try again.')
    u = ctx.store.user_by_name(name)
    ok = sec.verify_password(str(b.get('password', '')), u['pw_salt'] if u else sec.DUMMY_SALT, u['pw_hash'] if u else sec.DUMMY_HASH)
    if not u or not ok or u['disabled']:
        ctx.limiter.fail('ip:' + ip)
        ctx.limiter.fail('user:' + name.lower())
        ctx.store.log('login-failed', 'user name "%s"' % name[:40], None, ip)
        raise ApiError(401, 'Wrong user name or password.' if not (u and ok) else 'This account is switched off.')
    if u['totp_secret']:
        totp, rec = str(b.get('totp') or '').strip(), str(b.get('recovery') or '').strip()
        if not totp and not rec:
            raise ApiError(401, 'Enter the code from your authenticator app.', needTotp=True)
        if rec:
            if not ctx.store.use_recovery(u['id'], rec):
                ctx.limiter.fail('user:' + name.lower())
                raise ApiError(401, 'That recovery code is wrong or already used.', needTotp=True)
            ctx.store.log('recovery-code-used', '%d left' % ctx.store.recovery_left(u['id']), u['username'], ip)
        else:
            step = sec.verify_totp(u['totp_secret'], totp, u['totp_step'])
            if step is None:
                ctx.limiter.fail('user:' + name.lower())
                raise ApiError(401, 'That code is wrong or was already used. Wait for the next one.', needTotp=True)
            ctx.store.x('UPDATE users SET totp_step = ? WHERE id = ?', (step, u['id']))
    ctx.limiter.reset('user:' + name.lower())
    return u


# ---------------------------------------------------------------- web: state, setup, login
@route('GET', '/api/gui/state', 'none')
def g_state(ctx, req):
    out = {'version': VERSION, 'setupNeeded': ctx.store.user_count() == 0, 'authenticated': False, 'baseUrl': req.base_url()}
    s = req.session()
    if s:
        u = ctx.store.user(s['user_id'])
        if u and not u['disabled']:
            out.update(authenticated=True, user=user_view(u), csrf=s['csrf'], latest=LATEST.get('version'))
    return out


@route('POST', '/api/gui/setup', 'none')
def g_setup(ctx, req):
    b = req.json()
    with ctx.store.lock:
        if ctx.store.user_count():
            raise ApiError(403, 'The administrator account already exists.')
        name = str(b.get('username', '')).strip()
        if not USERNAME.match(name):
            raise ApiError(400, 'User names are 2 to 40 letters, digits, dots, dashes or @.')
        uid = ctx.store.create_user(name, check_password(b.get('password')), True)
    ctx.store.log('setup', 'administrator created', name, req.ip)
    return req.start_session(uid)


@route('POST', '/api/gui/login', 'none')
def g_login(ctx, req):
    u = sign_in(ctx, req, req.json())
    ctx.store.log('web-login', '', u['username'], req.ip)
    return req.start_session(u['id'])


@route('POST', '/api/gui/logout', 'user')
def g_logout(ctx, req):
    ctx.store.end_session(req.cookie_sid)
    req.clear_cookie = True
    return {'ok': True}


# ---------------------------------------------------------------- web: overview, activity
@route('GET', '/api/gui/overview')
def g_overview(ctx, req):
    u = req.user
    hosts = [host_view(h) for h in ctx.store.hosts(u['id'], u['is_admin'])]
    with ctx.tlock:
        tunnels = [t for t in ctx.tunnels.values() if u['is_admin'] or t['user'] == u['username']]
    return {'hosts': hosts, 'devices': len(ctx.store.devices(None if u['is_admin'] else u['id'])),
            'users': ctx.store.user_count() if u['is_admin'] else None, 'tunnels': tunnels,
            'events': ctx.store.events(12) if u['is_admin'] else []}


@route('GET', '/api/gui/events', 'admin')
def g_events(ctx, req):
    return {'events': ctx.store.events(500)}


# ---------------------------------------------------------------- web: hosts
def host_view(h):
    info = h.get('info') or {}
    online = bool(h['last_ok'] and (not h['last_error']) and time.time() - h['last_ok'] < 180)
    return {'id': h['id'], 'name': h['name'], 'address': h['address'], 'fingerprint': h['fingerprint'], 'os': h['os'],
            'os_id': h['os_id'], 'online': online, 'lastOk': h['last_ok'], 'error': h['last_error'],
            'hostname': info.get('hostname'), 'uptime': info.get('uptime'), 'features': info.get('features'),
            'memory': info.get('memory'), 'disks': info.get('disks'), 'agent': (info.get('agent') or {}).get('version'),
            'cpu': info.get('cpu')}


def refresh_host(ctx, h):
    try:
        info, _ = hostlink.call(h['address'], h['fingerprint'], h['token'], 'GET', '/api/info')
        ctx.store.host_status(h['id'], info=info)
    except hostlink.HostError as e:
        ctx.store.host_status(h['id'], error=str(e))


def get_host(ctx, req, hid):
    h = ctx.store.host(int(hid))
    if not h or not ctx.store.can_use(req.user, h['id']):
        raise ApiError(404, 'No such host.')
    return h


@route('GET', '/api/gui/hosts')
def g_hosts(ctx, req):
    return {'hosts': [host_view(h) for h in ctx.store.hosts(req.user['id'], req.user['is_admin'])]}


@route('POST', '/api/gui/hosts', 'admin')
def g_add_host(ctx, req):
    b = req.json()
    address = str(b.get('address', '')).strip()
    if ':' not in address.rsplit(']', 1)[-1]:
        address += ':7420'
    check_target(ctx, address)
    try:
        fp, hello = hostlink.probe(address)
        if b.get('fingerprint') and b['fingerprint'].replace(' ', '').upper() != fp.replace(':', '') and b['fingerprint'].upper() != fp:
            raise ApiError(400, 'The host answered with a different certificate fingerprint than the one you typed.')
        token = hostlink.pair(address, fp, str(b.get('code', '')).replace(' ', ''), 'mcd relay')
    except hostlink.HostError as e:
        raise ApiError(502, str(e))
    name = str(b.get('name') or hello.get('hostname') or address).strip()[:60]
    hid = ctx.store.add_host(name, address, fp, token, hello.get('os'), hello.get('os_id'))
    refresh_host(ctx, ctx.store.host(hid))
    ctx.store.log('host-added', '%s (%s)' % (name, address), req.user['username'], req.ip)
    return host_view(ctx.store.host(hid))


@route('POST', r'/api/gui/hosts/(\d+)', 'admin')
def g_edit_host(ctx, req, hid):
    h = get_host(ctx, req, hid)
    b = req.json()
    address = str(b.get('address') or h['address']).strip()
    if address != h['address']:
        check_target(ctx, address)
    ctx.store.rename_host(h['id'], str(b.get('name') or h['name']).strip()[:60], address)
    return {'ok': True}


@route('DELETE', r'/api/gui/hosts/(\d+)', 'admin')
def g_del_host(ctx, req, hid):
    h = get_host(ctx, req, hid)
    try:  # remove the relay's own pairing on the host too, when it can be reached
        me, _ = hostlink.call(h['address'], h['fingerprint'], h['token'], 'GET', '/api/clients')
        hostlink.call(h['address'], h['fingerprint'], h['token'], 'POST', '/api/clients/revoke', {'id': me['you']})
    except hostlink.HostError:
        pass
    ctx.store.delete_host(h['id'])
    ctx.store.log('host-removed', h['name'], req.user['username'], req.ip)
    return {'ok': True}


@route('POST', r'/api/gui/hosts/(\d+)/refresh')
def g_refresh_host(ctx, req, hid):
    h = get_host(ctx, req, hid)
    refresh_host(ctx, h)
    return host_view(ctx.store.host(h['id']))


def host_pair_code(ctx, req, h, who, user=None):
    body = {'minutes': 10}
    acc = ctx.store.accounts_for(user or req.user, h['id']) if (user or req.user) else None
    if acc:
        body['accounts'] = acc
    try:
        j, _ = hostlink.call(h['address'], h['fingerprint'], h['token'], 'POST', '/api/pair/code', body)
    except hostlink.HostError as e:
        msg = str(e)
        if 'Unknown API call' in msg:
            msg = 'This host runs an older mcd-host. Update it (git pull, then sudo ./install.sh) to make codes from the relay.'
        raise ApiError(502, msg)
    ctx.store.log('host-pair-code', '%s for %s' % (h['name'], who), req.user['username'] if req.user else None, req.ip)
    return {'code': j['code'], 'minutes': j['minutes'], 'fingerprint': h['fingerprint'], 'address': h['address'],
            'name': h['name'], 'os_id': h['os_id'], 'accounts': j.get('accounts')}


@route('POST', r'/api/gui/hosts/(\d+)/paircode')
def g_host_code(ctx, req, hid):
    out = host_pair_code(ctx, req, get_host(ctx, req, hid), 'manual pairing')
    out['uri'] = qrlink.link_uri('host', r=req.base_url(), a=out['address'], f=out['fingerprint'].replace(':', '').lower(),
                                 c=out['code'], n=out['name'][:40])
    out['qr'] = qrlink.qr_svg(out['uri'])
    return out


@route('GET', r'/api/gui/hosts/(\d+)/clients', 'admin')
def g_host_clients(ctx, req, hid):
    h = get_host(ctx, req, hid)
    try:
        j, _ = hostlink.call(h['address'], h['fingerprint'], h['token'], 'GET', '/api/clients')
    except hostlink.HostError as e:
        raise ApiError(502, str(e))
    return j


@route('POST', r'/api/gui/hosts/(\d+)/clients/accounts', 'admin')
def g_host_client_accounts(ctx, req, hid):
    h = get_host(ctx, req, hid)
    b = req.json()
    cid, acc = int(b.get('id', 0)), str(b.get('accounts', '')).strip()
    if not acc:
        raise ApiError(400, 'Name at least one account, or * for any.')
    try:
        hostlink.call(h['address'], h['fingerprint'], h['token'], 'POST', '/api/clients/accounts', {'id': cid, 'accounts': acc})
    except hostlink.HostError as e:
        raise ApiError(502, str(e))
    ctx.store.log('host-client-accounts', '%s: client %d may act as %s' % (h['name'], cid, acc), req.user['username'], req.ip)
    return {'ok': True}


@route('POST', r'/api/gui/hosts/(\d+)/clients/revoke', 'admin')
def g_host_revoke(ctx, req, hid):
    h = get_host(ctx, req, hid)
    cid = int(req.json().get('id', 0))
    try:
        me, _ = hostlink.call(h['address'], h['fingerprint'], h['token'], 'GET', '/api/clients')
        if cid == me['you']:
            raise ApiError(400, 'That is the relay itself. Remove the host instead.')
        hostlink.call(h['address'], h['fingerprint'], h['token'], 'POST', '/api/clients/revoke', {'id': cid})
    except hostlink.HostError as e:
        raise ApiError(502, str(e))
    ctx.store.log('host-client-removed', '%s: client %d' % (h['name'], cid), req.user['username'], req.ip)
    return {'ok': True}


# ---------------------------------------------------------------- web: devices and relay pairing codes
@route('GET', '/api/gui/devices')
def g_devices(ctx, req):
    u = req.user
    return {'devices': ctx.store.devices(None if u['is_admin'] else u['id']),
            'codes': [c for c in ctx.store.pair_codes() if u['is_admin'] or c['username'] == u['username']]}


@route('DELETE', r'/api/gui/devices/(\d+)')
def g_del_device(ctx, req, did):
    d = ctx.store.one('SELECT * FROM devices WHERE id = ?', (int(did),))
    if not d or not (req.user['is_admin'] or d['user_id'] == req.user['id']):
        raise ApiError(404, 'No such device.')
    ctx.store.delete_device(d['id'])
    ctx.store.log('device-removed', d['name'], req.user['username'], req.ip)
    return {'ok': True}


@route('POST', '/api/gui/paircodes')
def g_new_code(ctx, req):
    b = req.json()
    uid = int(b.get('userId') or req.user['id'])
    if uid != req.user['id'] and not req.user['is_admin']:
        raise ApiError(403, 'Only administrators can make codes for other users.')
    target = ctx.store.user(uid)
    if not target:
        raise ApiError(404, 'No such user.')
    minutes = max(1, min(1440, int(b.get('minutes') or 15)))
    code, exp = ctx.store.new_pair_code(uid, req.user['id'], minutes, str(b.get('note', ''))[:80])
    ctx.store.log('pair-code', 'for %s, %d min' % (target['username'], minutes), req.user['username'], req.ip)
    uri = qrlink.link_uri('pair', r=req.base_url(), c=code)
    return {'code': code, 'expires': exp, 'username': target['username'], 'url': req.base_url(), 'uri': uri, 'qr': qrlink.qr_svg(uri)}


@route('DELETE', r'/api/gui/paircodes/(\d+)')
def g_del_code(ctx, req, rid):
    ctx.store.delete_pair_code(int(rid))
    return {'ok': True}


# ---------------------------------------------------------------- web: users (admin)
@route('GET', '/api/gui/users', 'admin')
def g_users(ctx, req):
    return {'users': ctx.store.users(), 'hosts': [{'id': h['id'], 'name': h['name']} for h in ctx.store.hosts()]}


@route('POST', '/api/gui/users', 'admin')
def g_add_user(ctx, req):
    b = req.json()
    name = str(b.get('username', '')).strip()
    if not USERNAME.match(name):
        raise ApiError(400, 'User names are 2 to 40 letters, digits, dots, dashes or @.')
    if ctx.store.user_by_name(name):
        raise ApiError(409, 'That user name is taken.')
    uid = ctx.store.create_user(name, check_password(b.get('password')), bool(b.get('isAdmin')))
    ctx.store.set_access(uid, b.get('hosts') or [], b.get('hostAccounts'))
    ctx.store.log('user-added', name, req.user['username'], req.ip)
    return {'id': uid}


@route('POST', r'/api/gui/users/(\d+)', 'admin')
def g_edit_user(ctx, req, uid):
    u = ctx.store.user(int(uid))
    if not u:
        raise ApiError(404, 'No such user.')
    b = req.json()
    if 'isAdmin' in b or 'disabled' in b:
        admin, disabled = bool(b.get('isAdmin', u['is_admin'])), bool(b.get('disabled', u['disabled']))
        if u['id'] == req.user['id'] and (not admin or disabled):
            raise ApiError(400, 'You cannot remove your own administrator rights or switch yourself off.')
        ctx.store.x('UPDATE users SET is_admin = ?, disabled = ? WHERE id = ?', (int(admin), int(disabled), u['id']))
        if disabled:
            ctx.store.end_sessions_of(u['id'])
    if 'hosts' in b:
        ctx.store.set_access(u['id'], b['hosts'] or [], b.get('hostAccounts'))
    if b.get('password'):
        ctx.store.set_password(u['id'], check_password(b['password']))
        ctx.store.end_sessions_of(u['id'], req.cookie_sid if u['id'] == req.user['id'] else None)
        ctx.store.log('password-reset', u['username'], req.user['username'], req.ip)
    if b.get('disable2fa'):
        ctx.store.x('UPDATE users SET totp_secret = NULL, totp_pending = NULL WHERE id = ?', (u['id'],))
        ctx.store.set_recovery(u['id'], [])
        ctx.store.log('2fa-off', 'for %s' % u['username'], req.user['username'], req.ip)
    return {'ok': True}


@route('DELETE', r'/api/gui/users/(\d+)', 'admin')
def g_del_user(ctx, req, uid):
    u = ctx.store.user(int(uid))
    if not u:
        raise ApiError(404, 'No such user.')
    if u['id'] == req.user['id']:
        raise ApiError(400, 'You cannot delete your own account.')
    ctx.store.delete_user(u['id'])
    ctx.store.log('user-removed', u['username'], req.user['username'], req.ip)
    return {'ok': True}


# ---------------------------------------------------------------- web: own account
@route('GET', '/api/gui/account')
def g_account(ctx, req):
    u = ctx.store.user(req.user['id'])
    sessions = ctx.store.q('SELECT created, ip, agent, id_hash = ? AS current FROM sessions WHERE user_id = ? AND expires > ? ORDER BY created DESC',
                           (sec.sha256(req.cookie_sid or ''), u['id'], time.time()))
    return {'user': user_view(u), 'recoveryLeft': ctx.store.recovery_left(u['id']), 'sessions': sessions}


@route('POST', '/api/gui/account/password')
def g_password(ctx, req):
    b = req.json()
    u = ctx.store.user(req.user['id'])
    if not sec.verify_password(str(b.get('current', '')), u['pw_salt'], u['pw_hash']):
        raise ApiError(400, 'The current password is wrong.')
    ctx.store.set_password(u['id'], check_password(b.get('new')))
    ctx.store.end_sessions_of(u['id'], req.cookie_sid)
    ctx.store.log('password-changed', '', u['username'], req.ip)
    return {'ok': True}


@route('POST', '/api/gui/account/2fa/start')
def g_2fa_start(ctx, req):
    secret = sec.new_totp_secret()
    ctx.store.x('UPDATE users SET totp_pending = ? WHERE id = ?', (secret, req.user['id']))
    uri = sec.otpauth_uri(secret, req.user['username'])
    return {'secret': secret, 'uri': uri, 'qr': qr.make_svg(uri)}


@route('POST', '/api/gui/account/2fa/confirm')
def g_2fa_confirm(ctx, req):
    u = ctx.store.user(req.user['id'])
    if not u['totp_pending']:
        raise ApiError(400, 'Start the setup again.')
    step = sec.verify_totp(u['totp_pending'], req.json().get('code'))
    if step is None:
        raise ApiError(400, 'That code does not match. Check the time on your phone and try the next code.')
    ctx.store.x('UPDATE users SET totp_secret = totp_pending, totp_pending = NULL, totp_step = ? WHERE id = ?', (step, u['id']))
    codes = sec.new_recovery_codes()
    ctx.store.set_recovery(u['id'], codes)
    ctx.store.log('2fa-on', '', u['username'], req.ip)
    return {'recovery': codes}


@route('POST', '/api/gui/account/2fa/disable')
def g_2fa_disable(ctx, req):
    u = ctx.store.user(req.user['id'])
    if not sec.verify_password(str(req.json().get('password', '')), u['pw_salt'], u['pw_hash']):
        raise ApiError(400, 'The password is wrong.')
    ctx.store.x('UPDATE users SET totp_secret = NULL, totp_pending = NULL WHERE id = ?', (u['id'],))
    ctx.store.set_recovery(u['id'], [])
    ctx.store.log('2fa-off', '', u['username'], req.ip)
    return {'ok': True}


@route('POST', '/api/gui/account/2fa/recovery')
def g_2fa_recovery(ctx, req):
    u = ctx.store.user(req.user['id'])
    if not u['totp_secret']:
        raise ApiError(400, 'Turn on two-factor authentication first.')
    if not sec.verify_password(str(req.json().get('password', '')), u['pw_salt'], u['pw_hash']):
        raise ApiError(400, 'The password is wrong.')
    codes = sec.new_recovery_codes()
    ctx.store.set_recovery(u['id'], codes)
    return {'recovery': codes}


@route('POST', '/api/gui/account/signout-others')
def g_signout_others(ctx, req):
    ctx.store.end_sessions_of(req.user['id'], req.cookie_sid)
    return {'ok': True}


# ---------------------------------------------------------------- client app API (Bearer device token)
@route('POST', '/api/client/login', 'none')
def c_login(ctx, req):
    b = req.json()
    u = sign_in(ctx, req, b)
    _, token = ctx.store.new_device(u['id'], str(b.get('device') or 'client').strip(), 'sign-in')
    ctx.store.log('device-added', '%s (signed in)' % b.get('device'), u['username'], req.ip)
    return {'token': token, 'user': user_view(u)}


@route('POST', '/api/client/pair', 'none')
def c_pair(ctx, req):
    if ctx.limiter.blocked('pair:' + req.ip, 10, 900):
        raise ApiError(429, 'Too many wrong codes. Wait 15 minutes.')
    b = req.json()
    row = ctx.store.use_pair_code(str(b.get('code', '')))
    if not row:
        ctx.limiter.fail('pair:' + req.ip)
        raise ApiError(403, 'That pairing code is wrong or has expired. Make a new one on the relay\'s Devices page.')
    u = ctx.store.user(row['user_id'])
    if not u or u['disabled']:
        raise ApiError(403, 'That account is switched off.')
    _, token = ctx.store.new_device(u['id'], str(b.get('device') or 'client').strip(), 'pairing code')
    ctx.store.log('device-added', '%s (pairing code)' % b.get('device'), u['username'], req.ip)
    return {'token': token, 'user': user_view(u)}


@route('GET', '/api/client/me', 'device')
def c_me(ctx, req):
    d = req.device
    hosts = ctx.store.hosts(d['user_id'], d['is_admin'])
    return {'user': {'username': d['username'], 'isAdmin': bool(d['is_admin'])}, 'device': d['name'],
            'hosts': [{k: v for k, v in host_view(h).items() if k in ('id', 'name', 'address', 'fingerprint', 'os', 'os_id', 'online')}
                      for h in hosts]}


@route('POST', r'/api/client/hosts/(\d+)/paircode', 'device')
def c_host_code(ctx, req, hid):
    h = ctx.store.host(int(hid))
    if not h or not ctx.store.can_use(req.device, h['id']):
        raise ApiError(404, 'No such host.')
    return host_pair_code(ctx, req, h, 'device %s' % req.device['name'], user=req.device)


@route('POST', '/api/client/logout', 'device')
def c_logout(ctx, req):
    ctx.store.delete_device(req.device['id'])
    return {'ok': True}


# ---------------------------------------------------------------- tunnel
def check_target(ctx, address):
    host, port = hostlink.split(address)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ApiError(502, 'The relay cannot find "%s" on its network.' % host)
    for fam, _t, _p, _c, sa in infos:
        ip = ipaddress.ip_address(sa[0].split('%')[0])
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or not ip.is_private:
            raise ApiError(403, 'The relay only reaches private network addresses (%s is not one).' % ip)
        if ctx.cfg.allow and not any(ip in n for n in ctx.cfg.allow):
            raise ApiError(403, '%s is not in this relay\'s TUNNEL_ALLOW list.' % ip)
        return fam, sa
    raise ApiError(502, 'The relay cannot find "%s" on its network.' % host)


def norm_addr(a):
    h, p = hostlink.split(a)
    return '%s:%d' % (h.lower(), p)


# ---------------------------------------------------------------- HTTP plumbing
class Req:
    def __init__(self, h, path, query):
        self.h, self.path, self.query = h, path, query
        self.user = self.device = None
        self.cookie_sid = None
        self._json = None
        self.set_cookie = None
        self.clear_cookie = False
        self.ip = h.addr()

    def json(self):
        if self._json is None:
            n = int(self.h.headers.get('Content-Length') or 0)
            if n > 1 << 20:
                raise ApiError(413, 'Request too large.')
            self.body_read = True
            try:
                v = json.loads(self.h.rfile.read(n) or b'{}') if n else {}
            except ValueError:
                raise ApiError(400, 'Invalid JSON.')
            if not isinstance(v, dict):
                raise ApiError(400, 'A JSON object is expected.')
            self._json = v
        return self._json

    def cookies(self):
        out = {}
        for part in self.h.headers.get('Cookie', '').split(';'):
            k, _, v = part.strip().partition('=')
            out[k] = v
        return out

    def session(self):
        self.cookie_sid = self.cookies().get('mcd_session')
        return self.h.server.ctx.store.session(self.cookie_sid) if self.cookie_sid else None

    def secure(self):
        return self.h.server.ctx.cfg.trust_proxy and self.h.headers.get('X-Forwarded-Proto', '').lower() == 'https'

    def base_url(self):
        host = self.h.headers.get('X-Forwarded-Host') if self.h.server.ctx.cfg.trust_proxy else None
        host = host or self.h.headers.get('Host', 'localhost')
        return ('https://' if self.secure() else 'http://') + host

    def start_session(self, uid):
        ctx = self.h.server.ctx
        sid, csrf = ctx.store.new_session(uid, ctx.cfg.session_days, self.ip, self.h.headers.get('User-Agent'))
        self.set_cookie = (sid, int(ctx.cfg.session_days * 86400))
        return {'ok': True, 'csrf': csrf, 'user': user_view(ctx.store.user(uid))}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'mcd-relay/' + VERSION
    sys_version = ''
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def addr(self):
        if self.server.ctx.cfg.trust_proxy and self.headers.get('X-Forwarded-For'):
            return self.headers['X-Forwarded-For'].split(',')[0].strip()
        return self.client_address[0]

    def send(self, status, payload, ctype='application/json', req=None, extra=None):
        data = json.dumps(payload).encode() if ctype == 'application/json' else payload
        self.send_response(status)
        h = {'Content-Type': ctype, 'Content-Length': str(len(data)), 'Cache-Control': 'no-store',
             'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'same-origin', 'X-Frame-Options': 'DENY'}
        if ctype.startswith('text/html'):
            h['Content-Security-Policy'] = CSP
        h.update(extra or {})
        for k, v in h.items():
            self.send_header(k, v)
        if req is not None and (req.set_cookie or req.clear_cookie):
            sid, age = req.set_cookie or ('', 0)
            self.send_header('Set-Cookie', 'mcd_session=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s' % (sid, age, '; Secure' if req.secure() else ''))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def static(self, path):
        name = {'/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css',
                '/logo.svg': 'logo.svg', '/favicon.svg': 'logo.svg'}.get(path)
        if not name:
            return False
        with open(os.path.join(STATIC, name), 'rb') as f:
            data = f.read()
        self.send(200, data, TYPES[os.path.splitext(name)[1]], extra={'Cache-Control': 'no-cache'})
        return True

    def handle_any(self, method):
        ctx = self.server.ctx
        u = urllib.parse.urlsplit(self.path)
        path = u.path
        req = Req(self, path, urllib.parse.parse_qs(u.query))
        try:
            if path == '/api/tunnel' and method == 'GET':
                return self.tunnel(ctx, req)
            if path == '/health':
                return self.send(200, {'ok': True, 'version': VERSION})
            if method == 'GET' and not path.startswith('/api/') and self.static(path):
                return
            for m, rx, auth, fn in ROUTES:
                mm = rx.match(path)
                if not mm or m != method:
                    continue
                if auth in ('user', 'admin'):
                    s = req.session()
                    usr = ctx.store.user(s['user_id']) if s else None
                    if not usr or usr['disabled']:
                        raise ApiError(401, 'Please sign in.', signin=True)
                    if method != 'GET' and not hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), s['csrf']):
                        raise ApiError(403, 'Your session is out of date. Reload the page.')
                    if auth == 'admin' and not usr['is_admin']:
                        raise ApiError(403, 'Only administrators can do that.')
                    req.user = usr
                elif auth == 'device':
                    tok = self.headers.get('Authorization', '')[7:].strip()
                    d = ctx.store.device_for_token(tok, req.ip) if tok else None
                    if not d or d['disabled']:
                        raise ApiError(401, 'This device is not signed in to the relay (or was removed).')
                    req.device = d
                result = fn(ctx, req, *mm.groups())
                self.drain(req)
                return self.send(200, result, req=req)
            raise ApiError(404, 'Not found.')
        except ApiError as e:
            self.drain(req)
            self.send(e.status, dict({'error': e.message}, **e.extra), req=req)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            log.exception('error in %s %s', method, path)
            try:
                self.send(500, {'error': 'Relay error: %s' % e})
            except OSError:
                pass

    def drain(self, req):
        """Read a request body the handler did not use, so the next request on a kept-alive connection starts clean."""
        if getattr(req, 'body_read', False) or self.close_connection:
            return
        n = int(self.headers.get('Content-Length') or 0)
        if 0 < n <= 1 << 20:
            self.rfile.read(n)
        elif n:
            self.close_connection = True

    def do_GET(self):
        self.handle_any('GET')

    def do_HEAD(self):
        self.handle_any('GET')

    def do_POST(self):
        self.handle_any('POST')

    def do_DELETE(self):
        self.handle_any('DELETE')

    def tunnel(self, ctx, req):
        """GET /api/tunnel, Bearer device token, Upgrade: mcd-tunnel, X-Target: host:port -> raw pipe to a host the user may use."""
        if ctx.limiter.blocked('tun:' + req.ip, 30, 300):
            raise ApiError(429, 'Too many failed attempts. Wait a few minutes.')
        tok = self.headers.get('Authorization', '')[7:].strip() if self.headers.get('Authorization', '').startswith('Bearer ') else ''
        who, admin = None, False
        d = ctx.store.device_for_token(tok, req.ip) if tok else None
        if d and not d['disabled']:
            who, admin = d['username'], bool(d['is_admin'])
        elif tok and any(hmac.compare_digest(tok, k) for k in ctx.cfg.keys):
            who, admin = 'access key', True
        if not who:
            ctx.limiter.fail('tun:' + req.ip, 300)
            raise ApiError(401, 'This device is not signed in to the relay (or was removed). Sign in again.')
        if self.headers.get('Upgrade', '').lower() != 'mcd-tunnel':
            raise ApiError(400, 'Not a tunnel request.')
        target = self.headers.get('X-Target', '').strip()
        hosts = ctx.store.hosts(d['user_id'] if d else None, admin or not d)
        match = [h for h in hosts if norm_addr(h['address']) == norm_addr(target)]
        if not match and not (who == 'access key'):
            raise ApiError(403, 'You do not have access to %s through this relay. An administrator can add it on the Hosts page '
                                'and give you access.' % target)
        fam, sa = check_target(ctx, target)
        up = socket.socket(fam, socket.SOCK_STREAM)
        up.settimeout(8)
        try:
            up.connect(sa)
        except OSError:
            up.close()
            raise ApiError(502, 'The relay could not reach %s. Is mcd-host running there?' % target)
        up.settimeout(None)
        self.send_response(101)
        self.send_header('Upgrade', 'mcd-tunnel')
        self.send_header('Connection', 'Upgrade')
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        cli = self.connection
        cli.settimeout(None)
        tid = id(self)
        with ctx.tlock:
            ctx.tunnels[tid] = {'user': who, 'device': d['name'] if d else 'access key', 'host': match[0]['name'] if match else target,
                                'ip': req.ip, 'since': time.time()}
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
            with ctx.tlock:
                ctx.tunnels.pop(tid, None)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


from . import qrlink  # noqa: E402  (QR pairing routes; imports names defined above)


# ---------------------------------------------------------------- is there a newer relay image?
# The image is rebuilt from main whenever relay/ changes, so main's VERSION is the newest image.
LATEST = {}
VERSION_URL = os.environ.get('UPDATE_URL', 'https://raw.githubusercontent.com/flesheatingbug/mcd/main/relay/app/__init__.py')


def _vtuple(v):
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)', str(v or ''))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def check_latest():
    import urllib.request
    try:
        req = urllib.request.Request(VERSION_URL, headers={'User-Agent': 'mcd-relay/' + VERSION})
        with urllib.request.urlopen(req, timeout=20) as r:
            m = re.search(r"VERSION = '([^']+)'", r.read(4096).decode('utf-8', 'replace'))
        if m:
            LATEST['version'] = m.group(1) if _vtuple(m.group(1)) > _vtuple(VERSION) else None
            if LATEST['version']:
                log.info('relay %s is available (this is %s): pull the new image to update', LATEST['version'], VERSION)
    except Exception as e:  # noqa: BLE001 - offline is fine, try again later
        log.debug('update check failed: %s', e)


def update_checker():
    time.sleep(30)
    while True:
        check_latest()
        time.sleep(6 * 3600)


def poller(ctx):
    while True:
        for h in ctx.store.hosts():
            refresh_host(ctx, h)
        time.sleep(60)


def drop_root(config):
    """In Docker: give /config to PUID:PGID and run as that user (like linuxserver.io images)."""
    if os.geteuid() != 0 or not os.environ.get('PUID'):
        return
    uid, gid = int(os.environ['PUID']), int(os.environ.get('PGID', os.environ['PUID']))
    os.makedirs(config, exist_ok=True)
    for root, dirs, files in os.walk(config):
        for n in [root] + [os.path.join(root, f) for f in dirs + files]:
            os.chown(n, uid, gid)
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    drop_root(os.environ.get('CONFIG_DIR', '/config'))
    cfg = Cfg(os.environ)
    ctx = Ctx(cfg)
    srv = Server(('0.0.0.0', cfg.port), Handler)
    srv.ctx = ctx
    threading.Thread(target=poller, args=(ctx,), daemon=True).start()
    if cfg.update_check:
        threading.Thread(target=update_checker, daemon=True).start()
    log.info('mcd-relay %s on port %d (%s)', VERSION, cfg.port,
             'open the dashboard to create the administrator' if ctx.store.user_count() == 0 else '%d users' % ctx.store.user_count())
    srv.serve_forever()


if __name__ == '__main__':
    main()
