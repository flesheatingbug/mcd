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
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    # -- pairing codes (made on the host with `mcd-host pair`) --
    def new_pair_code(self, minutes=10):
        code = '%06d' % secrets.randbelow(1000000)
        with self.lock:
            self.db.execute('DELETE FROM pair_codes WHERE expires < ?', (time.time(),))
            self.db.execute('INSERT OR REPLACE INTO pair_codes VALUES (?, ?)', (_h(code), time.time() + minutes * 60))
        return code

    def use_pair_code(self, code):
        with self.lock:
            row = self.db.execute('SELECT expires FROM pair_codes WHERE code_hash = ?', (_h(code),)).fetchone()
            if not row:
                return False
            self.db.execute('DELETE FROM pair_codes WHERE code_hash = ?', (_h(code),))
            return row['expires'] >= time.time()

    # -- clients --
    def add_client(self, name):
        token = secrets.token_urlsafe(32)
        with self.lock:
            cur = self.db.execute('INSERT INTO clients (name, token_hash, created) VALUES (?, ?, ?)',
                                  (name[:80], _h(token), time.time()))
        return cur.lastrowid, token

    def client_for_token(self, token, addr=None):
        with self.lock:
            row = self.db.execute('SELECT * FROM clients WHERE token_hash = ?', (_h(token),)).fetchone()
            if row:
                self.db.execute('UPDATE clients SET last_seen = ?, last_addr = ? WHERE id = ?', (time.time(), addr, row['id']))
        return dict(row) if row else None

    def list_clients(self):
        with self.lock:
            return [dict(r) for r in self.db.execute('SELECT id, name, created, last_seen, last_addr FROM clients ORDER BY id')]

    def revoke(self, cid):
        with self.lock:
            return self.db.execute('DELETE FROM clients WHERE id = ?', (cid,)).rowcount > 0
