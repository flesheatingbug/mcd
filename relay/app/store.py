"""SQLite state for the relay: users, sessions, devices (clients), pairing codes, hosts, access and an activity log."""
import json
import re
import os
import sqlite3
import threading
import time

from . import security as sec

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, pw_salt BLOB NOT NULL, pw_hash BLOB NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0, totp_secret TEXT, totp_step INTEGER NOT NULL DEFAULT 0,
    totp_pending TEXT, created REAL NOT NULL, last_login REAL);
CREATE TABLE IF NOT EXISTS recovery_codes (user_id INTEGER NOT NULL, code_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    id_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, csrf TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL,
    ip TEXT, agent TEXT);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, how TEXT,
    created REAL NOT NULL, last_seen REAL, last_ip TEXT);
CREATE TABLE IF NOT EXISTS pair_codes (
    code_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_by INTEGER, note TEXT, created REAL NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS hosts (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL, fingerprint TEXT NOT NULL, token TEXT NOT NULL,
    os TEXT, os_id TEXT, info TEXT, last_ok REAL, last_error TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS access (user_id INTEGER NOT NULL, host_id INTEGER NOT NULL, PRIMARY KEY (user_id, host_id));
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts REAL NOT NULL, user TEXT, kind TEXT NOT NULL, detail TEXT, ip TEXT);
"""


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        cols = [r[1] for r in self.db.execute('PRAGMA table_info(access)')]
        if 'accounts' not in cols:  # v0.3: which host accounts a user's devices may act as
            self.db.execute('ALTER TABLE access ADD COLUMN accounts TEXT')
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            return cur.lastrowid if sql.lstrip().upper().startswith('INSERT') else cur.rowcount

    # ---------------------------------------------------------------- users
    def user_count(self):
        return self.one('SELECT COUNT(*) n FROM users')['n']

    def create_user(self, username, password, is_admin=False):
        salt, h = sec.hash_password(password)
        return self.x('INSERT INTO users (username, pw_salt, pw_hash, is_admin, created) VALUES (?,?,?,?,?)',
                      (username, salt, h, 1 if is_admin else 0, time.time()))

    def user(self, uid):
        return self.one('SELECT * FROM users WHERE id = ?', (uid,))

    def user_by_name(self, name):
        return self.one('SELECT * FROM users WHERE username = ?', (name,))

    def set_password(self, uid, password):
        salt, h = sec.hash_password(password)
        self.x('UPDATE users SET pw_salt = ?, pw_hash = ? WHERE id = ?', (salt, h, uid))

    def users(self):
        rows = self.q('SELECT id, username, is_admin, disabled, totp_secret IS NOT NULL AS totp, created, last_login FROM users ORDER BY username')
        for r in rows:
            acc = self.q('SELECT host_id, accounts FROM access WHERE user_id = ?', (r['id'],))
            r['hosts'] = [a['host_id'] for a in acc]
            r['host_accounts'] = {str(a['host_id']): a['accounts'] or '' for a in acc}
            r['devices'] = self.one('SELECT COUNT(*) n FROM devices WHERE user_id = ?', (r['id'],))['n']
        return rows

    def delete_user(self, uid):
        for t in ('sessions', 'devices', 'pair_codes', 'access', 'recovery_codes'):
            self.x('DELETE FROM %s WHERE user_id = ?' % t, (uid,))
        self.x('DELETE FROM users WHERE id = ?', (uid,))

    # two-factor
    def set_recovery(self, uid, codes):
        self.x('DELETE FROM recovery_codes WHERE user_id = ?', (uid,))
        for c in codes:
            self.x('INSERT INTO recovery_codes VALUES (?, ?)', (uid, sec.sha256(sec.normalize_recovery(c))))

    def use_recovery(self, uid, code):
        return self.x('DELETE FROM recovery_codes WHERE user_id = ? AND code_hash = ?', (uid, sec.sha256(sec.normalize_recovery(code)))) > 0

    def recovery_left(self, uid):
        return self.one('SELECT COUNT(*) n FROM recovery_codes WHERE user_id = ?', (uid,))['n']

    # ---------------------------------------------------------------- sessions (web)
    def new_session(self, uid, days, ip, agent):
        sid = sec.new_session_id()
        csrf = sec.new_session_id()
        now = time.time()
        self.x('DELETE FROM sessions WHERE expires < ?', (now,))
        self.x('INSERT INTO sessions VALUES (?,?,?,?,?,?,?)', (sec.sha256(sid), uid, csrf, now, now + days * 86400, ip, (agent or '')[:200]))
        self.x('UPDATE users SET last_login = ? WHERE id = ?', (now, uid))
        return sid, csrf

    def session(self, sid):
        return self.one('SELECT * FROM sessions WHERE id_hash = ? AND expires > ?', (sec.sha256(sid or ''), time.time()))

    def end_session(self, sid):
        self.x('DELETE FROM sessions WHERE id_hash = ?', (sec.sha256(sid or ''),))

    def end_sessions_of(self, uid, keep=None):
        self.x('DELETE FROM sessions WHERE user_id = ? AND id_hash != ?', (uid, sec.sha256(keep or '')))

    # ---------------------------------------------------------------- devices (client apps)
    def new_device(self, uid, name, how):
        token = sec.new_api_key()
        did = self.x('INSERT INTO devices (user_id, name, token_hash, how, created) VALUES (?,?,?,?,?)',
                     (uid, name[:80] or 'client', sec.sha256(token), how, time.time()))
        return did, token

    def device_for_token(self, token, ip):
        d = self.one('SELECT d.*, u.username, u.is_admin, u.disabled FROM devices d JOIN users u ON u.id = d.user_id WHERE token_hash = ?',
                     (sec.sha256(token or ''),))
        if d:
            self.x('UPDATE devices SET last_seen = ?, last_ip = ? WHERE id = ?', (time.time(), ip, d['id']))
        return d

    def devices(self, uid=None):
        sql = 'SELECT d.id, d.user_id, u.username, d.name, d.how, d.created, d.last_seen, d.last_ip FROM devices d JOIN users u ON u.id = d.user_id'
        return self.q(sql + (' WHERE d.user_id = ?' if uid else '') + ' ORDER BY d.last_seen DESC', (uid,) if uid else ())

    def delete_device(self, did):
        return self.x('DELETE FROM devices WHERE id = ?', (did,))

    # ---------------------------------------------------------------- relay pairing codes (add a client device)
    def new_pair_code(self, uid, by, minutes=15, note=''):
        import secrets
        code = '%04d-%04d' % (secrets.randbelow(10000), secrets.randbelow(10000))
        now = time.time()
        self.x('DELETE FROM pair_codes WHERE expires < ?', (now,))
        self.x('INSERT INTO pair_codes VALUES (?,?,?,?,?,?)', (sec.sha256(code.replace('-', '')), uid, by, note, now, now + minutes * 60))
        return code, now + minutes * 60

    def use_pair_code(self, code):
        h = sec.sha256(str(code).replace('-', '').replace(' ', ''))
        with self.lock:
            row = self.one('SELECT * FROM pair_codes WHERE code_hash = ? AND expires > ?', (h, time.time()))
            if row:
                self.x('DELETE FROM pair_codes WHERE code_hash = ?', (h,))
        return row

    def pair_codes(self):
        return self.q('SELECT p.rowid AS id, u.username, p.note, p.created, p.expires FROM pair_codes p JOIN users u ON u.id = p.user_id '
                      'WHERE p.expires > ? ORDER BY p.created DESC', (time.time(),))

    def delete_pair_code(self, rid):
        return self.x('DELETE FROM pair_codes WHERE rowid = ?', (rid,))

    # ---------------------------------------------------------------- hosts and access
    def hosts(self, uid=None, admin=False):
        rows = self.q('SELECT * FROM hosts ORDER BY name')
        if uid and not admin:
            allowed = {a['host_id'] for a in self.q('SELECT host_id FROM access WHERE user_id = ?', (uid,))}
            rows = [r for r in rows if r['id'] in allowed]
        for r in rows:
            r['info'] = json.loads(r['info']) if r['info'] else None
        return rows

    def host(self, hid):
        r = self.one('SELECT * FROM hosts WHERE id = ?', (hid,))
        if r:
            r['info'] = json.loads(r['info']) if r['info'] else None
        return r

    def add_host(self, name, address, fingerprint, token, os_name, os_id):
        return self.x('INSERT INTO hosts (name, address, fingerprint, token, os, os_id, created) VALUES (?,?,?,?,?,?,?)',
                      (name, address, fingerprint, token, os_name, os_id, time.time()))

    def host_status(self, hid, info=None, error=None):
        if error is None:
            self.x('UPDATE hosts SET info = ?, last_ok = ?, last_error = NULL, os = ?, os_id = ? WHERE id = ?',
                   (json.dumps(info), time.time(), info['os']['pretty'], info['os']['id'], hid))
        else:
            self.x('UPDATE hosts SET last_error = ? WHERE id = ?', (error, hid))

    def rename_host(self, hid, name, address):
        self.x('UPDATE hosts SET name = ?, address = ? WHERE id = ?', (name, address, hid))

    def delete_host(self, hid):
        self.x('DELETE FROM access WHERE host_id = ?', (hid,))
        self.x('DELETE FROM hosts WHERE id = ?', (hid,))

    def set_access(self, uid, host_ids, accounts=None):
        """accounts: {host_id: 'tomas,root'}; missing or '' = the host's default account."""
        old = {str(a['host_id']): a['accounts'] for a in self.q('SELECT host_id, accounts FROM access WHERE user_id = ?', (uid,))}
        accounts = {str(k): v for k, v in (accounts or {}).items()}
        self.x('DELETE FROM access WHERE user_id = ?', (uid,))
        for h in host_ids:
            acc = accounts.get(str(h), old.get(str(h))) or None
            if acc:
                acc = ','.join(a for a in acc.replace(' ', '').split(',') if re.match(r'^(\*|[a-z_][a-z0-9_.-]{0,31})$', a)) or None
            self.x('INSERT OR IGNORE INTO access (user_id, host_id, accounts) VALUES (?, ?, ?)', (uid, int(h), acc))

    def accounts_for(self, user, hid):
        """Host accounts a user's new devices may act as: '*' for relay admins, else what the admin set
        (None = the host's default account)."""
        if user['is_admin']:
            return '*'
        uid = user['user_id'] if 'user_id' in user else user['id']
        r = self.one('SELECT accounts FROM access WHERE user_id = ? AND host_id = ?', (uid, hid))
        return (r or {}).get('accounts') or None

    def can_use(self, user, hid):
        return bool(user['is_admin']) or self.one('SELECT 1 x FROM access WHERE user_id = ? AND host_id = ?', (user['user_id'] if 'user_id' in user else user['id'], hid)) is not None

    # ---------------------------------------------------------------- activity
    def log(self, kind, detail='', user=None, ip=None):
        self.x('INSERT INTO events (ts, user, kind, detail, ip) VALUES (?,?,?,?,?)', (time.time(), user, kind, detail[:300], ip))
        self.x('DELETE FROM events WHERE id <= (SELECT MAX(id) - 5000 FROM events)')

    def events(self, limit=300):
        return self.q('SELECT ts, user, kind, detail, ip FROM events ORDER BY id DESC LIMIT ?', (limit,))
