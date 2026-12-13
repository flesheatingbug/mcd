"""Optional password to open the client (and to come back after it locked itself when idle)."""
import hashlib
import hmac
import os
import time

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from .config import CONFIG_DIR

_SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)


def make(password):
    salt = os.urandom(16)
    return {'salt': salt.hex(), 'hash': hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()}


def check(lock, password):
    h = hashlib.scrypt(password.encode(), salt=bytes.fromhex(lock['salt']), **_SCRYPT)
    return hmac.compare_digest(h.hex(), lock['hash'])


class UnlockDialog(QDialog):
    def __init__(self, lock, parent=None):
        super().__init__(parent)
        self.lock = lock
        self.fails = 0
        self.setWindowTitle('Mirror Clone Desktop is locked')
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel('Enter the client password to continue.'))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        lay.addWidget(self.pw)
        self.msg = QLabel()
        lay.addWidget(self.msg)
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.button(QDialogButtonBox.Ok).setText('Unlock')
        b.accepted.connect(self.try_unlock)
        b.rejected.connect(self.reject)
        lay.addWidget(b)

    def try_unlock(self):
        if check(self.lock, self.pw.text()):
            return self.accept()
        self.fails += 1
        self.pw.clear()
        self.msg.setText('<span style="color:#c01c28">Wrong password.</span>')
        if self.fails >= 3:
            time.sleep(min(10, self.fails))  # slow down guessing


class SetPasswordDialog(QDialog):
    def __init__(self, lock, parent=None):
        super().__init__(parent)
        has_lock = bool(lock)
        self.lock = lock
        self.setWindowTitle('Client password')
        self.result_lock = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel('This password is asked when the client starts (and after it locks itself when idle).\n'
                             'It protects this computer\'s access to your hosts. There is no way to recover it:\n'
                             'if you forget it, delete %s and pair your hosts again.' % CONFIG_DIR))
        f = QFormLayout()
        self.cur = QLineEdit()
        self.cur.setEchoMode(QLineEdit.Password)
        self.new = QLineEdit()
        self.new.setEchoMode(QLineEdit.Password)
        self.again = QLineEdit()
        self.again.setEchoMode(QLineEdit.Password)
        if has_lock:
            f.addRow('Current password', self.cur)
        f.addRow('New password', self.new)
        f.addRow('Repeat', self.again)
        lay.addLayout(f)
        self.msg = QLabel()
        lay.addWidget(self.msg)
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(self.ok)
        b.rejected.connect(self.reject)
        lay.addWidget(b)
        self.has_lock = has_lock

    def ok(self):
        if self.has_lock and not check(self.lock, self.cur.text()):
            return self.msg.setText('<span style="color:#c01c28">The current password is wrong.</span>')
        if len(self.new.text()) < 4:
            return self.msg.setText('<span style="color:#c01c28">Use at least 4 characters.</span>')
        if self.new.text() != self.again.text():
            return self.msg.setText('<span style="color:#c01c28">The two passwords do not match.</span>')
        self.result_lock = make(self.new.text())
        self.accept()


class IdleWatch(QObject):
    """Remembers when the user last touched any client window."""

    def __init__(self):
        super().__init__()
        self.last = time.time()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.Wheel):
            self.last = time.time()
        return False
