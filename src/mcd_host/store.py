"""SQLite state: paired clients and one-time pairing codes."""
import hashlib
import os
import secrets
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created REAL NOT NULL,
    last_seen REAL,
    last_addr TEXT
);
CREATE TABLE IF NOT EXISTS pair_codes (
    code_hash TEXT PRIMARY KEY,
    expires REAL NOT NULL
);
"""
# accounts: comma separated host accounts the device may act as ('*' = any, including root)
MIGRATIONS = ['ALTER TABLE clients ADD COLUMN accounts TEXT', 'ALTER TABLE pair_codes ADD COLUMN accounts TEXT']


def _h(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        for m in MIGRATIONS:
            try:
                self.db.execute(m)
            except sqlite3.OperationalError:
                pass  # already there
        # devices paired before accounts existed could do everything the agent could: keep that
        self.db.execute("UPDATE clients SET accounts = '*' WHERE accounts IS NULL")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    # -- pairing codes (made on the host with `mcd-host pair`) --
    def new_pair_code(self, minutes=10, accounts='*'):
        code = '%06d' % secrets.randbelow(1000000)
        with self.lock:
            self.db.execute('DELETE FROM pair_codes WHERE expires < ?', (time.time(),))
            self.db.execute('INSERT OR REPLACE INTO pair_codes (code_hash, expires, accounts) VALUES (?, ?, ?)',
                            (_h(code), time.time() + minutes * 60, accounts))
        return code

    def use_pair_code(self, code):
        """Returns the accounts the code grants, or None when it is wrong or expired."""
        with self.lock:
            row = self.db.execute('SELECT expires, accounts FROM pair_codes WHERE code_hash = ?', (_h(code),)).fetchone()
            if not row:
                return None
            self.db.execute('DELETE FROM pair_codes WHERE code_hash = ?', (_h(code),))
            return (row['accounts'] or '*') if row['expires'] >= time.time() else None

    # -- clients --
    def add_client(self, name, accounts='*'):
        token = secrets.token_urlsafe(32)
        with self.lock:
            cur = self.db.execute('INSERT INTO clients (name, token_hash, created, accounts) VALUES (?, ?, ?, ?)',
                                  (name[:80], _h(token), time.time(), accounts))
        return cur.lastrowid, token

    def client_for_token(self, token, addr=None):
        with self.lock:
            row = self.db.execute('SELECT * FROM clients WHERE token_hash = ?', (_h(token),)).fetchone()
            if row:
                self.db.execute('UPDATE clients SET last_seen = ?, last_addr = ? WHERE id = ?', (time.time(), addr, row['id']))
        return dict(row) if row else None

    def list_clients(self):
        with self.lock:
            return [dict(r) for r in self.db.execute('SELECT id, name, created, last_seen, last_addr, accounts FROM clients ORDER BY id')]

    def set_accounts(self, cid, accounts):
        with self.lock:
            return self.db.execute('UPDATE clients SET accounts = ? WHERE id = ?', (accounts, cid)).rowcount > 0

    def revoke(self, cid):
        with self.lock:
            return self.db.execute('DELETE FROM clients WHERE id = ?', (cid,)).rowcount > 0
